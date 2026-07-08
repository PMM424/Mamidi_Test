"""Tests for BNG Service Segment resync integration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bng.config import (
    BngConfig,
    PW_BINDING_MAPPING_TIMESTAMP_ENV,
    RESYNC_MAPPING_WAIT_SECONDS,
)
from bng.resync_client import ResyncClient, ResyncRequest, build_service_tunnel_instance_name
from bng.service_segment import BngServiceSegment, PwPortBindingResult
from bng.timestamp_validator import validate_mapping_timestamp


def _valid_timestamp(reference: datetime | None = None) -> str:
    ref = reference or datetime.now(timezone.utc)
    return ref.strftime("%Y-%m-%dT%H:%M:%SZ")


class TestTimestampValidation(unittest.TestCase):
  """Timestamp env var validation tests."""

  def test_positive_valid_recent_timestamp(self) -> None:
    """Positive: a recent ISO-8601 timestamp within the mapping window is accepted."""
    now = datetime(2026, 7, 8, 16, 43, 0, tzinfo=timezone.utc)
    timestamp = "2026-07-08T16:40:00Z"

    result = validate_mapping_timestamp(timestamp, reference_time=now)

    self.assertTrue(result.is_valid)
    self.assertIsNone(result.error_message)
    self.assertIsNotNone(result.parsed_timestamp)

  def test_negative_missing_timestamp(self) -> None:
    """Negative: missing PW_BINDING_MAPPING_TIMESTAMP is rejected."""
    result = validate_mapping_timestamp(None)

    self.assertFalse(result.is_valid)
    self.assertIn(PW_BINDING_MAPPING_TIMESTAMP_ENV, result.error_message or "")

  def test_negative_future_timestamp(self) -> None:
    """Negative: a future timestamp is rejected."""
    now = datetime(2026, 7, 8, 16, 43, 0, tzinfo=timezone.utc)
    future = "2026-07-08T17:00:00Z"

    result = validate_mapping_timestamp(future, reference_time=now)

    self.assertFalse(result.is_valid)
    self.assertIn("future", result.error_message or "")


class TestResyncIntegration(unittest.TestCase):
  """BNG service segment resync integration tests."""

  def _make_segment(
      self,
      *,
      timestamp: str | None,
      resync_client: MagicMock | None = None,
      sleep_calls: list[float] | None = None,
  ) -> BngServiceSegment:
    config = BngConfig(
        resync_api_url="https://server:8443/nfmpv3service/api/v3/request",
        pw_binding_mapping_timestamp=timestamp,
        mapping_wait_seconds=RESYNC_MAPPING_WAIT_SECONDS,
        resync_timeout_seconds=30,
    )
    client = resync_client or MagicMock()
    if resync_client is None:
      client.trigger_resync.return_value = MagicMock(success=True, status_code=200, body="{}")
    recorded_sleep: list[float] = sleep_calls if sleep_calls is not None else []

    def fake_sleep(seconds: float) -> None:
      recorded_sleep.append(seconds)

    return BngServiceSegment(
        config=config,
        resync_client=client,
        sleep_fn=fake_sleep,
    )

  def test_positive_resync_after_pw_binding_reduces_wait(self) -> None:
    """Positive: resync is triggered after PW binding and wait is ~2-3 minutes."""
    segment = self._make_segment(timestamp=_valid_timestamp())
    sleep_calls: list[float] = []
    segment._sleep = lambda s: sleep_calls.append(s)  # noqa: SLF001

    result = segment.execute(site_id="SITE_ID", tunnel_id=17501)

    self.assertTrue(result.success)
    self.assertTrue(result.resync_triggered)
    self.assertEqual(result.mapping_wait_seconds, RESYNC_MAPPING_WAIT_SECONDS)
    self.assertLess(result.mapping_wait_seconds, segment.legacy_mapping_wait_seconds)
    self.assertEqual(sleep_calls, [RESYNC_MAPPING_WAIT_SECONDS])

    segment._resync_client.trigger_resync.assert_called_once()
    request: ResyncRequest = segment._resync_client.trigger_resync.call_args[0][0]
    self.assertEqual(
        request.instance_name,
        build_service_tunnel_instance_name("SITE_ID", 17501),
    )
    self.assertTrue(request.resync_self)
    self.assertTrue(request.resync_children)

  def test_positive_resync_payload_matches_nfmp_v3_contract(self) -> None:
    """Positive: resync API payload matches the NFMP v3 triggerResync contract."""
    request = ResyncRequest(
        instance_name="serviceTunnel:from-SITE_ID-id-17501",
        resync_self=True,
        resync_children=True,
    )

    payload = request.to_payload()

    self.assertEqual(
        payload,
        {
            "generic.GenericObject.triggerResync": {
                "instanceName": "serviceTunnel:from-SITE_ID-id-17501",
                "resyncSelf": True,
                "resyncChildren": True,
            }
        },
    )

  def test_negative_invalid_timestamp_blocks_segment(self) -> None:
    """Negative: invalid timestamp prevents PW binding and resync from running."""
    segment = self._make_segment(timestamp="not-a-timestamp")
    create_fn = MagicMock()
    segment._create_pw_binding = create_fn  # noqa: SLF001

    result = segment.execute(site_id="SITE_ID", tunnel_id=17501)

    self.assertFalse(result.success)
    self.assertIn("Invalid timestamp format", result.error_message or "")
    create_fn.assert_not_called()
    segment._resync_client.trigger_resync.assert_not_called()

  def test_negative_resync_api_failure_aborts_segment(self) -> None:
    """Negative: resync API failure after PW binding creation aborts the segment."""
    resync_client = MagicMock()
    resync_client.trigger_resync.return_value = MagicMock(
        success=False,
        status_code=500,
        body="Internal Server Error",
        error_message="HTTP 500: Internal Server Error",
    )
    segment = self._make_segment(timestamp=_valid_timestamp(), resync_client=resync_client)

    result = segment.execute(site_id="SITE_ID", tunnel_id=17501)

    self.assertFalse(result.success)
    self.assertFalse(result.resync_triggered)
    self.assertIsNotNone(result.binding)
    self.assertIn("Resync API call failed", result.error_message or "")


class TestResyncClient(unittest.TestCase):
  """HTTP client unit tests for triggerResync."""

  @patch("urllib.request.urlopen")
  def test_trigger_resync_posts_json_payload(self, mock_urlopen: MagicMock) -> None:
    mock_response = MagicMock()
    mock_response.status = 200
    mock_response.read.return_value = b'{"status":"ok"}'
    mock_response.__enter__.return_value = mock_response
    mock_urlopen.return_value = mock_response

    client = ResyncClient("https://server:8443/nfmpv3service/api/v3/request")
    response = client.trigger_resync(
        ResyncRequest(instance_name="serviceTunnel:from-SITE_ID-id-17501")
    )

    self.assertTrue(response.success)
    self.assertEqual(response.status_code, 200)

    sent_request = mock_urlopen.call_args[0][0]
    self.assertEqual(sent_request.full_url, "https://server:8443/nfmpv3service/api/v3/request")
    self.assertEqual(sent_request.method, "POST")
    payload = json.loads(sent_request.data.decode("utf-8"))
    self.assertIn("generic.GenericObject.triggerResync", payload)


if __name__ == "__main__":
  unittest.main()
