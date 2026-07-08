"""Tests for BngServiceSegment: PW port binding creation + resync trigger."""

import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from bng_service.config import BngResyncConfig
from bng_service.resync_client import ResyncTriggerError
from bng_service.service_segment import BngServiceSegment, PwBindingMappingTimeoutError


def _build_config(**overrides):
    defaults = dict(
        resync_api_url="https://server:8443/nfmpv3service/api/v3/request",
        request_timeout_seconds=5.0,
        verify_ssl=True,
        mapping_max_wait_seconds=150.0,  # within the 2-3 minute AC band
        mapping_poll_interval_seconds=10.0,
        pw_binding_timestamp_override=None,
    )
    defaults.update(overrides)
    return BngResyncConfig(**defaults)


class TestBngServiceSegmentPositive(unittest.TestCase):
    """Positive test cases: binding creation triggers resync and maps in time."""

    def test_create_pw_port_binding_triggers_resync_with_expected_instance_name(self):
        resync_client = MagicMock()
        segment = BngServiceSegment(
            resync_client=resync_client,
            config=_build_config(),
            mapping_status_check=lambda binding: True,
            sleep_fn=MagicMock(),
            clock=lambda: datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc),
        )

        binding = segment.create_pw_port_binding(site_id="SITE_ID", port_name="1/1/1", binding_id="17501")

        self.assertEqual(binding.instance_name, "serviceTunnel:from-SITE_ID-id-17501")
        resync_client.trigger_resync.assert_called_once_with(
            instance_name="serviceTunnel:from-SITE_ID-id-17501",
            resync_self=True,
            resync_children=True,
        )

    def test_mapping_completes_within_reduced_2_to_3_minute_window(self):
        resync_client = MagicMock()
        sleep_fn = MagicMock()
        status_calls = {"count": 0}

        def mapping_status_check(binding):
            status_calls["count"] += 1
            # Reports mapped on the 3rd poll (i.e. well before the old 10 min wait).
            return status_calls["count"] >= 3

        config = _build_config(mapping_max_wait_seconds=150.0, mapping_poll_interval_seconds=10.0)
        segment = BngServiceSegment(
            resync_client=resync_client,
            config=config,
            mapping_status_check=mapping_status_check,
            sleep_fn=sleep_fn,
        )

        binding = segment.create_pw_port_binding(site_id="SITE_ID", port_name="1/1/1", binding_id="17501")

        self.assertEqual(binding.binding_id, "17501")
        # Only slept twice (10s + 10s = 20s) before the 3rd check succeeded -
        # far below the legacy 600s (10 minute) wait and within the 150s cap.
        self.assertEqual(sleep_fn.call_count, 2)
        total_slept = sum(call.args[0] for call in sleep_fn.call_args_list)
        self.assertLessEqual(total_slept, config.mapping_max_wait_seconds)
        self.assertLess(total_slept, 600.0)


class TestBngServiceSegmentNegative(unittest.TestCase):
    """Negative test cases: resync failures and mapping timeouts are handled."""

    def test_resync_failure_does_not_prevent_binding_creation(self):
        resync_client = MagicMock()
        resync_client.trigger_resync.side_effect = ResyncTriggerError("boom")

        segment = BngServiceSegment(
            resync_client=resync_client,
            config=_build_config(),
            mapping_status_check=lambda binding: True,
            sleep_fn=MagicMock(),
        )

        # Should not raise even though the resync call failed.
        binding = segment.create_pw_port_binding(site_id="SITE_ID", port_name="1/1/1", binding_id="17501")
        self.assertEqual(binding.binding_id, "17501")

    def test_mapping_timeout_raises_when_status_never_succeeds_within_window(self):
        resync_client = MagicMock()
        config = _build_config(mapping_max_wait_seconds=120.0, mapping_poll_interval_seconds=30.0)

        segment = BngServiceSegment(
            resync_client=resync_client,
            config=config,
            mapping_status_check=lambda binding: False,
            sleep_fn=MagicMock(),
        )

        with self.assertRaises(PwBindingMappingTimeoutError):
            segment.create_pw_port_binding(site_id="SITE_ID", port_name="1/1/1", binding_id="17501")


if __name__ == "__main__":
    unittest.main()
