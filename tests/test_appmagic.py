"""Offline tests for the AppMagic application history contract."""

import base64
import unittest
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chartharbor.models import ProviderError
from chartharbor.providers import appmagic

START = date(2025, 1, 5)
END = date(2025, 1, 7)
ARGS = ("fixture", "example:only", "ios", "CA", ["7654"], START, END)
ROW = {
    "store": 2,
    "store_application_id": "7654",
    "country": "CA",
    "date": "2025-01-05",
    "downloads": 0,
    "revenue": 15,
}


@patch.object(appmagic, "get_json")
class AppMagicTests(unittest.TestCase):
    def test_scoped_request_and_daily_values(self, request):
        request.return_value = [
            ROW,
            ROW | {"category_id": 123},
            ROW | {"date": END.isoformat(), "downloads": 9, "revenue": None},
        ]
        result = appmagic.estimates(*ARGS)
        request.assert_called_once()
        url = request.call_args.args[0]
        self.assertNotIn("fixture", url)
        self.assertNotIn("example", url)
        auth = request.call_args.kwargs["headers"]["Authorization"]
        self.assertTrue(auth.startswith("Basic "))
        self.assertEqual(base64.b64decode(auth[6:]), b"fixture:example:only")
        self.assertEqual(
            parse_qs(urlsplit(url).query),
            {
                "store": ["2"],
                "country": ["CA"],
                "store_application_id": ["7654"],
                "date_from": [START.isoformat()],
                "date_to": [END.isoformat()],
                "aggregation": ["daily"],
            },
        )
        for metric in result:
            metric.validate()
            self.assertEqual(metric.start, metric.end)
            self.assertEqual(metric.provider, "appmagic")
        self.assertEqual(
            [(m.start, m.name, m.value, m.unit) for m in result],
            [
                (START, "downloads", 0, "count"),
                (START, "revenue", 15, "USD"),
                (END, "downloads", 9, "count"),
            ],
        )

    def test_one_call_per_distinct_native_id(self, request):
        request.side_effect = [
            [ROW | {"store": 1, "store_application_id": app, "country": "WW"}]
            for app in ("example.one", "example.two")
        ]
        result = appmagic.estimates(
            "fixture",
            "example",
            "android",
            "GLOBAL",
            ["example.one", "example.one", "example.two"],
            START,
            END,
        )
        self.assertEqual(request.call_count, 2)
        self.assertEqual({m.app_id for m in result}, {"example.one", "example.two"})
        self.assertTrue(all(m.country == "GLOBAL" for m in result))
        query = parse_qs(urlsplit(request.call_args.args[0]).query)
        self.assertEqual(query["store"], ["1"])
        self.assertEqual(query["country"], ["WW"])

    def test_invalid_inputs_never_call_provider(self, request):
        for i, value in [
            (0, "bad:login"),
            (1, ""),
            (2, "ipad"),
            (3, "WW"),
            (4, []),
            (4, ["123", "example.android"]),
            (5, date(2014, 12, 31)),
            (6, date(2024, 1, 1)),
        ]:
            args = list(ARGS)
            args[i] = value
            with self.assertRaises(ProviderError):
                appmagic.estimates(*args)
        request.assert_not_called()

    def test_rejects_bad_data(self, request):
        for change in [
            {"store": 3},
            {"country": "AU"},
            {"store_application_id": "987"},
            {"date": "2025-01-08"},
            {"downloads": True},
            {"revenue": -1},
            {"downloads": 5},
        ]:
            with self.subTest(change=change):
                request.return_value = [ROW, ROW | change]
                with self.assertRaises(ProviderError):
                    appmagic.estimates(*ARGS)

    def test_does_not_repeat_failed_requests(self, request):
        request.side_effect = ProviderError("Provider returned HTTP 429")
        with self.assertRaises(ProviderError):
            appmagic.estimates(*ARGS)
        request.assert_called_once()
