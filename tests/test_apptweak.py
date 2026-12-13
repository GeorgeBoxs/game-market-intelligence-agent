"""Synthetic AppTweak history fixtures. No API key or network required."""

import unittest
from datetime import date, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chartharbor.models import ProviderError
from chartharbor.providers import apptweak

START = date(2024, 3, 1)
END = date(2024, 3, 2)


@patch.object(apptweak, "get_json")
class AppTweakTests(unittest.TestCase):
    def test_device_country_date_and_currency(self, http):
        for store, device, app_id in [
            ("ios", "iphone", "123"),
            ("android", "android", "org.example.cove"),
        ]:
            with self.subTest(store=store):
                http.return_value = {
                    "result": {
                        app_id: {
                            "downloads": [
                                {"date": "2024-03-01", "value": 0, "precision": 1},
                                {"date": "2024-03-02", "value": None},
                            ],
                            "revenues": [
                                {"date": "2024-03-01", "value": None},
                                {"date": "2024-03-02", "value": 38, "currency": "CAD"},
                            ],
                        }
                    }
                }
                downloads, revenue = apptweak.estimates("mock", store, "CA", [app_id], START, END)
                downloads.validate()
                revenue.validate()
                self.assertEqual(
                    (downloads.start, downloads.end, downloads.value), (START, START, 0)
                )
                self.assertEqual((revenue.start, revenue.unit, revenue.country), (END, "CAD", "CA"))
                call = http.call_args
                self.assertEqual(call.kwargs["headers"], {"x-apptweak-key": "mock"})
                params = parse_qs(urlsplit(call.args[0]).query)
                self.assertEqual(params["country"], ["ca"])
                self.assertEqual(params["device"], [device])
                self.assertEqual(params["apps"], [app_id])
                self.assertEqual(params["metrics"], ["downloads,revenues"])

    def test_invalid_queries_never_spend_credits(self, http):
        for ids, end in [
            ([], END),
            (["123,456"], END),
            (["1", "2", "3", "4", "5", "6"], END),
            (["123"], START + timedelta(days=365)),
        ]:
            with self.assertRaises(ProviderError):
                apptweak.estimates("mock", "ios", "CA", ids, START, end)
        http.assert_not_called()

    def test_reject_out_of_range_points_and_missing_currency(self, http):
        for point in [
            {"date": "2024-03-03", "value": 10, "currency": "USD"},
            {"date": "2024-03-02", "value": 10},
        ]:
            http.return_value = {"result": {"123": {"downloads": [], "revenues": [point]}}}
            with self.assertRaises(ProviderError):
                apptweak.estimates("mock", "ios", "CA", ["123"], START, END)
