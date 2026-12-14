"""Contract tests for the two keyless advertising libraries. All responses are synthetic."""

import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chartharbor.models import ProviderError
from chartharbor.providers import apple_ads, snap_ads


def setUpModule():
    wait = patch("chartharbor.http.time.sleep")
    wait.start()
    unittest.addModuleCleanup(wait.stop)


def apple_page(*rows, offset=0, total=None):
    return {
        "data": list(rows),
        "pagination": {
            "startIndex": offset,
            "totalResults": len(rows) if total is None else total,
        },
    }


def snap_page(*rows, link=None):
    return {
        "request_status": "SUCCESS",
        "paging": {"next_link": link} if link else {},
        "ad_previews": [{"sub_request_status": "SUCCESS", "ad_preview": row} for row in rows],
    }


APPLE = {
    "appId": 123,
    "appName": "Paper Peak",
    "countryOrRegion": "DE",
    "developerName": "Paper Studio",
    "placement": "APPSTORE_SEARCH_RESULTS",
    "format": "Icon + Asset Ad",
    "adId": "test1",
    "firstImpressionDate": "2025-01-30 00:00:00.0",
    "lastImpressionDate": "2026-03-01 00:00:00.0",
    "adBanner": {"iconPictureUrl": "https://cdn.example/icon.jpg?token=hidden"},
    "adAssets": [
        {"pictureUrl": "https://cdn.example/poster.jpg?sig=hidden"},
        {"pictureUrl": "https://cdn.example/poster.jpg?sig=other"},
        {"videoUrl": "https://cdn.example/preview.mp4"},
    ],
}
SNAP = {
    "id": "test1",
    "paying_advertiser_name": "Paper Studio",
    "creative_type": "APP_INSTALL",
    "headline": "Race to the peak!",
    "call_to_action": "INSTALL_NOW",
    "start_date": "2026-03-01T12:00:00.000Z",
    "impressions_total": 999,
    "impressions_map": {"de": 0, "el": 8},
}
CLIP = {
    "top_snap_media_type": "VIDEO",
    "top_snap_media_download_link": "https://cdn.example/video?token=hidden",
    "app_install_preview": {
        "ios_app_id": "123",
        "android_app_url": "org.example.peak",
        "playable_media_properties": {
            "playable_media_download_link": "https://cdn.example/play?signature=hidden"
        },
    },
}


@patch.object(apple_ads, "get_json")
class AppleAdsTests(unittest.TestCase):
    def test_selected_scope_pagination_and_asset_hints(self, get):
        get.side_effect = [
            apple_page(APPLE, total=2),
            apple_page(dict(APPLE, adId="test2"), offset=1, total=2),
        ]
        result = apple_ads.collect("123", "DE")
        self.assertFalse(result.has_more)
        self.assertEqual(len(result.ads), 2)
        ad = result.ads[0]
        ad.validate("apple", "DE")
        self.assertEqual(ad.listings, (("ios", "123"),))
        self.assertEqual((ad.first_seen, ad.last_seen), ("2025-01-30", "2026-03-01"))
        self.assertEqual([a.kind for a in ad.assets], ["icon", "image", "video"])
        self.assertNotIn("cdn.example", repr(result))
        self.assertNotIn("hidden", repr(result))
        params = parse_qs(urlsplit(get.call_args.args[0]).query)
        self.assertEqual(params["offset"], ["1"])
        self.assertEqual(
            params["ql"], ["type==APP;id==123;countryOrRegion=in=(DE);datePreset==LAST_90_DAYS"]
        )

    def test_limited_and_empty_result(self, get):
        get.return_value = apple_page(APPLE, total=3)
        self.assertTrue(apple_ads.collect("123", "DE", limit=1).has_more)
        get.assert_called_once()
        get.return_value = apple_page()
        self.assertEqual(apple_ads.collect("123", "DE").ads, ())

    def test_wrong_market_or_inconsistent_pagination(self, get):
        for page in (
            apple_page(dict(APPLE, countryOrRegion="IT")),
            apple_page(dict(APPLE, appId=456)),
            apple_page(APPLE, APPLE),
            apple_page(total=1),
            {"error": "hidden"},
        ):
            get.return_value = page
            with self.assertRaises(ProviderError) as caught:
                apple_ads.collect("123", "DE")
            self.assertNotIn("hidden", str(caught.exception))

    def test_bad_arguments(self, get):
        for app_id, country, limit in [("1;t", "DE", 3), ("1", "US", 10), ("1", "DE", 101)]:
            with self.assertRaises(ProviderError):
                apple_ads.collect(app_id, country, limit=limit)
        get.assert_not_called()


