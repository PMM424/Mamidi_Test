"""Configuration for BNG Service Segment operations."""

import os
from dataclasses import dataclass

# Environment variable controlling PW binding mapping timestamp validation.
PW_BINDING_MAPPING_TIMESTAMP_ENV = "PW_BINDING_MAPPING_TIMESTAMP"

# Wait durations (seconds)
LEGACY_MAPPING_WAIT_SECONDS = 600  # 10 minutes without resync
RESYNC_MAPPING_WAIT_SECONDS = 150  # ~2.5 minutes with resync (target: 2-3 min)

# NFMP v3 resync API defaults
DEFAULT_RESYNC_API_URL = "https://server:8443/nfmpv3service/api/v3/request"
DEFAULT_RESYNC_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class BngConfig:
    """Runtime configuration loaded from environment."""

    resync_api_url: str
    pw_binding_mapping_timestamp: str | None
    mapping_wait_seconds: int
    resync_timeout_seconds: int

    @classmethod
    def from_env(cls) -> "BngConfig":
        use_resync = os.getenv("BNG_USE_RESYNC", "true").lower() == "true"
        return cls(
            resync_api_url=os.getenv("NFMP_RESYNC_API_URL", DEFAULT_RESYNC_API_URL),
            pw_binding_mapping_timestamp=os.getenv(PW_BINDING_MAPPING_TIMESTAMP_ENV),
            mapping_wait_seconds=(
                RESYNC_MAPPING_WAIT_SECONDS if use_resync else LEGACY_MAPPING_WAIT_SECONDS
            ),
            resync_timeout_seconds=int(
                os.getenv("NFMP_RESYNC_TIMEOUT_SECONDS", str(DEFAULT_RESYNC_TIMEOUT_SECONDS))
            ),
        )
