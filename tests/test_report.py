"""Verify offline rendering, provenance, coverage and HTML boundaries."""

import base64
import re
import unittest
from datetime import date
from hashlib import sha256
from pathlib import Path

from chartharbor import db, demo, report
from chartharbor.models import Entry, Metric, Snapshot


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(Path(":memory:"))
        self.addCleanup(self.conn.close)

    def test_demo_has_isolated_series_and_verifiable_inline_assets(self):
        demo.seed(self.conn)
        document = report.render(self.conn)
        self.assertIn("fictional demo data", document)
        self.assertIn("Named publishers</dt><dd>4", document)
        self.assertIn("Store listings</dt><dd>8", document)
        self.assertIn("8/8 days", document)
        self.assertEqual(document.count('class="panel"'), 2)
        self.assertIn('data-state="up"', document)
        self.assertIn('data-state="new"', document)
        self.assertIn("Android · GB", document)
        self.assertIn("USD", document)
        self.assertIn("default-src 'none'", document)
        self.assertNotIn("https://", document)
        for tag in ("style", "script"):
            (body,) = re.findall(f"<{tag}>(.*?)</{tag}>", document, re.S)
            digest = base64.b64encode(sha256(body.encode()).digest()).decode()
            self.assertIn(f"{tag}-src 'sha256-{digest}'", document)

    def test_untrusted_names_escape_and_missing_baseline_stays_unknown(self):
        name = '</td><script>alert("bad")</script>'
        entry = Entry("123", name, "<img src=x onerror=alert(1)>", 1)
        snapshot = Snapshot("sample", "ios", "AU", "games", date(2024, 5, 6), 1, (entry,))
        db.save_charts(self.conn, [snapshot])
        document = report.render(self.conn)
        self.assertIn("&lt;script&gt;alert(&quot;bad&quot;)&lt;/script&gt;", document)
        self.assertNotIn(name, document)
        self.assertNotIn("<img", document)
        self.assertIn("1/8 days", document)
        self.assertIn("7 missing days", document)
        self.assertIn('data-state="unknown"', document)
        self.assertNotIn('data-state="new"', document)

    def test_no_interpolated_rank_across_missing_day(self):
        points = [(0, 3), (2, 1)]
        svg = report._spark(points, 2, 3)
        self.assertIn("M112.0 4.0", svg)
        self.assertNotIn("L112.0 4.0", svg)

    def test_empty_and_estimates_only_reports(self):
        self.assertIn("No charts saved", report.render(self.conn))
        day = date(2024, 5, 1)
        db.save_metrics(
            self.conn,
            [
                Metric(source, "ios", "123", "AU", day, day, "revenue", amount, "AUD")
                for source, amount in (("primary", 40), ("comparison", 51))
            ],
        )
        document = report.render(self.conn)
        for text in ["primary", "comparison", "40</strong> AUD", "51</strong> AUD", "2024-05-01"]:
            self.assertIn(text, document)
        self.assertNotIn("91</strong> AUD", document)
        with self.assertRaises(ValueError):
            report.render(self.conn, 0)
