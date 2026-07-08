"""Configuration for the BNG Service Segment / PW port binding resync integration.

All settings can be overridden through environment variables so that the
mapping wait window and resync endpoint can be tuned per environment
without a code change.
"""

from dataclasses import dataclass
from typing import Mapping, Optional
import os

# Default NFM-P v3 resync endpoint, per the acceptance criteria.
DEFAULT_RESYNC_API_URL = "https://server:8443/nfmpv3service/api/v3/request"
DEFAULT_REQUEST_TIMEOUT_SECONDS = 30.0

# Historical behaviour waited up to 10 minutes for the PW port binding to be
# mapped. Triggering an explicit resync after binding creation lets us shrink
# that window down to ~2-3 minutes.
LEGACY_MAPPING_MAX_WAIT_SECONDS = 600.0
DEFAULT_MAPPING_MAX_WAIT_SECONDS = 150.0
DEFAULT_MAPPING_POLL_INTERVAL_SECONDS = 10.0

# The reduced wait window must stay within the 2-3 minute band called out in
# the acceptance criteria. Values outside of this band are rejected so a
# misconfiguration can't silently reintroduce the old 10-minute wait (or make
# the check so aggressive it never gives the mapping a chance to complete).
MIN_ALLOWED_MAPPING_WAIT_SECONDS = 120.0
MAX_ALLOWED_MAPPING_WAIT_SECONDS = 180.0


@dataclass(frozen=True)
class BngResyncConfig:
    """Resolved configuration for the resync integration."""

    resync_api_url: str
    request_timeout_seconds: float
    verify_ssl: bool
    mapping_max_wait_seconds: float
    mapping_poll_interval_seconds: float
    pw_binding_timestamp_override: Optional[str]

    RESYNC_API_URL_ENV_VAR = "BNG_RESYNC_API_URL"
    REQUEST_TIMEOUT_ENV_VAR = "BNG_RESYNC_TIMEOUT_SECONDS"
    VERIFY_SSL_ENV_VAR = "BNG_RESYNC_VERIFY_SSL"
    MAPPING_MAX_WAIT_ENV_VAR = "BNG_PW_BINDING_MAPPING_WAIT_SECONDS"
    MAPPING_POLL_INTERVAL_ENV_VAR = "BNG_PW_BINDING_POLL_INTERVAL_SECONDS"

    # Controls the PW port binding "created at" timestamp used to build the
    # resync instance name / audit the mapping wait. Must be a valid ISO-8601
    # timestamp - see timestamp_validator.TimestampValidator.
    PW_BINDING_TIMESTAMP_ENV_VAR = "BNG_PW_BINDING_TIMESTAMP"

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "BngResyncConfig":
        env = env if env is not None else os.environ

        mapping_max_wait = _get_float(env, cls.MAPPING_MAX_WAIT_ENV_VAR, DEFAULT_MAPPING_MAX_WAIT_SECONDS)
        if not (MIN_ALLOWED_MAPPING_WAIT_SECONDS <= mapping_max_wait <= MAX_ALLOWED_MAPPING_WAIT_SECONDS):
            raise ValueError(
                f"{cls.MAPPING_MAX_WAIT_ENV_VAR} must be between "
                f"{MIN_ALLOWED_MAPPING_WAIT_SECONDS:.0f}s and {MAX_ALLOWED_MAPPING_WAIT_SECONDS:.0f}s "
                f"(2-3 minutes) per the acceptance criteria, got {mapping_max_wait:.0f}s"
            )

        poll_interval = _get_float(
            env, cls.MAPPING_POLL_INTERVAL_ENV_VAR, DEFAULT_MAPPING_POLL_INTERVAL_SECONDS
        )
        if poll_interval <= 0:
            raise ValueError(f"{cls.MAPPING_POLL_INTERVAL_ENV_VAR} must be a positive number of seconds")

        verify_ssl_raw = env.get(cls.VERIFY_SSL_ENV_VAR, "true")
        verify_ssl = str(verify_ssl_raw).strip().lower() not in ("false", "0", "no")

        return cls(
            resync_api_url=env.get(cls.RESYNC_API_URL_ENV_VAR) or DEFAULT_RESYNC_API_URL,
            request_timeout_seconds=_get_float(
                env, cls.REQUEST_TIMEOUT_ENV_VAR, DEFAULT_REQUEST_TIMEOUT_SECONDS
            ),
            verify_ssl=verify_ssl,
            mapping_max_wait_seconds=mapping_max_wait,
            mapping_poll_interval_seconds=poll_interval,
            pw_binding_timestamp_override=env.get(cls.PW_BINDING_TIMESTAMP_ENV_VAR) or None,
        )


def _get_float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = env.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be numeric, got {raw!r}") from exc
