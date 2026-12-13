"""Network-free contracts for the two optional bearer-token providers."""

import unittest
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chartharbor.models import ProviderError
from chartharbor.providers import apify, appfigures

DAY = date(2025, 1, 2)
TOKEN = "fixture-only"


def chart_row(rank):
    return {
        "type": "chart",
        "category": "GAME_STRATEGY",
        "chart": "TOP_FREE",
        "appId": f"example.game{rank}",
        "title": f"Game {rank}",
        "developer": "Example Studio",
        "country": "ca",
        "chartDate": DAY.isoformat(),
        "rank": rank,
    }


@patch.object(apify, "get_json")
class ApifyTests(unittest.TestCase):
    def test_scoped_run_with_billing_cap(self, request):
        request.return_value = [chart_row(2), chart_row(1)]
        result = apify.fetch(TOKEN, "CA", "strategy", 2)
        result.validate()
        self.assertEqual(result.day, DAY)
        self.assertEqual([e.rank for e in result.entries], [1, 2])
        self.assertEqual(result.entries[0].app_id, "example.game1")
        url = request.call_args.args[0]
        self.assertNotIn(TOKEN, url)
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["maxTotalChargeUsd"], ["0.10"])
        self.assertEqual(query["maxItems"], ["2"])
        options = request.call_args.kwargs
        self.assertEqual(options["headers"]["Authorization"], f"Bearer {TOKEN}")
        data = options["data"]
        self.assertEqual(data["countries"], ["ca"])
        self.assertEqual(data["categories"], ["GAME_STRATEGY"])
        self.assertEqual(data["maxRank"], 2)
        self.assertFalse(data["includeDetails"])
        self.assertEqual(data["reviewsPerGame"], 0)

    def test_refuses_unusable_charts(self, request):
        for change in [
            {"type": "review"},
            {"category": "GAME"},
            {"chart": "GROSSING"},
            {"country": "mx"},
            {"chartDate": "2025-01-03"},
            {"rank": 1},
            {"appId": "example.game1"},
            {"title": None},
        ]:
            with self.subTest(change=change):
                request.return_value = [chart_row(1), chart_row(2) | change]
                with self.assertRaises(ProviderError):
                    apify.fetch(TOKEN, "CA", "strategy", 2)

    def test_no_out_of_bounds_call_or_retry(self, request):
        for depth in (0, 101):
            with self.assertRaises(ProviderError):
                apify.fetch(TOKEN, "CA", "games", depth)
        request.assert_not_called()
        request.side_effect = ProviderError("Timeout")
        with self.assertRaises(ProviderError):
            apify.fetch(TOKEN, "CA", "games", 1)
        request.assert_called_once()


@patch.object(appfigures, "get_json")
class AppfiguresTests(unittest.TestCase):
    def test_batch_product_mapping_and_missing_values(self, request):
        request.return_value = {
            "123": {"2025-01-02": {"CA": {"downloads": 0, "revenue": None}}},
            "456": {
                "2025-01-02": {
                    "CA": {
                        "product_id": 456,
                        "downloads": None,
                        "revenue": "12.34",
                        "iso": "CA",
                        "date": "2025-01-02",
                    }
                }
            },
        }
        metrics = appfigures.estimates(
            TOKEN,
            "ios",
            "CA",
            {"123": "9001", "456": "9002"},
            DAY,
            DAY,
        )
        request.assert_called_once()
        url = request.call_args.args[0]
        self.assertNotIn(TOKEN, url)
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["products"], ["123,456"])
        self.assertEqual(query["group_by"], ["product,date,country"])
        self.assertEqual(query["start_date"], ["2025-01-02"])
        self.assertEqual(query["countries"], ["CA"])
        self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], f"Bearer {TOKEN}")
        for metric in metrics:
            metric.validate()
            self.assertEqual((metric.start, metric.end, metric.country), (DAY, DAY, "CA"))
        self.assertEqual(
            [(m.app_id, m.name, m.value, m.unit) for m in metrics],
            [("9001", "downloads", 0, "count"), ("9002", "revenue", 12.34, "unknown")],
        )

    def test_empty_or_invalid_product_filter_never_calls_api(self, request):
        for products in ({}, {"a": "9001"}, {"1": ""}, {"1": "9001", "2": "9001"}):
            with self.assertRaises(ProviderError):
                appfigures.estimates(TOKEN, "ios", "CA", products, DAY, DAY)
        request.assert_not_called()

    def test_rejects_mismatched_and_malformed_estimates(self, request):
        for row in [
            {"downloads": True},
            {"revenue": "NaN"},
            {"downloads": -1},
            {"iso": "MX", "downloads": 40},
            {"product_id": "2", "downloads": 3},
            {"date": "2025-01-01", "downloads": 2},
            {"error": "quota"},
        ]:
            with self.subTest(row=row):
                request.return_value = {"1": {DAY.isoformat(): {"CA": row}}}
                with self.assertRaises(ProviderError):
                    appfigures.estimates(TOKEN, "android", "CA", {"1": "example.one"}, DAY, DAY)
