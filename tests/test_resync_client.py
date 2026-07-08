"""Tests for the NFM-P v3 triggerResync API client."""

import unittest
from unittest.mock import MagicMock

import requests

from bng_service.resync_client import ResyncClient, ResyncTriggerError


class TestResyncClientPositive(unittest.TestCase):
    """Positive test cases: valid requests are sent and parsed correctly."""

    def test_trigger_resync_posts_expected_payload_and_returns_response(self):
        session = MagicMock(spec=requests.Session)
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.json.return_value = {"status": "ok"}
        session.post.return_value = mock_response

        client = ResyncClient(
            base_url="https://server:8443/nfmpv3service/api/v3/request",
            timeout_seconds=5,
            verify_ssl=True,
            session=session,
        )

        result = client.trigger_resync("serviceTunnel:from-SITE_ID-id-17501")

        self.assertEqual(result, {"status": "ok"})
        session.post.assert_called_once_with(
            "https://server:8443/nfmpv3service/api/v3/request",
            json={
                "generic.GenericObject.triggerResync": {
                    "instanceName": "serviceTunnel:from-SITE_ID-id-17501",
                    "resyncSelf": True,
                    "resyncChildren": True,
                }
            },
            timeout=5,
            verify=True,
        )

    def test_build_service_tunnel_instance_name_matches_expected_format(self):
        instance_name = ResyncClient.build_service_tunnel_instance_name("SITE_ID", "17501")

        self.assertEqual(instance_name, "serviceTunnel:from-SITE_ID-id-17501")


class TestResyncClientNegative(unittest.TestCase):
    """Negative test cases: failures and invalid input are surfaced clearly."""

    def test_trigger_resync_raises_on_http_error(self):
        session = MagicMock(spec=requests.Session)
        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = requests.HTTPError("500 Server Error")
        session.post.return_value = mock_response

        client = ResyncClient(base_url="https://server:8443/nfmpv3service/api/v3/request", session=session)

        with self.assertRaises(ResyncTriggerError):
            client.trigger_resync("serviceTunnel:from-SITE_ID-id-17501")

    def test_trigger_resync_rejects_empty_instance_name(self):
        session = MagicMock(spec=requests.Session)
        client = ResyncClient(base_url="https://server:8443/nfmpv3service/api/v3/request", session=session)

        with self.assertRaises(ValueError):
            client.trigger_resync("")

        with self.assertRaises(ValueError):
            ResyncClient.build_service_tunnel_instance_name("", "17501")

        session.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
