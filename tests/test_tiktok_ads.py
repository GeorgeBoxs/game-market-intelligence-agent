"""Offline contract checks for TikTok Commercial Content API searches."""

import os
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from chartharbor.models import ProviderError
from chartharbor.providers import tiktok_ads

ARGS = ("Frost Puzzle", "DE", "2026-02-01", "2026-02-28")


def _response(rows, more=False):
    return {
        "data": {"ads": rows, "has_more": more, "search_id": "unused-cursor"},
        "error": {"code": "ok"},
    }


class TikTokAdsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TIKTOK_ACCESS_TOKEN": "test-client-token"}))
        clock = self.enterContext(patch.object(tiktok_ads, "datetime"))
        clock.now.return_value = datetime(2026, 3, 1, tzinfo=UTC)
        self.request = self.enterContext(patch.object(tiktok_ads, "get_json"))

    def test_one_post_only_no_cursor_or_media_fetch(self):
        self.request.return_value = _response(
            [
                {
                    "ad": {
                        "id": 101,
                        "first_shown_date": 20260203,
                        "last_shown_date": "20260221",
                        "status": "active",
                        "videos": [
                            {"url": "https://cdn.invalid/v.mp4?signature=first"},
                            {"url": "https://cdn.invalid/v.mp4?signature=second"},
                        ],
                        "image_urls": ["https://cdn.invalid/i.png?token=hidden"],
                        "reach": {"unique_users_seen": "24K"},
                    },
                    "advertiser": {"business_name": "Frost Games"},
                }
            ],
            "true",
        )
        batch = tiktok_ads.collect(*ARGS, limit=3)
        self.request.assert_called_once_with(
            "https://open.tiktokapis.com/v2/research/adlib/ad/query/?fields="
            "ad.id,ad.first_shown_date,ad.last_shown_date,ad.status,ad.videos,"
            "ad.image_urls,ad.reach,advertiser.business_name",
            headers={"Authorization": "Bearer test-client-token"},
            data={
                "filters": {
                    "country_code_list": ["DE"],
                    "ad_published_date_range": {"min": "20260201", "max": "20260228"},
                },
                "search_term": "Frost Puzzle",
                "search_type": "exact_phrase",
                "max_count": 3,
            },
        )
        self.assertTrue(batch.has_more)
        (ad,) = batch.ads
        self.assertEqual((ad.provider, ad.ad_id, ad.advertiser), ("tiktok", "101", "Frost Games"))
        self.assertEqual((ad.first_seen, ad.last_seen), ("2026-02-03", "2026-02-21"))
        self.assertEqual(ad.listings, ())
        self.assertEqual(ad.reach, "24K")
        self.assertIsNone(ad.impressions)
        self.assertEqual([asset.kind for asset in ad.assets], ["video", "image"])
        for private in ("unused-cursor", "test-client-token", "cdn.invalid", "signature", "hidden"):
            self.assertNotIn(private, repr(batch))

    def test_pagination_and_reach_variants(self):
        item = {"ad": {"id": "1", "reach": {"unique_user_seen": "0-1K"}}}
        self.request.return_value = _response([item], "false")
        batch = tiktok_ads.collect(*ARGS)
        self.assertFalse(batch.has_more)
        self.assertEqual(batch.ads[0].reach, "0-1K")
        self.assertEqual(self.request.call_args.kwargs["data"]["max_count"], 10)
        self.request.return_value = _response([item, {"ad": {"id": 2}}])
        trimmed = tiktok_ads.collect(*ARGS, limit=1)
        self.assertTrue(trimmed.has_more)
        self.assertEqual(len(trimmed.ads), 1)
        self.request.return_value = _response([])
        self.assertFalse(tiktok_ads.collect(*ARGS).ads)

    def test_request_validation_and_missing_token_never_send(self):
        for token in ("", "bad\nheader"):
            with patch.dict(os.environ, {"TIKTOK_ACCESS_TOKEN": token}):
                tiktok_ads.validate(*ARGS)
                with self.assertRaises(ProviderError):
                    tiktok_ads.collect(*ARGS)
        for index, value in [
            (0, " "),
            (0, "a" * 51),
            (0, "https://example.invalid"),
            (1, "US"),
            (2, "2025-02-28"),
            (2, "20260202"),
            (3, "2026-01-30"),
            (3, "2026-03-02"),
        ]:
            args = list(ARGS)
            args[index] = value
            with self.subTest(value=value), self.assertRaises(ProviderError):
                tiktok_ads.collect(*args)
        for limit in (0, 11, True):
            with self.subTest(limit=limit), self.assertRaises(ProviderError):
                tiktok_ads.collect(*ARGS, limit=limit)
        self.request.assert_not_called()

    def test_malformed_responses_and_errors_do_not_leak(self):
        for response in [
            {"error": {"code": "denied", "message": "test-client-token"}},
            _response([{"ad": {"id": "test-client-token"}}]),
            _response([{"ad": {"id": 8, "status": "Bearer test-client-token"}}]),
            _response([{"ad": {"id": 6, "first_shown_date": "20260230"}}]),
            _response([{"ad": {"id": 3}}] * 2),
            _response([], "bad"),
            _response(None),
            {},
        ]:
            self.request.return_value = response
            with self.assertRaises(ProviderError) as error:
                tiktok_ads.collect(*ARGS)
            self.assertNotIn("test-client-token", str(error.exception))
