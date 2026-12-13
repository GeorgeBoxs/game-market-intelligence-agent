"""Contract checks with offline, fictional responses."""

import unittest
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chartharbor.models import Entry, ProviderError
from chartharbor.providers import aso, brain, spy

DAY = date(2024, 2, 10)


def query(call):
    return parse_qs(urlsplit(call.args[0]).query)


class CredentialTests(unittest.TestCase):
    def test_missing_keys_never_touch_the_network(self):
        requests = [
            (spy, spy.fetch, ("ios", "GB", "strategy", DAY, 1)),
            (brain, brain.estimates, ("android", ["org.example.cove"])),
            (aso, aso.fetch, ("ios", "GB", "games", 1)),
        ]
        for module, call, args in requests:
            with self.subTest(module=module.__name__), patch.object(module, "get_json") as http:
                with self.assertRaises(ProviderError):
                    call("", *args)
                http.assert_not_called()


class SpyTests(unittest.TestCase):
    @patch.object(spy, "get_json")
    def test_android_chart_queries_one_day_and_no_metadata(self, http):
        http.return_value = {
            "data": [
                {
                    "date": DAY.isoformat(),
                    "country": "CA",
                    "category": "GAME_STRATEGY",
                    "collection": "topselling_free",
                    "app": "org.example.cove",
                    "rank": 1,
                }
            ]
        }
        chart = spy.fetch("mock", "android", "CA", "strategy", DAY, 1)
        chart.validate()
        self.assertEqual(chart.entries[0].app_id, "org.example.cove")
        http.assert_called_once()
        call = http.call_args
        self.assertEqual(urlsplit(call.args[0]).path, "/v1/play/rankings")
        self.assertEqual(call.kwargs["headers"], {"API-KEY": "mock"})
        self.assertNotIn("platform", query(call))
        self.assertEqual(query(call)["limit"], ["1"])
        self.assertEqual(query(call)["date_end"], [DAY.isoformat()])

    @patch.object(spy, "get_json")
    def test_mixed_storefront_rejected(self, http):
        http.return_value = {
            "data": [
                {
                    "date": DAY.isoformat(),
                    "country": "GB",
                    "category": "GAMES",
                    "platform": "iPhone",
                    "collection": "Free",
                    "app": "123",
                    "rank": 1,
                }
            ]
        }
        with self.assertRaises(ProviderError):
            spy.fetch("mock", "ios", "CA", "games", DAY, 1)
        self.assertEqual(query(http.call_args)["platform"], ["iPhone"])

    @patch.object(spy, "get_json")
    def test_estimates_cover_whole_month_and_preserve_zero(self, http):
        http.return_value = [
            {"id": "123", "month": "2024-02", "downloads": 15, "revenue": 0},
            {"id": "124", "month": "2024-02", "downloads": None},
        ]
        downloads, revenue = spy.estimates("mock", "ios", ["123", "124"], DAY, DAY)
        for metric in (downloads, revenue):
            metric.validate()
            self.assertEqual(metric.country, "GLOBAL")
            self.assertEqual(metric.start, DAY.replace(day=1))
            self.assertEqual(metric.end, DAY.replace(day=29))
        self.assertEqual((revenue.value, revenue.unit), (0, "unknown"))
        self.assertEqual(query(http.call_args)["id"], ["123,124"])
        self.assertNotIn("country", query(http.call_args))

    @patch.object(spy, "get_json")
    def test_reject_invalid_billing_scope_before_request(self, http):
        for ids, end in [(["123,124"], DAY), (["123"], DAY.replace(year=2025))]:
            with self.assertRaises(ProviderError):
                spy.estimates("mock", "ios", ids, DAY, end)
        http.assert_not_called()

    @patch.object(spy, "get_json")
    def test_irrelevant_estimates_rejected(self, http):
        http.return_value = [{"id": "123", "month": "2023-02", "downloads": 80}]
        with self.assertRaises(ProviderError):
            spy.estimates("mock", "ios", ["123"], DAY, DAY)


class BrainTests(unittest.TestCase):
    @patch.object(brain, "get_json")
    def test_rolling_window_and_unique_queries(self, http):
        http.return_value = {"package": "ios-123", "estimatedRecentDownloads": 120}
        (metric,) = brain.estimates("mock", "ios", ["123", "123"])
        metric.validate()
        http.assert_called_once()
        self.assertEqual(query(http.call_args)["package"], ["ios-123"])
        self.assertEqual((metric.end - metric.start).days, 29)
        self.assertEqual(metric.app_id, "123")

    @patch.object(brain, "get_json")
    def test_missing_value_and_sanitized_failure(self, http):
        http.return_value = {"package": "org.example.harbor", "estimatedDownloads": 100}
        self.assertEqual(brain.estimates("mock", "android", ["org.example.harbor"]), [])
        http.side_effect = ProviderError("failed query apikey=mock")
        with self.assertRaises(ProviderError) as caught:
            brain.estimates("mock", "android", ["org.example.harbor"])
        self.assertNotIn("mock", str(caught.exception))


class AsoTests(unittest.TestCase):
    categories = {"code": 200, "data": [{"name": "Games", "category_id": "GAME"}]}
    created = {"code": 201, "data": {"ticket_id": 121}}

    @patch.object(aso.time, "sleep")
    @patch.object(aso, "get_json")
    def test_poll_same_report_until_ready(self, http, sleep):
        app = {"app_id": "123", "title": "Cove", "publisher": {"name": "Example Studio"}}
        http.side_effect = [
            self.categories,
            self.created,
            {"code": 202},
            {"code": 200, "data": {"apps": [{"app": app, "rank": {"value": 1}}]}},
        ]
        chart = aso.fetch("mock", "ios", "CA", "games", 1)
        chart.validate()
        self.assertEqual(chart.entries, (Entry("123", "Cove", "Example Studio", 1),))
        reference, create, poll, again = http.call_args_list
        self.assertEqual(reference.kwargs["headers"]["Authorization"], "Bearer mock")
        self.assertEqual(query(create)["category_id"], ["GAME"])
        self.assertEqual(query(create)["ios_device"], ["IPHONE"])
        self.assertEqual(query(poll), {"ticket_id": ["121"]})
        self.assertEqual(poll, again)

    @patch.object(aso.time, "sleep")
    @patch.object(aso, "get_json")
    def test_polling_is_bounded(self, http, sleep):
        http.side_effect = [self.categories, self.created] + [{"code": 202}] * aso.POLL_ATTEMPTS
        with self.assertRaisesRegex(ProviderError, "pending"):
            aso.fetch("mock", "android", "GB", "games", 1)
        self.assertEqual(http.call_count, 2 + aso.POLL_ATTEMPTS)
        self.assertNotIn("ios_device", query(http.call_args_list[1]))

    @patch.object(aso, "get_json")
    def test_no_report_without_matching_category(self, http):
        http.return_value = self.categories
        with self.assertRaises(ProviderError):
            aso.fetch("mock", "android", "GB", "strategy", 1)
        http.assert_called_once()
