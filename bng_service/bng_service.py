"""
BNG Service Segment — PW Port Binding & Resync Integration
==========================================================

Handles PseudoWire (PW) Port Binding creation within the BNG (Broadband Network
Gateway) service segment, and immediately triggers a resync on the NFM-P v3 API
after the binding is established.

Triggering the resync after binding creation cuts the PW binding mapping time
from ~10 minutes (poll-based propagation) to approximately 2–3 minutes.

Environment variables
---------------------
BNG_SERVER_URL
    Base URL of the NFM-P v3 server, e.g. ``https://server:8443``.
    Default: ``https://server:8443``

BNG_VERIFY_TLS
    Set to ``false`` to disable TLS certificate verification (dev/test only).
    Default: ``true``

PW_BINDING_TIMESTAMP
    ISO-8601 timestamp (e.g. ``2026-07-08T14:30:00Z``) that records when the
    current PW Port Binding was last created.  The service validates this value
    before performing a resync so that stale or missing entries are rejected.
    Required at runtime when ``validate_binding_timestamp=True``.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_RESYNC_API_PATH = "/nfmpv3service/api/v3/request"
_RESYNC_ACTION = "generic.GenericObject.triggerResync"

# A binding timestamp older than this threshold is considered stale / invalid.
_MAX_BINDING_AGE_MINUTES: int = 10

# Retry policy for the resync HTTP call.
_RETRY_TOTAL = 3
_RETRY_BACKOFF = 1.0  # seconds


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class BNGServiceError(Exception):
    """Base exception for BNG service failures."""


class ResyncError(BNGServiceError):
    """Raised when the NFM-P resync call fails."""


class InvalidBindingTimestampError(BNGServiceError):
    """Raised when ``PW_BINDING_TIMESTAMP`` is absent, malformed, or stale."""


class PWPortBindingError(BNGServiceError):
    """Raised when PW Port Binding creation fails."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_session(verify_tls: bool) -> requests.Session:
    """Return a :class:`requests.Session` with retry logic pre-configured."""
    session = requests.Session()
    retry = Retry(
        total=_RETRY_TOTAL,
        backoff_factor=_RETRY_BACKOFF,
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["POST"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.verify = verify_tls
    return session


def _get_env_verify_tls() -> bool:
    return os.environ.get("BNG_VERIFY_TLS", "true").strip().lower() != "false"


def _get_env_server_url() -> str:
    return os.environ.get("BNG_SERVER_URL", "https://server:8443").rstrip("/")


# ---------------------------------------------------------------------------
# Timestamp validation
# ---------------------------------------------------------------------------


def validate_pw_binding_timestamp(
    timestamp_str: str | None = None,
    *,
    max_age_minutes: int = _MAX_BINDING_AGE_MINUTES,
) -> datetime:
    """Parse and validate the PW binding timestamp.

    Parameters
    ----------
    timestamp_str:
        An ISO-8601 string.  When *None* the value is read from the
        ``PW_BINDING_TIMESTAMP`` environment variable.
    max_age_minutes:
        Maximum age (in minutes) before a timestamp is considered stale.

    Returns
    -------
    datetime
        The parsed, timezone-aware :class:`~datetime.datetime`.

    Raises
    ------
    InvalidBindingTimestampError
        When the value is missing, cannot be parsed, or is older than
        *max_age_minutes*.
    """
    raw = timestamp_str if timestamp_str is not None else os.environ.get("PW_BINDING_TIMESTAMP")

    if not raw or not raw.strip():
        raise InvalidBindingTimestampError(
            "PW_BINDING_TIMESTAMP is not set or is empty. "
            "Set it to the ISO-8601 creation time of the PW Port Binding."
        )

    try:
        from dateutil import parser as dateutil_parser  # type: ignore[import-untyped]

        parsed: datetime = dateutil_parser.isoparse(raw.strip())
    except (ValueError, TypeError) as exc:
        raise InvalidBindingTimestampError(
            f"PW_BINDING_TIMESTAMP value '{raw}' is not a valid ISO-8601 datetime: {exc}"
        ) from exc

    # Normalise to UTC for comparison.
    if parsed.tzinfo is None:
        # Treat naive timestamps as UTC.
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)

    now_utc = datetime.now(tz=timezone.utc)
    age: timedelta = now_utc - parsed

    if age.total_seconds() < 0:
        raise InvalidBindingTimestampError(
            f"PW_BINDING_TIMESTAMP '{raw}' is in the future "
            f"(parsed={parsed.isoformat()}, now={now_utc.isoformat()})."
        )

    if age > timedelta(minutes=max_age_minutes):
        raise InvalidBindingTimestampError(
            f"PW_BINDING_TIMESTAMP '{raw}' is stale: "
            f"binding age is {age.total_seconds() / 60:.1f} minutes, "
            f"maximum allowed is {max_age_minutes} minutes."
        )

    logger.debug("PW binding timestamp validated: %s (age %.1fs)", parsed.isoformat(), age.total_seconds())
    return parsed


# ---------------------------------------------------------------------------
# Resync API call
# ---------------------------------------------------------------------------


def trigger_resync(
    site_id: str,
    tunnel_id: int = 17501,
    *,
    session: requests.Session | None = None,
    server_url: str | None = None,
) -> dict[str, Any]:
    """Trigger a resync on the NFM-P v3 API for the given *site_id*.

    The call targets the ``serviceTunnel:from-<SITE_ID>-id-<tunnel_id>``
    instance and requests both self and children resync.

    Parameters
    ----------
    site_id:
        The site identifier used to build the ``instanceName``.
    tunnel_id:
        The numeric tunnel ID appended to the instance name (default 17501).
    session:
        Optional pre-configured :class:`~requests.Session`.  A new one is
        created when *None*.
    server_url:
        Override the ``BNG_SERVER_URL`` environment variable.

    Returns
    -------
    dict
        Parsed JSON body of the successful response.

    Raises
    ------
    ResyncError
        On any HTTP or connectivity failure.
    """
    if not site_id or not site_id.strip():
        raise ResyncError("site_id must be a non-empty string.")

    base_url = server_url or _get_env_server_url()
    url = f"{base_url}{_RESYNC_API_PATH}"

    payload: dict[str, Any] = {
        _RESYNC_ACTION: {
            "instanceName": f"serviceTunnel:from-{site_id}-id-{tunnel_id}",
            "resyncSelf": True,
            "resyncChildren": True,
        }
    }

    if session is None:
        session = _build_session(verify_tls=_get_env_verify_tls())

    logger.info("Triggering resync for site_id=%s tunnel_id=%s → %s", site_id, tunnel_id, url)

    try:
        response = session.post(url, json=payload, timeout=30)
        response.raise_for_status()
    except requests.exceptions.HTTPError as exc:
        raise ResyncError(
            f"Resync HTTP error {exc.response.status_code} for site_id={site_id}: {exc}"
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise ResyncError(f"Resync connection error for site_id={site_id}: {exc}") from exc
    except requests.exceptions.Timeout as exc:
        raise ResyncError(f"Resync timed out for site_id={site_id}: {exc}") from exc

    try:
        result: dict[str, Any] = response.json()
    except ValueError:
        result = {"raw": response.text}

    logger.info("Resync completed for site_id=%s: %s", site_id, result)
    return result


# ---------------------------------------------------------------------------
# PW Port Binding creation
# ---------------------------------------------------------------------------


def create_pw_port_binding(
    site_id: str,
    port_details: dict[str, Any],
    *,
    tunnel_id: int = 17501,
    validate_binding_timestamp: bool = True,
    session: requests.Session | None = None,
    server_url: str | None = None,
) -> dict[str, Any]:
    """Create a PseudoWire Port Binding in the BNG Service Segment.

    After the binding is successfully created this function immediately calls
    :func:`trigger_resync`, which reduces the mapping propagation time from
    ~10 minutes to approximately 2–3 minutes.

    Parameters
    ----------
    site_id:
        Site identifier, used for the resync instance name.
    port_details:
        Arbitrary mapping of port binding attributes forwarded to the
        underlying binding creation routine.
    tunnel_id:
        Tunnel ID appended to the resync instance name.
    validate_binding_timestamp:
        When *True* (default), reads ``PW_BINDING_TIMESTAMP`` from the
        environment and validates it before proceeding.
    session:
        Optional :class:`~requests.Session` reused across both the binding
        and resync calls.
    server_url:
        Override the ``BNG_SERVER_URL`` environment variable.

    Returns
    -------
    dict
        Combined result containing ``binding`` (the port binding response) and
        ``resync`` (the resync API response).

    Raises
    ------
    InvalidBindingTimestampError
        When timestamp validation is enabled and the timestamp is invalid.
    PWPortBindingError
        When the binding creation fails.
    ResyncError
        When the post-binding resync fails.
    """
    # --- 1. Validate the PW binding timestamp (env-var guard) ----------------
    if validate_binding_timestamp:
        validate_pw_binding_timestamp()

    if session is None:
        session = _build_session(verify_tls=_get_env_verify_tls())

    base_url = server_url or _get_env_server_url()

    # --- 2. Create the PW Port Binding ---------------------------------------
    binding_url = f"{base_url}/nfmpv3service/api/v3/bng/pw-port-binding"
    logger.info("Creating PW Port Binding for site_id=%s → %s", site_id, binding_url)

    try:
        binding_response = session.post(binding_url, json=port_details, timeout=30)
        binding_response.raise_for_status()
    except requests.exceptions.HTTPError as exc:
        raise PWPortBindingError(
            f"PW Port Binding creation failed ({exc.response.status_code}) "
            f"for site_id={site_id}: {exc}"
        ) from exc
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
        raise PWPortBindingError(
            f"PW Port Binding request error for site_id={site_id}: {exc}"
        ) from exc

    try:
        binding_result: dict[str, Any] = binding_response.json()
    except ValueError:
        binding_result = {"raw": binding_response.text}

    logger.info("PW Port Binding created for site_id=%s", site_id)

    # --- 3. Immediately trigger resync to reduce propagation delay -----------
    resync_result = trigger_resync(
        site_id=site_id,
        tunnel_id=tunnel_id,
        session=session,
        server_url=base_url,
    )

    return {"binding": binding_result, "resync": resync_result}
