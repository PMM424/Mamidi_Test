"""Tests for BngResyncConfig, including the 2-3 minute mapping wait band
and the environment-controlled PW binding timestamp.
"""

import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from bng_service.config import BngResyncConfig
from bng_service.service_segment import BngServiceSegment


class TestBngResyncConfigPositive(unittest.TestCase):
    """Positive test cases: valid env configuration is accepted."""

    def test_default_config_uses_reduced_2_to_3_minute_mapping_wait(self):
        config = BngResyncConfig.from_env(env={})

        self.assertEqual(config.resync_api_url, "https://server:8443/nfmpv3service/api/v3/request")
        self.assertGreaterEqual(config.mapping_max_wait_seconds, 120.0)
        self.assertLessEqual(config.mapping_max_wait_seconds, 180.0)
        self.assertLess(config.mapping_max_wait_seconds, 600.0)

    def test_valid_pw_binding_timestamp_env_var_is_used_as_created_at(self):
        reference = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)
        env = {
            BngResyncConfig.PW_BINDING_TIMESTAMP_ENV_VAR: "2026-07-08T11:59:00+00:00",
            BngResyncConfig.MAPPING_MAX_WAIT_ENV_VAR: "150",
        }
        config = BngResyncConfig.from_env(env=env)
        segment = BngServiceSegment(
            resync_client=MagicMock(),
            config=config,
            mapping_status_check=lambda binding: True,
            sleep_fn=MagicMock(),
            clock=lambda: reference,
        )

        binding = segment.create_pw_port_binding(site_id="SITE_ID", port_name="1/1/1", binding_id="17501")

        self.assertEqual(binding.created_at, datetime(2026, 7, 8, 11, 59, 0, tzinfo=timezone.utc))


class TestBngResyncConfigNegative(unittest.TestCase):
    """Negative test cases: out-of-band or invalid env configuration is rejected/handled."""

    def test_mapping_wait_outside_2_to_3_minute_band_is_rejected(self):
        with self.assertRaises(ValueError):
            BngResyncConfig.from_env(env={BngResyncConfig.MAPPING_MAX_WAIT_ENV_VAR: "600"})

        with self.assertRaises(ValueError):
            BngResyncConfig.from_env(env={BngResyncConfig.MAPPING_MAX_WAIT_ENV_VAR: "60"})

    def test_invalid_pw_binding_timestamp_env_var_falls_back_to_current_time(self):
        reference = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)
        env = {BngResyncConfig.PW_BINDING_TIMESTAMP_ENV_VAR: "not-a-real-timestamp"}
        config = BngResyncConfig.from_env(env=env)
        segment = BngServiceSegment(
            resync_client=MagicMock(),
            config=config,
            mapping_status_check=lambda binding: True,
            sleep_fn=MagicMock(),
            clock=lambda: reference,
        )

        binding = segment.create_pw_port_binding(site_id="SITE_ID", port_name="1/1/1", binding_id="17501")

        # Invalid override is ignored in favor of the injected clock's current time.
        self.assertEqual(binding.created_at, reference)


if __name__ == "__main__":
    unittest.main()
