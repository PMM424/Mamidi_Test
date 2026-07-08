"""Validation for the environment-controlled PW port binding timestamp.

One environment variable (``BngResyncConfig.PW_BINDING_TIMESTAMP_ENV_VAR``)
allows overriding the timestamp associated with a PW port binding, mainly for
testing/replay purposes. Because it comes from the environment it must be
validated before use: it needs to be a well-formed ISO-8601 timestamp and it
needs to be reasonably close to "now" so a stale or malformed value can't
silently skew mapping-wait bookkeeping or the resync audit trail.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional


class InvalidTimestampError(ValueError):
    """Raised when a timestamp sourced from configuration/environment is invalid."""


class TimestampValidator:
    """Validates ISO-8601 timestamps sourced from environment variables."""

    # A timestamp that drifts further than this from "now" is treated as
    # invalid - it almost certainly means the environment variable is stale
    # or was set incorrectly rather than reflecting a real binding event.
    MAX_CLOCK_SKEW = timedelta(days=1)

    @classmethod
    def validate(cls, raw_timestamp: Optional[str], *, reference_time: Optional[datetime] = None) -> datetime:
        """Parse and validate ``raw_timestamp``, returning a timezone-aware datetime.

        Raises:
            InvalidTimestampError: if the value is missing, not a valid
                ISO-8601 timestamp, or too far from ``reference_time``.
        """
        if raw_timestamp is None or not str(raw_timestamp).strip():
            raise InvalidTimestampError("Timestamp value is empty or missing")

        normalized = str(raw_timestamp).strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"

        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise InvalidTimestampError(
                f"'{raw_timestamp}' is not a valid ISO-8601 timestamp"
            ) from exc

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        reference = reference_time or datetime.now(timezone.utc)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=timezone.utc)

        skew = abs((parsed - reference).total_seconds())
        if skew > cls.MAX_CLOCK_SKEW.total_seconds():
            raise InvalidTimestampError(
                f"'{raw_timestamp}' deviates from the reference time by {skew:.0f}s, "
                f"which exceeds the allowed skew of {cls.MAX_CLOCK_SKEW.total_seconds():.0f}s"
            )

        return parsed

    @classmethod
    def is_valid(cls, raw_timestamp: Optional[str], *, reference_time: Optional[datetime] = None) -> bool:
        try:
            cls.validate(raw_timestamp, reference_time=reference_time)
            return True
        except InvalidTimestampError:
            return False
