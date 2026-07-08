"""Client for the NFM-P v3 ``triggerResync`` API.

Example request this client issues (matching the acceptance criteria):

.. code-block:: json

    POST https://server:8443/nfmpv3service/api/v3/request
    {
        "generic.GenericObject.triggerResync": {
            "instanceName": "serviceTunnel:from-SITE_ID-id-17501",
            "resyncSelf": true,
            "resyncChildren": true
        }
    }
"""

import logging
from typing import Any, Dict, Optional

import requests

from .config import BngResyncConfig

logger = logging.getLogger(__name__)


class ResyncTriggerError(RuntimeError):
    """Raised when the resync API request fails."""


class ResyncClient:
    """Thin HTTP client around the ``generic.GenericObject.triggerResync`` API."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        verify_ssl: Optional[bool] = None,
        session: Optional[requests.Session] = None,
    ):
        config = BngResyncConfig.from_env()
        self._base_url = base_url or config.resync_api_url
        self._timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else config.request_timeout_seconds
        )
        self._verify_ssl = config.verify_ssl if verify_ssl is None else verify_ssl
        self._session = session or requests.Session()

    def trigger_resync(
        self,
        instance_name: str,
        resync_self: bool = True,
        resync_children: bool = True,
    ) -> Dict[str, Any]:
        """Trigger a resync for ``instance_name`` and return the parsed JSON response.

        Raises:
            ValueError: if ``instance_name`` is empty.
            ResyncTriggerError: if the HTTP request fails or returns an error status.
        """
        if not instance_name or not instance_name.strip():
            raise ValueError("instance_name is required to trigger a resync")

        payload = {
            "generic.GenericObject.triggerResync": {
                "instanceName": instance_name,
                "resyncSelf": resync_self,
                "resyncChildren": resync_children,
            }
        }

        logger.info(
            "Triggering resync for instance '%s' (resyncSelf=%s, resyncChildren=%s)",
            instance_name,
            resync_self,
            resync_children,
        )

        try:
            response = self._session.post(
                self._base_url,
                json=payload,
                timeout=self._timeout_seconds,
                verify=self._verify_ssl,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            logger.error("Resync trigger failed for instance '%s': %s", instance_name, exc)
            raise ResyncTriggerError(
                f"Failed to trigger resync for '{instance_name}': {exc}"
            ) from exc

        try:
            return response.json()
        except ValueError:
            return {}

    @staticmethod
    def build_service_tunnel_instance_name(site_id: str, binding_id: str) -> str:
        """Build the ``serviceTunnel:from-<SITE_ID>-id-<binding_id>`` instance name."""
        if not site_id or not str(site_id).strip():
            raise ValueError("site_id is required to build the resync instance name")
        if not binding_id or not str(binding_id).strip():
            raise ValueError("binding_id is required to build the resync instance name")
        return f"serviceTunnel:from-{site_id}-id-{binding_id}"
