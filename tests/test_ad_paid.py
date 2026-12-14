"""Offline contract checks. The fixtures are synthetic and never leave the process."""

import base64
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chartharbor.models import ProviderError
from chartharbor.providers import appmagic_ads, mobileaction_ads

IOS = ("ios", "1234", "CA", "2025-01-01", "2025-01-30")
ANDROID = ("android", "example.game", *IOS[2:])
MAGIC_ROW = {
    "store": 2,
    "storeApplicationId": IOS[1],
    "id": "sample-a",
    "type": ["video", "playable"],
    "isPlayable": True,
    "videoUrl": "https://cdn.example/spot.mp4?signature=temporary",
    "htmlUrl": "https://cdn.example/demo.html?token=temporary",
    "targetUrl": "https://example.test/never-visit",
    "score": 17,
    "active": False,
    "createdDate": "2024-12-30",
    "lastSeenDate": "2025-01-10",
}
ACTION_ROW = {
    "trackId": ANDROID[1],
    "countryCode": ["CA", "GB"],
    "network": [{"title": "Sample Network"}],
    "mediaId": 75,
    "mediaUrl": "https://cdn.example/static.jpg?signature=temporary",
    "tagType": "Image,Interstitial",
    "title": "Example Day",
    "action": "Install",
    "impression": 0.02,
    "firstSeen": 2,
    "firstSeenDate": "2025-01-05T00:00:00.000Z",
    "lastSeenDate": "2025-02-01T00:00:00.000Z",
}


@patch.dict(os.environ, {"APPMAGIC_LOGIN": "fixture", "APPMAGIC_PASSWORD": "sample:only"})
@patch.object(appmagic_ads, "get_json")
class AppMagicAdsTests(unittest.TestCase):
    def test_scoped_basic_auth_and_one_bounded_page(self, request):
        request.return_value = [MAGIC_ROW]
        result = appmagic_ads.collect(*IOS, limit=1)
        request.assert_called_once()
        url = request.call_args.args[0]
        headers = request.call_args.kwargs["headers"]
        self.assertNotIn("fixture", url)
        self.assertNotIn("sample", url)
        self.assertEqual(headers["Authorization"].split()[0], "Basic")
        self.assertEqual(base64.b64decode(headers["Authorization"][6:]), b"fixture:sample:only")
        self.assertEqual(
            parse_qs(urlsplit(url).query),
            {
                "country": ["CA"],
                "appIds": [IOS[1]],
                "platform": ["ios"],
                "dateFrom": [IOS[3]],
                "dateTo": [IOS[4]],
                "loadLastSeen": ["true"],
                "sort": ["createdDate"],
                "aggregation": ["day"],
                "count": ["1"],
                "offset": ["0"],
            },
        )
        self.assertTrue(result.has_more)
        (ad,) = result.ads
        self.assertEqual(ad.listings, (IOS[:2],))
        self.assertEqual((ad.first_seen, ad.last_seen), ("2024-12-30", "2025-01-10"))
        self.assertEqual((ad.status, ad.score, ad.impressions), ("inactive", 17, None))
        self.assertEqual([a.kind for a in ad.assets], ["video", "playable"])
        self.assertNotIn("temporary", repr(result))
        self.assertNotIn("https:", repr(result))

    def test_android_unknown_last_seen_and_unsigned_empty_html(self, request):
        request.return_value = [
            MAGIC_ROW
            | {
                "store": 1,
                "storeApplicationId": ANDROID[1],
                "lastSeenDate": None,
                "htmlUrl": "",
                "score": 0,
            }
        ]
        result = appmagic_ads.collect(*ANDROID)
        self.assertFalse(result.has_more)
        self.assertIsNone(result.ads[0].last_seen)
        self.assertEqual(result.ads[0].score, 0)
        self.assertEqual(len(result.ads[0].assets), 1)

    def test_no_retry_or_partial_results(self, request):
        for change in (
            {"store": 1},
            {"storeApplicationId": "4567"},
            {"score": True},
            {"score": -1},
            {"id": "https://example.test/private"},
            {"type": ["token=temporary"]},
            {"lastSeenDate": "yesterday"},
        ):
            request.return_value = [MAGIC_ROW, MAGIC_ROW | change]
            with self.subTest(change=change), self.assertRaises(ProviderError):
                appmagic_ads.collect(*IOS)
        request.reset_mock()
        request.side_effect = ProviderError("Provider returned HTTP 429")
        with self.assertRaises(ProviderError):
            appmagic_ads.collect(*IOS)
        request.assert_called_once()


