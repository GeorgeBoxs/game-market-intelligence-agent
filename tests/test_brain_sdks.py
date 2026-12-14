"""Provider contracts with fictional AppBrain responses and no API calls."""

import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chartharbor.models import ProviderError
from chartharbor.providers import brain


@patch.object(brain, "get_json")
class LibraryTests(unittest.TestCase):
    def test_one_call_per_package_for_both_products(self, http):
        http.side_effect = [
            {
                "package": "org.example.cove",
                "versionString": "1.2.3-beta",
                "libraries": ["Unity Ads", "firebase_analytics", "Unity Ads"],
                "developerEmail": "private@example.org",
                "estimatedRecentDownloads": 0,
            },
            {"package": "org.example.lake", "libraries": ["example.sdk"]},
        ]
        metrics, rows = brain.lookup(
            "mock", "android", ["org.example.cove", "org.example.lake", "org.example.cove"]
        )
        self.assertEqual(http.call_count, 2)
        self.assertEqual([(m.app_id, m.value) for m in metrics], [("org.example.cove", 0)])
        self.assertEqual(
            rows[0],
            {
                "store": "android",
                "app_id": "org.example.cove",
                "version": "1.2.3-beta",
                "sdks": ["Unity Ads", "firebase_analytics"],
                "coverage": "complete",
            },
        )
        self.assertEqual(rows[1]["sdks"], ["example.sdk"])
        self.assertIsNone(rows[1]["version"])

    def test_empty_list_distinct_from_unavailable(self, http):
        for extra, coverage in [
            ({}, "unknown"),
            ({"libraries": None}, "unknown"),
            ({"libraries": "sdk"}, "unknown"),
            ({"libraries": []}, "complete"),
        ]:
            with self.subTest(extra=extra):
                http.return_value = {"package": "ios-123", **extra}
                metrics, (row,) = brain.lookup("mock", "ios", ["123"])
                self.assertEqual(
                    parse_qs(urlsplit(http.call_args.args[0]).query)["package"], ["ios-123"]
                )
                self.assertEqual(metrics, [])
                self.assertEqual(row["app_id"], "123")
                self.assertEqual(row["sdks"], [])
                self.assertEqual(row["coverage"], coverage)

    def test_untrusted_values_cannot_export_payloads_or_key(self, http):
        http.return_value = {
            "package": "ios-123",
            "versionString": "mock",
            "libraries": [
                {"name": "secret"},
                "valid_sdk",
                "https://example.org",
                "a" * 100,
                "task\ntext",
                "sdk-mock",
                "key=value",
                "<script>",
            ],
        }
        _, (row,) = brain.lookup("mock", "ios", ["123"])
        self.assertEqual(row["sdks"], ["valid_sdk"])
        self.assertEqual(row["coverage"], "partial")
        self.assertIsNone(row["version"])

    def test_truncation_is_visible(self, http):
        http.return_value = {
            "package": "ios-123",
            "libraries": [f"sdk{i}" for i in range(brain.MAX_LIBRARIES + 1)],
        }
        _, (row,) = brain.lookup("mock", "ios", ["123"])
        self.assertEqual(len(row["sdks"]), brain.MAX_LIBRARIES)
        self.assertEqual(row["coverage"], "partial")

    def test_preflight_validates_entire_request(self, http):
        for ids in [["123", "123,456"], ["123", None], "123", []]:
            with self.assertRaises(ProviderError):
                brain.lookup("mock", "ios", ids)
        for key in ["", "mock\x00", "two words", None]:
            with self.assertRaises(ProviderError):
                brain.lookup(key, "ios", ["123"])
        http.assert_not_called()

    def test_rejects_misattribution_and_no_credential_retry(self, http):
        http.return_value = {"package": "ios-321", "libraries": ["sdk1"]}
        with self.assertRaises(ProviderError):
            brain.lookup("mock", "ios", ["123"])
        http.assert_called_once()
