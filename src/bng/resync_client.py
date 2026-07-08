"""NFMP v3 triggerResync API client."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import json
import urllib.error
import urllib.request


@dataclass(frozen=True)
class ResyncRequest:
    """Payload for generic.GenericObject.triggerResync."""

    instance_name: str
    resync_self: bool = True
    resync_children: bool = True

    def to_payload(self) -> dict[str, Any]:
        return {
            "generic.GenericObject.triggerResync": {
                "instanceName": self.instance_name,
                "resyncSelf": self.resync_self,
                "resyncChildren": self.resync_children,
            }
        }


@dataclass(frozen=True)
class ResyncResponse:
    """Response from the resync API."""

    success: bool
    status_code: int | None = None
    body: str | None = None
    error_message: str | None = None


def build_service_tunnel_instance_name(site_id: str, tunnel_id: int | str) -> str:
    """Build instance name: serviceTunnel:from-{SITE_ID}-id-{tunnel_id}."""
    return f"serviceTunnel:from-{site_id}-id-{tunnel_id}"


class ResyncClient:
    """Client for NFMP v3 triggerResync API."""

    def __init__(self, api_url: str, timeout_seconds: int = 30) -> None:
        self._api_url = api_url
        self._timeout_seconds = timeout_seconds

    def trigger_resync(self, request: ResyncRequest) -> ResyncResponse:
        payload = json.dumps(request.to_payload()).encode("utf-8")
        http_request = urllib.request.Request(
            self._api_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(http_request, timeout=self._timeout_seconds) as response:
                body = response.read().decode("utf-8")
                return ResyncResponse(
                    success=200 <= response.status < 300,
                    status_code=response.status,
                    body=body,
                )
        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            return ResyncResponse(
                success=False,
                status_code=exc.code,
                body=error_body,
                error_message=f"HTTP {exc.code}: {error_body}",
            )
        except urllib.error.URLError as exc:
            return ResyncResponse(
                success=False,
                error_message=f"Connection error: {exc.reason}",
            )
