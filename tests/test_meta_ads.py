"""Offline tests for the authorization and metric boundaries of Meta Ad Library."""

import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chartharbor.models import ProviderError
from chartharbor.providers import meta_ads

TOKEN = "temporary-test-value"
ARGS = ("Paper & Peak", "DE", "2026-03-01", "2026-03-25")
ROW = {
    "id": "123",
    "page_name": "Paper Studio",
    "ad_creative_link_titles": ["Fly to the summit"],
    "publisher_platforms": ["facebook", "instagram"],
    "ad_delivery_start_time": "2026-02-01T10:00:00+0000",
    "ad_delivery_stop_time": "2026-03-01",
    "eu_total_reach": 0,
    "ad_snapshot_url": f"https://example.org/ad?access_token={TOKEN}",
}


@patch.dict(os.environ, {"META_ACCESS_TOKEN": TOKEN})
@patch.object(meta_ads, "get_json")
class MetaAdsTests(unittest.TestCase):
    def test_single_request_keeps_token_out_of_url_and_result(self, get):
        get.return_value = {"data": [ROW], "paging": {"next": ROW["ad_snapshot_url"]}}
        batch = meta_ads.collect(*ARGS)
        get.assert_called_once()
        url = get.call_args.args[0]
        self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": f"Bearer {TOKEN}"})
        self.assertTrue(url.startswith("https://graph.facebook.com/v27.0/ads_archive?"))
        self.assertNotIn(TOKEN, url)
        self.assertNotIn(TOKEN, repr(batch))
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params["ad_type"], ["ALL"])
        self.assertEqual(params["ad_active_status"], ["ALL"])
        self.assertEqual(params["ad_reached_countries"], ['["DE"]'])
        self.assertEqual(params["ad_delivery_date_min"], [ARGS[2]])
        self.assertEqual(params["ad_delivery_date_max"], [ARGS[3]])
        self.assertEqual(params["search_terms"], [ARGS[0]])
        self.assertNotIn("ad_snapshot_url", params["fields"][0])
        self.assertTrue(batch.has_more)
        ad = batch.ads[0]
        self.assertEqual(ad.network, "facebook, instagram")
        self.assertEqual(ad.title, "Fly to the summit")
        self.assertEqual(ad.reach, "EU estimate 0")
        self.assertIsNone(ad.impressions)
        self.assertEqual(ad.listings, ())
        self.assertEqual(ad.assets, ())
        self.assertEqual(ad.start_date, "2026-02-01")
        self.assertEqual(ad.end_date, "2026-03-01")
        self.assertIsNone(ad.first_seen)

    def test_limit_redacts_link_text_and_accepts_unknown_reach(self, get):
        row = dict(
            ROW,
            ad_creative_link_titles=[TOKEN, ROW["ad_snapshot_url"]],
            ad_creative_bodies=["Summit"],
            eu_total_reach=None,
        )
        get.return_value = {"data": [row, dict(ROW, id="321")]}
        batch = meta_ads.collect(*ARGS, limit=1)
        self.assertTrue(batch.has_more)
        self.assertEqual(len(batch.ads), 1)
        self.assertEqual(batch.ads[0].title, "Summit")
        self.assertIsNone(batch.ads[0].reach)
        self.assertNotIn(TOKEN, repr(batch))
        get.return_value = {"data": []}
        self.assertEqual(meta_ads.collect(*ARGS).ads, ())

    def test_validation_without_credentials_or_network(self, get):
        del os.environ["META_ACCESS_TOKEN"]
        meta_ads.validate(*ARGS)
        with self.assertRaises(ProviderError):
            meta_ads.collect(*ARGS)
        for args in (
            (" ", *ARGS[1:]),
            ("x" * 101, *ARGS[1:]),
            ("Title", "US", *ARGS[2:]),
            (*ARGS[:2], "20260301", ARGS[3]),
            (*ARGS[:2], ARGS[3], ARGS[2]),
        ):
            with self.assertRaises(ProviderError):
                meta_ads.validate(*args)
        for limit in (0, 101):
            with self.assertRaises(ProviderError):
                meta_ads.validate(*ARGS, limit=limit)
        get.assert_not_called()

    def test_bad_payloads_do_not_leak_details(self, get):
        for page in (
            {"error": {"message": TOKEN}, "data": []},
            {"data": [dict(ROW, id=TOKEN)]},
            {"data": [dict(ROW, page_name=TOKEN)]},
            {"data": [dict(ROW, eu_total_reach=-1)]},
            {"data": [ROW, ROW]},
        ):
            get.return_value = page
            with self.assertRaises(ProviderError) as caught:
                meta_ads.collect(*ARGS)
            self.assertNotIn(TOKEN, str(caught.exception))
