"""BNG service segment orchestration.

The service segment creates a PW Port Binding, asks NFMP to resync the
corresponding service tunnel immediately, and then waits only for the shorter
mapping window expected after that resync.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Protocol
from urllib import request


RESYNC_ENDPOINT = "https://server:8443/nfmpv3service/api/v3/request"
TIMESTAMP_ENV_VAR = "BNG_SERVICE_MAPPING_TIMESTAMP"
DEFAULT_MAPPING_TIMEOUT_SECONDS = 180
DEFAULT_MAPPING_POLL_INTERVAL_SECONDS = 10
DEFAULT_SERVICE_TUNNEL_ID = 17501


class ConfigurationError(ValueError):
    """Raised when required runtime configuration is absent or invalid."""


class MappingTimeoutError(TimeoutError):
    """Raised when PW binding mapping is not observed in the expected window."""


class PortBindingClient(Protocol):
    """External PW Port Binding dependency used by the service segment."""

    def create_pw_port_binding(self, request_payload: Mapping[str, Any]) -> Any:
        """Create the PW Port Binding in the network service layer."""


class MappingRepository(Protocol):
    """Dependency used to check whether the PW binding has been mapped."""

    def get_pw_binding_mapping(self, binding_id: str) -> Any | None:
        """Return the mapped binding when available, otherwise ``None``."""


@dataclass(frozen=True)
class PortBindingResult:
    """Result returned after PW binding creation, resync, and mapping."""

    binding_id: str
    mapping: Any
    resync_response: Any
    requested_at: datetime


class ResyncClient:
    """Client for the NFMP generic object resync request API."""

    def __init__(
        self,
        endpoint: str = RESYNC_ENDPOINT,
        opener: Callable[[request.Request, float | None], Any] | None = None,
        timeout_seconds: float | None = 30,
    ) -> None:
        self.endpoint = endpoint
        self.opener = opener or request.urlopen
        self.timeout_seconds = timeout_seconds

    def trigger_service_tunnel_resync(
        self,
        site_id: str,
        service_tunnel_id: int = DEFAULT_SERVICE_TUNNEL_ID,
    ) -> Any:
        """Trigger a self-and-children resync for the service tunnel."""

        payload = {
            "generic.GenericObject.triggerResync": {
                "instanceName": f"serviceTunnel:from-{site_id}-id-{service_tunnel_id}",
                "resyncSelf": True,
                "resyncChildren": True,
            }
        }
        body = json.dumps(payload).encode("utf-8")
        http_request = request.Request(
            self.endpoint,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.opener(http_request, self.timeout_seconds) as response:
            response_body = response.read()

        if not response_body:
            return None

        return json.loads(response_body.decode("utf-8"))


class BNGServiceSegment:
    """Coordinates PW Port Binding creation and post-create resync."""

    def __init__(
        self,
        port_binding_client: PortBindingClient,
        mapping_repository: MappingRepository,
        resync_client: ResyncClient,
        *,
        timestamp_env_var: str = TIMESTAMP_ENV_VAR,
        mapping_timeout_seconds: float = DEFAULT_MAPPING_TIMEOUT_SECONDS,
        mapping_poll_interval_seconds: float = DEFAULT_MAPPING_POLL_INTERVAL_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.port_binding_client = port_binding_client
        self.mapping_repository = mapping_repository
        self.resync_client = resync_client
        self.timestamp_env_var = timestamp_env_var
        self.mapping_timeout_seconds = mapping_timeout_seconds
        self.mapping_poll_interval_seconds = mapping_poll_interval_seconds
        self.sleep = sleep
        self.clock = clock

    def create_pw_port_binding(
        self,
        site_id: str,
        binding_id: str,
        request_payload: Mapping[str, Any],
        *,
        service_tunnel_id: int = DEFAULT_SERVICE_TUNNEL_ID,
    ) -> PortBindingResult:
        """Create the binding, trigger resync, and wait for mapped state."""

        requested_at = validate_mapping_timestamp(
            os.environ.get(self.timestamp_env_var),
            self.timestamp_env_var,
        )
        self.port_binding_client.create_pw_port_binding(request_payload)
        resync_response = self.resync_client.trigger_service_tunnel_resync(
            site_id=site_id,
            service_tunnel_id=service_tunnel_id,
        )
        mapping = self._wait_for_mapping(binding_id)
        return PortBindingResult(
            binding_id=binding_id,
            mapping=mapping,
            resync_response=resync_response,
            requested_at=requested_at,
        )

    def _wait_for_mapping(self, binding_id: str) -> Any:
        deadline = self.clock() + self.mapping_timeout_seconds
        while True:
            mapping = self.mapping_repository.get_pw_binding_mapping(binding_id)
            if mapping is not None:
                return mapping

            remaining_seconds = deadline - self.clock()
            if remaining_seconds <= 0:
                raise MappingTimeoutError(
                    "PW binding mapping was not available within "
                    f"{self.mapping_timeout_seconds:.0f} seconds after resync"
                )

            self.sleep(min(self.mapping_poll_interval_seconds, remaining_seconds))


def validate_mapping_timestamp(value: str | None, env_var_name: str = TIMESTAMP_ENV_VAR) -> datetime:
    """Validate the timestamp that controls the PW binding mapping request.

    Accepted values are Unix epoch seconds or ISO-8601 timestamps with explicit
    timezone information. A timezone is required so all mapping checks are
    evaluated against a precise point in time.
    """

    if value is None or not value.strip():
        raise ConfigurationError(f"{env_var_name} must be set to a timestamp")

    candidate = value.strip()
    epoch_timestamp = _parse_epoch_timestamp(candidate, env_var_name)
    if epoch_timestamp is not None:
        return epoch_timestamp

    normalized = candidate[:-1] + "+00:00" if candidate.endswith("Z") else candidate
    try:
        timestamp = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ConfigurationError(
            f"{env_var_name} must be a valid ISO-8601 timestamp or Unix epoch seconds"
        ) from exc

    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ConfigurationError(f"{env_var_name} must include timezone information")

    return timestamp.astimezone(timezone.utc)


def _parse_epoch_timestamp(value: str, env_var_name: str) -> datetime | None:
    try:
        epoch_seconds = float(value)
    except ValueError:
        return None

    if epoch_seconds < 0:
        raise ConfigurationError(f"{env_var_name} cannot be before Unix epoch")

    try:
        return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc)
    except (OverflowError, OSError) as exc:
        raise ConfigurationError(f"{env_var_name} is outside the supported timestamp range") from exc
