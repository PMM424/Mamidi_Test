"""Tests for the environment-controlled PW port binding timestamp validation."""

import unittest
from datetime import datetime, timedelta, timezone

from bng_service.timestamp_validator import InvalidTimestampError, TimestampValidator


class TestTimestampValidatorPositive(unittest.TestCase):
    """Positive test cases: well-formed, in-range timestamps are accepted."""

    def test_valid_iso8601_timestamp_with_offset_is_accepted(self):
        reference = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)
        raw = "2026-07-08T11:55:00+00:00"

        result = TimestampValidator.validate(raw, reference_time=reference)

        self.assertEqual(result, datetime(2026, 7, 8, 11, 55, 0, tzinfo=timezone.utc))

    def test_valid_zulu_suffix_timestamp_close_to_reference_is_accepted(self):
        reference = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)
        raw = "2026-07-08T12:01:30Z"

        result = TimestampValidator.validate(raw, reference_time=reference)

        self.assertEqual(result, datetime(2026, 7, 8, 12, 1, 30, tzinfo=timezone.utc))
        self.assertTrue(TimestampValidator.is_valid(raw, reference_time=reference))


class TestTimestampValidatorNegative(unittest.TestCase):
    """Negative test cases: missing/malformed/out-of-range timestamps are rejected."""

    def test_empty_timestamp_is_rejected(self):
        with self.assertRaises(InvalidTimestampError):
            TimestampValidator.validate("")

        with self.assertRaises(InvalidTimestampError):
            TimestampValidator.validate(None)

        self.assertFalse(TimestampValidator.is_valid("   "))

    def test_malformed_and_stale_timestamps_are_rejected(self):
        reference = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)

        with self.assertRaises(InvalidTimestampError):
            TimestampValidator.validate("not-a-timestamp", reference_time=reference)

        stale_raw = (reference - timedelta(days=3)).isoformat()
        with self.assertRaises(InvalidTimestampError):
            TimestampValidator.validate(stale_raw, reference_time=reference)

        self.assertFalse(TimestampValidator.is_valid(stale_raw, reference_time=reference))


if __name__ == "__main__":
    unittest.main()
