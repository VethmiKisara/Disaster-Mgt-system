"""Run from backend with python -m unittest test_twitterapi_io."""
import unittest
from unittest.mock import Mock, patch

from services.twitterapi_io import TwitterApiIoClient, TwitterApiIoConfig, TwitterApiIoError


def reply(status, payload):
    response = Mock(status_code=status, text=str(payload))
    response.json.return_value = payload
    return response


@patch("services.twitterapi_io.requests.get")
class SearchFallbackTests(unittest.TestCase):
    def setUp(self):
        self.client = TwitterApiIoClient(TwitterApiIoConfig("https://example.test", "unused"))

    def test_shutdown_stops_before_other_auth_or_path(self, get):
        get.return_value = reply(410, {"code": "service_discontinued"})
        with self.assertRaisesRegex(TwitterApiIoError, "service_discontinued"):
            self.client.search("flood")
        self.assertEqual(get.call_count, 1)

    def test_shutdown_on_alternate_path_stops_too(self, get):
        gone = reply(410, {"code": "service_discontinued"})
        get.side_effect = [reply(404, {}), reply(404, {}), gone, gone]
        with self.assertRaisesRegex(TwitterApiIoError, "service_discontinued"):
            self.client.search("flood")
        self.assertEqual(get.call_count, 3)

    def test_retired_path_does_not_mean_retired_service(self, get):
        old_path = reply(410, {"code": "endpoint_gone"})
        get.side_effect = [old_path, old_path, reply(200, {"tweets": []})]
        self.assertEqual(self.client.search("flood"), {"tweets": []})
        self.assertTrue(get.call_args.args[0].endswith("/v1/tweets/search"))

    def test_auth_fallback_still_works(self, get):
        get.side_effect = [reply(401, {}), reply(200, {"tweets": []})]
        self.assertEqual(self.client.search("flood"), {"tweets": []})
        self.assertIn("Authorization", get.call_args.kwargs["headers"])
