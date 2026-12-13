"""Network-free examples with fictional games and small chart depths."""

import gzip
import json
import unittest
from datetime import date
from unittest.mock import call, patch

from chartharbor.models import Entry, ProviderError, Snapshot
from chartharbor.providers import apple, pastcharts

APPLE_URL = "https://itunes.apple.com/ca/rss/topfreeapplications/limit=100/genre=7017/json"


def feed(url=APPLE_URL, timestamp="2024-06-30T22:30:00-07:00"):
    entries = [
        {
            "id": {"attributes": {"im:id": str(number)}},
            "im:name": {"label": f"Parcel {number}"},
            "im:artist": {"label": "Parcel Studio"},
        }
        for number in (23, 18)
    ]
    return json.dumps(
        {"feed": {"id": {"label": url}, "updated": {"label": timestamp}, "entry": entries}}
    ).encode()


def archive(*rows: str) -> bytes:
    header = "date,chart,category,rank,app_id,name,developer"
    return gzip.compress("\n".join((header, *rows)).encode("utf-8-sig"))


class AppleTests(unittest.TestCase):
    def test_published_date_in_utc_and_trimming(self):
        with patch.object(apple, "get_bytes", return_value=feed()) as download:
            result = apple.fetch("CA", "strategy", 1)
        download.assert_called_once_with(APPLE_URL)
        expected = Snapshot(
            "apple",
            "ios",
            "CA",
            "strategy",
            date(2024, 7, 1),
            1,
            (Entry("23", "Parcel 23", "Parcel Studio", 1),),
        )
        self.assertEqual(result, expected)

    def test_rejects_unexpected_or_incomplete_feed(self):
        for payload, depth in (
            (b"unavailable", 1),
            (feed(timestamp="2024-01-01"), 1),
            (feed(url=APPLE_URL.replace("/ca/", "/fr/")), 1),
            (feed(), 3),
        ):
            with self.subTest(payload=payload, depth=depth):
                with patch.object(apple, "get_bytes", return_value=payload):
                    with self.assertRaises(ProviderError):
                        apple.fetch("CA", "strategy", depth)

    def test_invalid_queries_fail_locally(self):
        with patch.object(apple, "get_bytes") as download:
            for args in (("XX/", "games", 1), ("CA", "unknown", 1), ("CA", "games", 101)):
                with self.assertRaises(ProviderError):
                    apple.fetch(*args)
            download.assert_not_called()


class PastChartsTests(unittest.TestCase):
    def test_year_boundary_filtering_sorting_and_missing_days(self):
        december = archive(
            "2023-12-30,free,Games,1,io.test.sun,Sun,Parcel",
            "2023-12-31,free,Games,2,io.test.moon,Moon,Parcel",
            "2023-12-31,paid,Games,1,io.test.dark,Dark,Parcel",
            '2023-12-31,free,Games,1,io.test.sun,Sun,"Parcel, Inc."',
            "2023-12-31,free,Games,3,io.test.mars,Mars,Parcel",
        )
        january = archive(
            "2024-01-01,free,Education,1,io.test.word,Word,Parcel",
            "2024-01-02,free,Games,1,io.test.mars,Mars,Parcel",
            "2024-01-02,free,Games,2,io.test.sun,Sun,Parcel",
            "2024-01-03,free,Games,1,io.test.moon,Moon,Parcel",
        )
        start, end = date(2023, 12, 31), date(2024, 1, 2)
        with patch.object(pastcharts, "get_bytes", side_effect=[december, january]) as download:
            result = pastcharts.fetch("android", "CA", start, end, 2)
        base = "https://pastcharts.com/data/charts/google-play/ca/"
        self.assertEqual(
            download.call_args_list, [call(base + "2023-12.csv.gz"), call(base + "2024-01.csv.gz")]
        )
        self.assertEqual([item.day for item in result], [start, end])
        self.assertEqual(
            result[0].entries,
            (
                Entry("io.test.sun", "Sun", "Parcel, Inc.", 1),
                Entry("io.test.moon", "Moon", "Parcel", 2),
            ),
        )
        self.assertEqual(result[1].entries[0].app_id, "io.test.mars")

    def test_no_matching_days_returns_no_snapshots(self):
        day = date(2024, 6, 8)
        with patch.object(pastcharts, "get_bytes", return_value=archive()) as download:
            self.assertEqual(pastcharts.fetch("ios", "CA", day, day, 2), [])
        download.assert_called_once_with(
            "https://pastcharts.com/data/charts/app-store/ca/2024-06.csv.gz"
        )

    def test_bad_ranges_do_not_make_network_calls(self):
        start, end = date(2024, 6, 8), date(2024, 6, 9)
        with patch.object(pastcharts, "get_bytes") as download:
            for args in ((end, start, 1), (start, end, 0), (start, end, 101)):
                with self.assertRaises(ProviderError):
                    pastcharts.fetch("ios", "CA", *args)
            download.assert_not_called()

    def test_malformed_archive_or_wrong_month(self):
        day = date(2024, 6, 8)
        for payload in (
            b"not compressed",
            gzip.compress(b"unexpected,columns"),
            archive("2024-05-08,free,Games,1,31,Sun,Parcel"),
            archive("2024-06-08,free,Games,one,31,Sun,Parcel"),
            archive("2024-06-08,free,Games,1,31,Sun,Parcel")[:-5],
        ):
            with self.subTest(payload=payload):
                with patch.object(pastcharts, "get_bytes", return_value=payload):
                    with self.assertRaises(ProviderError):
                        pastcharts.fetch("ios", "CA", day, day, 1)

    def test_expanded_size_limit(self):
        day = date(2024, 6, 8)
        with patch.object(pastcharts, "MAX_ARCHIVE_BYTES", 8):
            with patch.object(pastcharts, "get_bytes", return_value=archive()):
                with self.assertRaises(ProviderError):
                    pastcharts.fetch("ios", "CA", day, day, 1)
