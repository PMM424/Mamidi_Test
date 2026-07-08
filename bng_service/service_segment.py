"""BNG Service Segment orchestration for PW port binding creation.

After a PW (pseudowire) port binding is created, this module triggers the
NFM-P ``triggerResync`` API for the corresponding ``serviceTunnel`` instance
so the binding is reconciled immediately instead of waiting for the default
background resync cycle. This lets the overall "binding is visible/mapped"
wait shrink from the historical ~10 minutes down to ~2-3 minutes.
"""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional

from .config import BngResyncConfig
from .resync_client import ResyncClient, ResyncTriggerError
from .timestamp_validator import InvalidTimestampError, TimestampValidator

logger = logging.getLogger(__name__)


class PwBindingMappingTimeoutError(RuntimeError):
    """Raised when a PW port binding does not map within the allotted wait window."""


@dataclass(frozen=True)
class PwPortBinding:
    """A created PW port binding on a BNG service segment."""

    binding_id: str
    site_id: str
    port_name: str
    created_at: datetime = field(compare=False)

    @property
    def instance_name(self) -> str:
        return ResyncClient.build_service_tunnel_instance_name(self.site_id, self.binding_id)


class BngServiceSegment:
    """Creates PW port bindings and triggers the NFM-P resync afterwards."""

    def __init__(
        self,
        resync_client: Optional[ResyncClient] = None,
        config: Optional[BngResyncConfig] = None,
        mapping_status_check: Optional[Callable[[PwPortBinding], bool]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        """
        Args:
            resync_client: Client used to call the NFM-P resync API. A default
                one is built from environment configuration if omitted.
            config: Resolved :class:`BngResyncConfig`. Read from the
                environment if omitted.
            mapping_status_check: Optional callable that reports whether a
                binding has finished mapping. When omitted, no post-creation
                wait is performed (only the resync trigger runs).
            sleep_fn: Injectable sleep function, primarily for tests.
            clock: Injectable clock, primarily for tests.
        """
        self._config = config or BngResyncConfig.from_env()
        self._resync_client = resync_client or ResyncClient(
            base_url=self._config.resync_api_url,
            timeout_seconds=self._config.request_timeout_seconds,
            verify_ssl=self._config.verify_ssl,
        )
        self._mapping_status_check = mapping_status_check
        self._sleep_fn = sleep_fn
        self._clock = clock

    def create_pw_port_binding(self, site_id: str, port_name: str, binding_id: str) -> PwPortBinding:
        """Create a PW port binding, trigger its resync, then wait for it to map.

        Raises:
            ValueError: for missing required arguments.
            PwBindingMappingTimeoutError: if a ``mapping_status_check`` was
                provided and the binding does not map within the configured
                (2-3 minute) window.
        """
        if not site_id or not port_name or not binding_id:
            raise ValueError("site_id, port_name and binding_id are all required")

        binding = PwPortBinding(
            binding_id=binding_id,
            site_id=site_id,
            port_name=port_name,
            created_at=self._resolve_created_at(),
        )

        logger.info(
            "Created PW port binding '%s' on site '%s' port '%s'",
            binding_id,
            site_id,
            port_name,
        )

        self._trigger_resync(binding)
        self._wait_for_mapping(binding)
        return binding

    def _resolve_created_at(self) -> datetime:
        raw_timestamp = self._config.pw_binding_timestamp_override
        if not raw_timestamp:
            return self._clock()

        try:
            return TimestampValidator.validate(raw_timestamp, reference_time=self._clock())
        except InvalidTimestampError:
            logger.warning(
                "Ignoring invalid %s override ('%s'); falling back to the current time",
                BngResyncConfig.PW_BINDING_TIMESTAMP_ENV_VAR,
                raw_timestamp,
                exc_info=True,
            )
            return self._clock()

    def _trigger_resync(self, binding: PwPortBinding) -> None:
        try:
            self._resync_client.trigger_resync(
                instance_name=binding.instance_name,
                resync_self=True,
                resync_children=True,
            )
        except ResyncTriggerError:
            # A failed resync trigger shouldn't abort the binding workflow -
            # the mapping-status polling below acts as a fallback, at the
            # cost of falling back towards the (still-bounded) default wait.
            logger.exception(
                "Resync trigger failed for binding '%s'; continuing without it",
                binding.binding_id,
            )

    def _wait_for_mapping(self, binding: PwPortBinding) -> None:
        if self._mapping_status_check is None:
            return

        max_wait = self._config.mapping_max_wait_seconds
        interval = self._config.mapping_poll_interval_seconds
        elapsed = 0.0

        while True:
            if self._mapping_status_check(binding):
                logger.info(
                    "PW port binding '%s' mapped after %.0fs (limit %.0fs)",
                    binding.binding_id,
                    elapsed,
                    max_wait,
                )
                return

            if elapsed >= max_wait:
                break

            self._sleep_fn(interval)
            elapsed += interval

        raise PwBindingMappingTimeoutError(
            f"PW port binding '{binding.binding_id}' did not map within {max_wait:.0f}s"
        )
