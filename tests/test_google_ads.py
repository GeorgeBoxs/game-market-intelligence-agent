"""Synthetic, local Google creative_stats files only."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chartharbor.models import ProviderError
from chartharbor.providers import google_ads

REGION = {
    "region_code": "DE",
    "first_shown": "2025-01-03",
    "last_shown": "2025-02-01",
    "times_shown_lower_bound": "1000",
    "times_shown_upper_bound": 2000,
}
ROW = {
    "advertiser_id": "AR1234",
    "creative_id": "CR1",
    "advertiser_location": "FR",
    "advertiser_disclosed_name": "Example Studio",
    "ad_format_type": "VIDEO",
    "creative_page_url": "https://example.test/never-fetch",
    "region_stats": [
        REGION | {"region_code": "EEA", "first_shown": "2024-01-01"},
        REGION,
    ],
}


def _line(row: dict) -> bytes:
    return (json.dumps(row) + "\n").encode()


class GoogleAdsTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = root / "sample.jsonl"

    def test_only_exact_advertiser_and_region_without_links_or_app_guesses(self):
        self.file.write_bytes(_line(ROW | {"advertiser_id": "AR12345"}) + _line(ROW) * 2)
        batch = google_ads.read(self.file, "AR1234", "DE", limit=1)
        self.assertFalse(batch.has_more)
        (ad,) = batch.ads
        self.assertEqual((ad.provider, ad.country, ad.ad_id), ("google", "DE", "CR1"))
        self.assertEqual((ad.advertiser, ad.format), ("Example Studio", "VIDEO"))
        self.assertEqual((ad.first_seen, ad.last_seen), ("2025-01-03", "2025-02-01"))
        self.assertEqual((ad.impressions_low, ad.impressions_high), (1000, 2000))
        self.assertIsNone(ad.impressions)
        self.assertIsNone(ad.reach)
        self.assertEqual(ad.listings, ())
        self.assertNotIn("never-fetch", repr(ad))
        self.assertFalse(google_ads.read(self.file, "AR1234", "FR").ads)

    def test_gzip_keeps_nulls_and_stops_after_next_match(self):
        region = REGION | {"times_shown_lower_bound": None, "times_shown_upper_bound": None}
        row = ROW | {"region_stats": [region]}
        path = self.file.with_suffix(".jsonl.gz")
        path.write_bytes(gzip.compress(_line(row) + _line(ROW | {"creative_id": "CR2"}) + b"bad"))
        batch = google_ads.read(path, "AR1234", "DE", limit=1)
        self.assertTrue(batch.has_more)
        (ad,) = batch.ads
        self.assertIsNone(ad.impressions_low)
        self.assertIsNone(ad.impressions_high)

    def test_bounded_scan_reports_partial_even_when_no_rows_match(self):
        self.file.write_bytes(_line(ROW) * 2)
        with patch.object(google_ads, "MAX_SCAN_BYTES", len(_line(ROW))):
            batch = google_ads.read(self.file, "AR999", "DE")
            self.assertTrue(batch.has_more)
            self.assertEqual(batch.ads, ())
        with patch.object(google_ads, "MAX_LINE_BYTES", 10), self.assertRaises(ProviderError):
            google_ads.read(self.file, "AR1234", "DE")

    def test_rejects_bad_scope_aggregate_and_removed_or_invalid_rows(self):
        self.file.write_bytes(_line(ROW))
        for advertiser, country, limit in (
            ("AR1234", "EEA", 10),
            ("Example Studio", "DE", 10),
            ("AR1234", "DE", 101),
        ):
            with self.assertRaises(ProviderError):
                google_ads.read(self.file, advertiser, country, limit=limit)
        for row in (
            {"creative_page_url": "https://example.test/removed"},
            ROW | {"advertiser_disclosed_name": "https://example.test/private"},
            ROW | {"region_stats": [REGION, REGION]},
            ROW | {"region_stats": [REGION | {"times_shown_lower_bound": True}]},
            ROW | {"region_stats": [REGION | {"times_shown_lower_bound": 5000}]},
            ROW | {"region_stats": [REGION | {"first_shown": "2030-01-01"}]},
        ):
            self.file.write_bytes(_line(row))
            with self.subTest(row=row), self.assertRaises(ProviderError) as error:
                google_ads.read(self.file, "AR1234", "DE")
            self.assertNotIn("example.test", str(error.exception))
            self.assertNotIn(str(self.file), str(error.exception))

    def test_rejects_bad_gzip_without_path(self):
        path = self.file.with_suffix(".gz")
        path.write_bytes(b"not compressed")
        with self.assertRaises(ProviderError) as error:
            google_ads.read(path, "AR1234", "DE")
        self.assertNotIn(str(path), str(error.exception))