@patch.dict(os.environ, {"MOBILEACTION_TOKEN": "fixture+only&"})
@patch.object(mobileaction_ads, "get_json")
class MobileActionAdsTests(unittest.TestCase):
    def test_filters_native_id_dates_and_fractional_metric(self, request):
        request.return_value = {"data": [ACTION_ROW], "total": 13, "totalPages": 13}
        result = mobileaction_ads.collect(*ANDROID, limit=1)
        request.assert_called_once()
        url = request.call_args.args[0]
        self.assertEqual(
            parse_qs(urlsplit(url).query),
            {
                "countryCode": ["CA"],
                "trackId": [ANDROID[1]],
                "startDate": [IOS[3]],
                "endDate": [IOS[4]],
                "page": ["1"],
                "size": ["1"],
                "token": ["fixture+only&"],
            },
        )
        self.assertTrue(result.has_more)
        (ad,) = result.ads
        self.assertEqual(ad.listings, (ANDROID[:2],))
        self.assertEqual((ad.ad_id, ad.cta, ad.network), ("75", "Install", "Sample Network"))
        self.assertEqual((ad.first_seen, ad.last_seen), ("2025-01-05", "2025-02-01"))
        self.assertIsNone(ad.impressions)
        self.assertEqual(ad.assets[0].kind, "image")
        self.assertNotIn("temporary", repr(result))
        self.assertNotIn("fixture", repr(result))

    def test_no_retry_or_token_echo(self, request):
        request.side_effect = ProviderError("https://example.test/?token=fixture+only&")
        with self.assertRaises(ProviderError) as error:
            mobileaction_ads.collect(*IOS)
        request.assert_called_once()
        self.assertNotIn("fixture", str(error.exception))

    def test_empty_truncated_and_invalid_responses(self, request):
        request.return_value = {"data": [], "total": 0}
        result = mobileaction_ads.collect(*ANDROID)
        self.assertFalse(result.ads or result.has_more)
        request.return_value = {"data": [ACTION_ROW, ACTION_ROW | {"mediaId": 76}]}
        result = mobileaction_ads.collect(*ANDROID, limit=1)
        self.assertTrue(result.has_more)
        self.assertEqual(len(result.ads), 1)
        for change in (
            {"trackId": "example.other"},
            {"countryCode": ["GB"]},
            {"mediaId": None},
            {"title": "https://example.test/?token=temporary"},
            {"firstSeenDate": "2025-02-01"},
        ):
            request.return_value = {"data": [ACTION_ROW | change]}
            with self.subTest(change=change), self.assertRaises(ProviderError):
                mobileaction_ads.collect(*ANDROID)


class PaidAdValidationTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_previews_work_without_credentials_and_collection_stops(self):
        for provider in (appmagic_ads, mobileaction_ads):
            with patch.object(provider, "get_json") as request:
                provider.validate(*IOS)
                with self.assertRaises(ProviderError):
                    provider.collect(*IOS)
                request.assert_not_called()

    @patch.dict(
        os.environ, {"APPMAGIC_LOGIN": "a", "APPMAGIC_PASSWORD": "b", "MOBILEACTION_TOKEN": "c"}
    )
    def test_invalid_queries_rejected_before_billing(self):
        for provider, limit, extra in (
            (appmagic_ads, 101, (*IOS[:3], "2014-12-31", IOS[4])),
            (mobileaction_ads, 51, (*IOS[:4], "2025-01-31")),
        ):
            with patch.object(provider, "get_json") as request:
                for args in (
                    extra,
                    ("ipad", *IOS[1:]),
                    ("ios", ANDROID[1], *IOS[2:]),
                    ("android", IOS[1], *IOS[2:]),
                    ("android", "bad..name", *IOS[2:]),
                    (*IOS[:2], "WW", *IOS[3:]),
                    (*IOS[:3], IOS[4], IOS[3]),
                    (*IOS[:3], "today", IOS[4]),
                ):
                    with self.subTest(args=args), self.assertRaises(ProviderError):
                        provider.collect(*args)
                with self.assertRaises(ProviderError):
                    provider.collect(*IOS, limit=limit)
                request.assert_not_called()
