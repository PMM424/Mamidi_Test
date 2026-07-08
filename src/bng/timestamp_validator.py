"""Validates the PW binding mapping timestamp from environment."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re

from .config import PW_BINDING_MAPPING_TIMESTAMP_ENV

# ISO-8601 UTC timestamps, e.g. 2026-07-08T16:43:00Z or 2026-07-08T16:43:00+00:00
ISO_8601_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)

# Mapping is considered stale after 10 minutes (legacy window).
MAX_MAPPING_AGE_SECONDS = 600


@dataclass(frozen=True)
class TimestampValidationResult:
    """Outcome of timestamp validation."""

    is_valid: bool
    parsed_timestamp: datetime | None = None
    error_message: str | None = None


def validate_mapping_timestamp(
    timestamp_value: str | None,
    *,
    reference_time: datetime | None = None,
    max_age_seconds: int = MAX_MAPPING_AGE_SECONDS,
) -> TimestampValidationResult:
    """
    Validate the PW binding mapping timestamp.

    The timestamp must be:
    - Present (non-empty)
    - ISO-8601 formatted
    - Not in the future
    - Within the allowed mapping window (default 10 minutes)
    """
    if not timestamp_value or not timestamp_value.strip():
        return TimestampValidationResult(
            is_valid=False,
            error_message=(
                f"Missing or empty {PW_BINDING_MAPPING_TIMESTAMP_ENV} environment variable"
            ),
        )

    value = timestamp_value.strip()
    if not ISO_8601_PATTERN.match(value):
        return TimestampValidationResult(
            is_valid=False,
            error_message=(
                f"Invalid timestamp format for {PW_BINDING_MAPPING_TIMESTAMP_ENV}: "
                f"expected ISO-8601 UTC (e.g. 2026-07-08T16:43:00Z), got '{value}'"
            ),
        )

    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return TimestampValidationResult(
            is_valid=False,
            error_message=f"Unable to parse timestamp '{value}'",
        )

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)

    now = reference_time or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    if parsed > now:
        return TimestampValidationResult(
            is_valid=False,
            parsed_timestamp=parsed,
            error_message=f"Timestamp '{value}' is in the future",
        )

    age_seconds = (now - parsed).total_seconds()
    if age_seconds > max_age_seconds:
        return TimestampValidationResult(
            is_valid=False,
            parsed_timestamp=parsed,
            error_message=(
                f"Timestamp '{value}' is older than {max_age_seconds} seconds "
                f"(age: {int(age_seconds)}s)"
            ),
        )

    return TimestampValidationResult(is_valid=True, parsed_timestamp=parsed)
