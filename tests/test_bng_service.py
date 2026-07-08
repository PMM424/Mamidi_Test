"""
Test suite for bng_service.bng_service
======================================

Coverage breakdown
------------------
Positive tests
~~~~~~~~~~~~~~
test_trigger_resync_success
    Happy-path: trigger_resync posts the correct JSON payload, receives a
    200 OK, and returns the parsed response body.

test_create_pw_port_binding_success
    Happy-path: create_pw_port_binding creates the binding *and* triggers the
    resync in a single call, returning the combined dict.

test_validate_timestamp_valid_recent
    validate_pw_binding_timestamp accepts a recent (1-minute-old) UTC
    ISO-8601 timestamp.

test_validate_timestamp_valid_with_timezone_offset
    validate_pw_binding_timestamp correctly normalises a timestamp with a
    non-UTC offset (+05:30) and accepts it when it is within the age limit.

Negative tests
~~~~~~~~~~~~~~
test_trigger_resync_http_error
    trigger_resync raises ResyncError when the server responds with a 500.

test_create_pw_port_binding_binding_failure
    create_pw_port_binding raises PWPortBindingError when the binding
    endpoint returns a 4xx, and the resync is *not* called.

test_validate_timestamp_missing
    validate_pw_binding_timestamp raises InvalidBindingTimestampError when
    PW_BINDING_TIMESTAMP is not set.

test_validate_timestamp_stale
    validate_pw_binding_timestamp raises InvalidBindingTimestampError when
    the timestamp is older than the configured maximum age.

test_validate_timestamp_malformed
    validate_pw_binding_timestamp raises InvalidBindingTimestampError when
    the value cannot be parsed as ISO-8601.

test_validate_timestamp_future
    validate_pw_binding_timestamp raises InvalidBindingTimestampError when
    the timestamp is in the future.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

import requests
import pytest
import responses as rsps_lib

from bng_service import (
    InvalidBindingTimestampError,
    PWPortBindingError,
    ResyncError,
    create_pw_port_binding,
    trigger_resync,
    validate_pw_binding_timestamp,
)

# ---------------------------------------------------------------------------
# Constants shared across tests
# ---------------------------------------------------------------------------

_SERVER = "https://server:8443"
_RESYNC_URL = f"{_SERVER}/nfmpv3service/api/v3/request"
_BINDING_URL = f"{_SERVER}/nfmpv3service/api/v3/bng/pw-port-binding"
_SITE_ID = "SITE_A"
_TUNNEL_ID = 17501
_EXPECTED_INSTANCE = f"serviceTunnel:from-{_SITE_ID}-id-{_TUNNEL_ID}"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _recent_ts(offset_minutes: int = 1) -> str:
    """Return an ISO-8601 UTC timestamp *offset_minutes* ago."""
    return (datetime.now(tz=timezone.utc) - timedelta(minutes=offset_minutes)).isoformat()


def _future_ts(offset_minutes: int = 5) -> str:
    """Return an ISO-8601 UTC timestamp *offset_minutes* in the future."""
    return (datetime.now(tz=timezone.utc) + timedelta(minutes=offset_minutes)).isoformat()


def _stale_ts(offset_minutes: int = 15) -> str:
    """Return an ISO-8601 UTC timestamp *offset_minutes* ago (stale)."""
    return (datetime.now(tz=timezone.utc) - timedelta(minutes=offset_minutes)).isoformat()


# ---------------------------------------------------------------------------
# Positive Test 1 — trigger_resync happy path
# ---------------------------------------------------------------------------


@rsps_lib.activate
def test_trigger_resync_success():
    """trigger_resync posts the correct payload and returns parsed JSON."""
    mock_response = {"status": "ok", "message": "Resync triggered"}
    rsps_lib.add(rsps_lib.POST, _RESYNC_URL, json=mock_response, status=200)

    with patch.dict(os.environ, {"BNG_SERVER_URL": _SERVER, "BNG_VERIFY_TLS": "false"}):
        result = trigger_resync(site_id=_SITE_ID, tunnel_id=_TUNNEL_ID)

    assert result == mock_response

    # Verify exactly one request was made with the correct payload.
    assert len(rsps_lib.calls) == 1
    sent = rsps_lib.calls[0].request
    import json
    body = json.loads(sent.body)
    action_key = "generic.GenericObject.triggerResync"
    assert action_key in body
    assert body[action_key]["instanceName"] == _EXPECTED_INSTANCE
    assert body[action_key]["resyncSelf"] is True
    assert body[action_key]["resyncChildren"] is True


# ---------------------------------------------------------------------------
# Positive Test 2 — create_pw_port_binding full flow
# ---------------------------------------------------------------------------


@rsps_lib.activate
def test_create_pw_port_binding_success():
    """
    create_pw_port_binding creates the binding then immediately triggers
    resync; returns combined dict with 'binding' and 'resync' keys.
    """
    binding_response = {"bindingId": "bng-42", "status": "created"}
    resync_response = {"status": "ok"}

    rsps_lib.add(rsps_lib.POST, _BINDING_URL, json=binding_response, status=200)
    rsps_lib.add(rsps_lib.POST, _RESYNC_URL, json=resync_response, status=200)

    port_details = {"portId": "eth0", "vlan": 100}
    recent = _recent_ts()

    with patch.dict(
        os.environ,
        {"BNG_SERVER_URL": _SERVER, "BNG_VERIFY_TLS": "false", "PW_BINDING_TIMESTAMP": recent},
    ):
        result = create_pw_port_binding(
            site_id=_SITE_ID,
            port_details=port_details,
            tunnel_id=_TUNNEL_ID,
        )

    assert result["binding"] == binding_response
    assert result["resync"] == resync_response

    # Both endpoints must have been called in order.
    assert len(rsps_lib.calls) == 2
    assert _BINDING_URL in rsps_lib.calls[0].request.url
    assert _RESYNC_URL in rsps_lib.calls[1].request.url


# ---------------------------------------------------------------------------
# Positive Test 3 — validate_pw_binding_timestamp: recent UTC timestamp
# ---------------------------------------------------------------------------


def test_validate_timestamp_valid_recent():
    """validate_pw_binding_timestamp accepts a 1-minute-old UTC timestamp."""
    ts = _recent_ts(offset_minutes=1)
    with patch.dict(os.environ, {"PW_BINDING_TIMESTAMP": ts}):
        parsed = validate_pw_binding_timestamp()

    assert parsed.tzinfo is not None
    assert parsed.tzinfo == timezone.utc


# ---------------------------------------------------------------------------
# Positive Test 4 — validate_pw_binding_timestamp: non-UTC timezone offset
# ---------------------------------------------------------------------------


def test_validate_timestamp_valid_with_timezone_offset():
    """
    validate_pw_binding_timestamp normalises a +05:30 offset to UTC and
    still accepts a recent timestamp.
    """
    # Build a timestamp 2 minutes ago expressed in IST (+05:30).
    ist = timezone(timedelta(hours=5, minutes=30))
    ts_ist = (datetime.now(tz=ist) - timedelta(minutes=2)).isoformat()

    parsed = validate_pw_binding_timestamp(timestamp_str=ts_ist)

    assert parsed.tzinfo == timezone.utc


# ---------------------------------------------------------------------------
# Negative Test 1 — trigger_resync: HTTP 500 raises ResyncError
# ---------------------------------------------------------------------------


@rsps_lib.activate
def test_trigger_resync_http_error():
    """trigger_resync raises ResyncError when the server returns HTTP 500.

    A plain session (no automatic retries) is injected so that exactly one
    HTTP call is made.  The retry adapter is validated separately; here we
    verify only the error-propagation path.
    """
    rsps_lib.add(rsps_lib.POST, _RESYNC_URL, json={"error": "internal"}, status=500)

    # Use a bare session to avoid urllib3 retry exhaustion inside the mock.
    bare_session = requests.Session()
    bare_session.verify = False

    with patch.dict(os.environ, {"BNG_SERVER_URL": _SERVER}):
        with pytest.raises(ResyncError, match="500"):
            trigger_resync(site_id=_SITE_ID, tunnel_id=_TUNNEL_ID, session=bare_session)


# ---------------------------------------------------------------------------
# Negative Test 2 — create_pw_port_binding: binding failure → no resync
# ---------------------------------------------------------------------------


@rsps_lib.activate
def test_create_pw_port_binding_binding_failure():
    """
    create_pw_port_binding raises PWPortBindingError on a 4xx binding
    response, and the resync endpoint must NOT be called.
    """
    rsps_lib.add(rsps_lib.POST, _BINDING_URL, json={"error": "bad request"}, status=400)
    recent = _recent_ts()

    with patch.dict(
        os.environ,
        {"BNG_SERVER_URL": _SERVER, "BNG_VERIFY_TLS": "false", "PW_BINDING_TIMESTAMP": recent},
    ):
        with pytest.raises(PWPortBindingError, match="400"):
            create_pw_port_binding(
                site_id=_SITE_ID,
                port_details={"portId": "eth0"},
                tunnel_id=_TUNNEL_ID,
            )

    # Only one HTTP call should have been made (the binding); resync skipped.
    assert len(rsps_lib.calls) == 1
    assert _BINDING_URL in rsps_lib.calls[0].request.url


# ---------------------------------------------------------------------------
# Negative Test 3 — validate_pw_binding_timestamp: missing env var
# ---------------------------------------------------------------------------


def test_validate_timestamp_missing(monkeypatch):
    """
    validate_pw_binding_timestamp raises InvalidBindingTimestampError when
    PW_BINDING_TIMESTAMP is not set in the environment.
    """
    monkeypatch.delenv("PW_BINDING_TIMESTAMP", raising=False)

    with pytest.raises(InvalidBindingTimestampError, match="PW_BINDING_TIMESTAMP is not set"):
        validate_pw_binding_timestamp()


# ---------------------------------------------------------------------------
# Negative Test 4 — validate_pw_binding_timestamp: stale timestamp
# ---------------------------------------------------------------------------


def test_validate_timestamp_stale():
    """
    validate_pw_binding_timestamp raises InvalidBindingTimestampError when
    the timestamp is older than max_age_minutes (default 10 min).
    """
    ts = _stale_ts(offset_minutes=15)

    with pytest.raises(InvalidBindingTimestampError, match="stale"):
        validate_pw_binding_timestamp(timestamp_str=ts, max_age_minutes=10)


# ---------------------------------------------------------------------------
# Negative Test 5 — validate_pw_binding_timestamp: malformed string
# ---------------------------------------------------------------------------


def test_validate_timestamp_malformed():
    """
    validate_pw_binding_timestamp raises InvalidBindingTimestampError when
    the value cannot be parsed as an ISO-8601 datetime.
    """
    with pytest.raises(InvalidBindingTimestampError, match="not a valid ISO-8601"):
        validate_pw_binding_timestamp(timestamp_str="not-a-date")


# ---------------------------------------------------------------------------
# Negative Test 6 — validate_pw_binding_timestamp: future timestamp
# ---------------------------------------------------------------------------


def test_validate_timestamp_future():
    """
    validate_pw_binding_timestamp raises InvalidBindingTimestampError when
    the timestamp is in the future.
    """
    ts = _future_ts(offset_minutes=5)

    with pytest.raises(InvalidBindingTimestampError, match="future"):
        validate_pw_binding_timestamp(timestamp_str=ts)
