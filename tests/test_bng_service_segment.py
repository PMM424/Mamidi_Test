import json
import os
import unittest
from datetime import timezone
from unittest.mock import Mock, patch

from bng_service.segment import (
    DEFAULT_MAPPING_TIMEOUT_SECONDS,
    BNGServiceSegment,
    ConfigurationError,
    ResyncClient,
    TIMESTAMP_ENV_VAR,
    validate_mapping_timestamp,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class BNGServiceSegmentTests(unittest.TestCase):
    def test_creates_pw_binding_then_triggers_resync_and_waits_for_mapping(self):
        port_binding_client = Mock()
        mapping_repository = Mock()
        mapping_repository.get_pw_binding_mapping.return_value = {"state": "mapped"}
        opener = Mock(return_value=FakeResponse({"status": "ok"}))
        segment = BNGServiceSegment(
            port_binding_client=port_binding_client,
            mapping_repository=mapping_repository,
            resync_client=ResyncClient(opener=opener),
            sleep=Mock(),
        )

        with patch.dict(os.environ, {TIMESTAMP_ENV_VAR: "2026-07-08T16:43:00Z"}, clear=True):
            result = segment.create_pw_port_binding(
                site_id="SITE_ID",
                binding_id="binding-1",
                request_payload={"pwPortId": "pw-1"},
            )

        port_binding_client.create_pw_port_binding.assert_called_once_with({"pwPortId": "pw-1"})
        mapping_repository.get_pw_binding_mapping.assert_called_once_with("binding-1")
        self.assertEqual({"state": "mapped"}, result.mapping)
        self.assertEqual({"status": "ok"}, result.resync_response)

        http_request, timeout_seconds = opener.call_args.args
        self.assertEqual("https://server:8443/nfmpv3service/api/v3/request", http_request.full_url)
        self.assertEqual(30, timeout_seconds)
        self.assertEqual("POST", http_request.get_method())
        self.assertEqual("application/json", http_request.headers["Content-type"])
        self.assertEqual(
            {
                "generic.GenericObject.triggerResync": {
                    "instanceName": "serviceTunnel:from-SITE_ID-id-17501",
                    "resyncSelf": True,
                    "resyncChildren": True,
                }
            },
            json.loads(http_request.data.decode("utf-8")),
        )
        self.assertEqual(180, DEFAULT_MAPPING_TIMEOUT_SECONDS)

    def test_accepts_epoch_timestamp_and_custom_service_tunnel(self):
        port_binding_client = Mock()
        mapping_repository = Mock()
        mapping_repository.get_pw_binding_mapping.return_value = {"state": "mapped"}
        opener = Mock(return_value=FakeResponse({}))
        segment = BNGServiceSegment(
            port_binding_client=port_binding_client,
            mapping_repository=mapping_repository,
            resync_client=ResyncClient(opener=opener),
            sleep=Mock(),
        )

        with patch.dict(os.environ, {TIMESTAMP_ENV_VAR: "1783538580"}, clear=True):
            result = segment.create_pw_port_binding(
                site_id="site-a",
                binding_id="binding-2",
                request_payload={},
                service_tunnel_id=18001,
            )

        self.assertEqual(timezone.utc, result.requested_at.tzinfo)
        http_request = opener.call_args.args[0]
        self.assertEqual(
            "serviceTunnel:from-site-a-id-18001",
            json.loads(http_request.data.decode("utf-8"))["generic.GenericObject.triggerResync"][
                "instanceName"
            ],
        )

    def test_rejects_missing_timestamp_before_creating_binding(self):
        port_binding_client = Mock()
        mapping_repository = Mock()
        resync_client = Mock()
        segment = BNGServiceSegment(
            port_binding_client=port_binding_client,
            mapping_repository=mapping_repository,
            resync_client=resync_client,
        )

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ConfigurationError):
                segment.create_pw_port_binding("site-a", "binding-3", {})

        port_binding_client.create_pw_port_binding.assert_not_called()
        resync_client.trigger_service_tunnel_resync.assert_not_called()
        mapping_repository.get_pw_binding_mapping.assert_not_called()

    def test_rejects_invalid_timestamp(self):
        with self.assertRaises(ConfigurationError):
            validate_mapping_timestamp("not-a-timestamp")


if __name__ == "__main__":
    unittest.main()
