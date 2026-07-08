"""BNG Service Segment: PW Port Binding creation with post-binding resync."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Callable

from .config import BngConfig, LEGACY_MAPPING_WAIT_SECONDS, RESYNC_MAPPING_WAIT_SECONDS
from .resync_client import ResyncClient, ResyncRequest, build_service_tunnel_instance_name
from .timestamp_validator import TimestampValidationResult, validate_mapping_timestamp


@dataclass(frozen=True)
class PwPortBindingResult:
    """Result of PW Port Binding creation."""

    binding_id: str
    site_id: str
    tunnel_id: int | str
    instance_name: str


@dataclass(frozen=True)
class ServiceSegmentResult:
    """Outcome of the full BNG service segment flow."""

    success: bool
    binding: PwPortBindingResult | None = None
    resync_triggered: bool = False
    mapping_wait_seconds: int = 0
    timestamp_validation: TimestampValidationResult | None = None
    error_message: str | None = None


class BngServiceSegment:
    """
    Orchestrates PW Port Binding creation and post-binding resync.

    After PW Port Binding is created, triggerResync is invoked to accelerate
    binding mapping from the legacy 10-minute wait down to ~2-3 minutes.
    """

    def __init__(
        self,
        config: BngConfig | None = None,
        resync_client: ResyncClient | None = None,
        *,
        create_pw_binding_fn: Callable[[str, int | str], PwPortBindingResult] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._config = config or BngConfig.from_env()
        self._resync_client = resync_client or ResyncClient(
            self._config.resync_api_url,
            self._config.resync_timeout_seconds,
        )
        self._create_pw_binding = create_pw_binding_fn or self._default_create_pw_binding
        self._sleep = sleep_fn or time.sleep

    def execute(self, site_id: str, tunnel_id: int | str) -> ServiceSegmentResult:
        """
        Run the BNG service segment:
        1. Validate PW_BINDING_MAPPING_TIMESTAMP
        2. Create PW Port Binding
        3. Trigger resync via NFMP v3 API
        4. Wait for accelerated mapping (~2-3 min vs legacy 10 min)
        """
        timestamp_result = validate_mapping_timestamp(
            self._config.pw_binding_mapping_timestamp
        )
        if not timestamp_result.is_valid:
            return ServiceSegmentResult(
                success=False,
                timestamp_validation=timestamp_result,
                error_message=timestamp_result.error_message,
            )

        try:
            binding = self._create_pw_binding(site_id, tunnel_id)
        except Exception as exc:  # noqa: BLE001 - surface binding failures to caller
            return ServiceSegmentResult(
                success=False,
                timestamp_validation=timestamp_result,
                error_message=f"PW Port Binding creation failed: {exc}",
            )

        resync_response = self._resync_client.trigger_resync(
            ResyncRequest(instance_name=binding.instance_name)
        )
        if not resync_response.success:
            return ServiceSegmentResult(
                success=False,
                binding=binding,
                resync_triggered=False,
                timestamp_validation=timestamp_result,
                error_message=(
                    f"Resync API call failed after PW Port Binding creation: "
                    f"{resync_response.error_message or resync_response.body}"
                ),
            )

        mapping_wait = self._config.mapping_wait_seconds
        self._sleep(mapping_wait)

        return ServiceSegmentResult(
            success=True,
            binding=binding,
            resync_triggered=True,
            mapping_wait_seconds=mapping_wait,
            timestamp_validation=timestamp_result,
        )

    @staticmethod
    def _default_create_pw_binding(site_id: str, tunnel_id: int | str) -> PwPortBindingResult:
        instance_name = build_service_tunnel_instance_name(site_id, tunnel_id)
        binding_id = f"pw-binding-{site_id}-{tunnel_id}"
        return PwPortBindingResult(
            binding_id=binding_id,
            site_id=site_id,
            tunnel_id=tunnel_id,
            instance_name=instance_name,
        )

    @property
    def legacy_mapping_wait_seconds(self) -> int:
        return LEGACY_MAPPING_WAIT_SECONDS

    @property
    def resync_mapping_wait_seconds(self) -> int:
        return RESYNC_MAPPING_WAIT_SECONDS