@patch.object(snap_ads, "get_json")
class SnapAdsTests(unittest.TestCase):
    def test_composite_and_country_only_counts(self, get):
        story = dict(SNAP, ad_type="STORY", composite_preview={"ad_snaps": [CLIP, CLIP]})
        get.return_value = snap_page(story, dict(SNAP, id="test2", impressions_map={}))
        ad, unknown = snap_ads.collect("Paper", "DE").ads
        ad.validate("snap", "DE")
        self.assertEqual(ad.impressions, 0)
        self.assertIsNone(unknown.impressions)
        self.assertIsNone(ad.first_seen)
        self.assertEqual(ad.start_date, "2026-03-01")
        self.assertEqual(ad.cta, "INSTALL_NOW")
        self.assertEqual(ad.listings, (("ios", "123"), ("android", "org.example.peak")))
        self.assertEqual([a.kind for a in ad.assets], ["video", "playable"])
        self.assertNotIn("cdn.example", repr(ad))
        self.assertNotIn("hidden", repr(ad))
        get.assert_called_once_with(
            snap_ads.ENDPOINT, data={"countries": ["de"], "paying_advertiser_name": "Paper"}
        )

    def test_cursor_lens_play_store_url_and_market_alias(self, get):
        link = snap_ads.ENDPOINT + "?cursor=next%2Fpage"
        install = {"android_app_url": "https://play.google.com/store/apps/details?id=org.demo.peak"}
        lens = dict(CLIP, top_snap_media_type="LENS_PACKAGE", app_install_preview=install)
        get.side_effect = [
            snap_page(SNAP, link=link),
            snap_page(dict(SNAP, id="test2", **lens)),
        ]
        result = snap_ads.collect("Paper", "GR")
        self.assertFalse(result.has_more)
        self.assertEqual(get.call_args.args[0], link)
        self.assertEqual(get.call_args.kwargs["data"]["countries"], ["el"])
        ad = result.ads[1]
        self.assertEqual((ad.country, ad.impressions), ("GR", 8))
        self.assertEqual(ad.listings, (("android", "org.demo.peak"),))
        self.assertEqual([x.kind for x in ad.assets], ["lens"])

    def test_limited_and_empty_result(self, get):
        get.return_value = snap_page(SNAP, dict(SNAP, id="test2"))
        self.assertTrue(snap_ads.collect("Paper", "DE", limit=1).has_more)
        get.assert_called_once()
        get.return_value = snap_page()
        self.assertEqual(snap_ads.collect("Paper", "DE").ads, ())

    def test_skip_tracking_url_headline_and_untrusted_store_link(self, get):
        track = "https://example.org/click?token=hidden"
        ad = dict(SNAP, headline=track, brand_name="Paper")
        ad["app_install_preview"] = {"android_app_url": track}
        get.return_value = snap_page(ad)
        result = snap_ads.collect("Paper", "DE")
        self.assertEqual(result.ads[0].title, "Paper")
        self.assertEqual(result.ads[0].listings, ())
        self.assertNotIn("hidden", repr(result))

    def test_untrusted_or_repeated_pagination_does_not_escape_endpoint(self, get):
        for link in [
            "https://evil.example/ads?cursor=hidden",
            snap_ads.ENDPOINT + "?currency=hidden",
            snap_ads.ENDPOINT + "?cursor=hidden&other=1",
        ]:
            get.reset_mock()
            get.return_value = snap_page(SNAP, link=link)
            with self.assertRaises(ProviderError) as caught:
                snap_ads.collect("Paper", "DE")
            self.assertNotIn("hidden", str(caught.exception))
            get.assert_called_once()
        get.reset_mock()
        get.return_value = snap_page(SNAP, link=snap_ads.ENDPOINT + "?cursor=hidden")
        with self.assertRaises(ProviderError):
            snap_ads.collect("Paper", "DE")
        self.assertEqual(get.call_count, 2)

    def test_bad_arguments_and_errors(self, get):
        for advertiser, country, limit in [(" ", "DE", 3), ("Paper", "US", 3), ("A", "DE", 0)]:
            with self.assertRaises(ProviderError):
                snap_ads.collect(advertiser, country, limit=limit)
        get.assert_not_called()
        get.return_value = dict(snap_page(), request_status="ERROR")
        with self.assertRaises(ProviderError):
            snap_ads.collect("Paper", "DE")
