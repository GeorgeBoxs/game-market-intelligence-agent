"""Offline system checks for the storage, CLI, privacy and spending boundaries."""

import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from chartharbor import analysis, cli, db, demo, http, pipeline
from chartharbor.models import Entry, Metric, ProviderError, Snapshot

DAY = date(2026, 3, 10)
BASE = Snapshot(
    "sample",
    "ios",
    "GB",
    "strategy",
    DAY,
    2,
    (
        Entry("1", "Game A", "Studio A", 1),
        Entry("2", "Game B", "Studio B", 2),
    ),
)
METRIC = Metric("sample", "ios", "1", "GLOBAL", DAY, DAY, "downloads", 100, "count")


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "workspace" / "market.sqlite3"
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)

    def test_exact_week_and_entry(self):
        previous = replace(
            BASE,
            day=DAY - timedelta(days=7),
            entries=(
                Entry("3", "Game C", "Studio C", 1),
                replace(BASE.entries[0], rank=2),
            ),
        )
        db.save_charts(self.conn, [BASE, previous])
        data = analysis.latest(self.conn)[0]
        self.assertTrue(data["comparable"])
        self.assertEqual(data["entries"][0]["gain"], 1)
        self.assertEqual(data["entries"][1]["status"], "entered")
        self.assertIsNone(data["entries"][1]["gain"])
        self.assertEqual(len(analysis.brief(self.conn)), 1)

    def test_never_mix_days_markets_or_sources(self):
        previous = replace(BASE, day=DAY - timedelta(days=7))
        db.save_charts(
            self.conn,
            [
                BASE,
                replace(previous, country="IE"),
                replace(previous, provider="other"),
                replace(previous, day=previous.day - timedelta(days=1)),
                replace(previous, depth=1, entries=previous.entries[:1]),
            ],
        )
        self.assertFalse(any(c["comparable"] for c in analysis.latest(self.conn)))
        self.assertEqual(analysis.brief(self.conn), [])

    def test_failed_batch_preserves_old_snapshot(self):
        db.save_charts(self.conn, [BASE])
        bad = replace(BASE, entries=(BASE.entries[0], replace(BASE.entries[0], rank=2)))
        changed = replace(BASE, entries=(replace(BASE.entries[0], name="New"), BASE.entries[1]))
        with self.assertRaises(ValueError):
            db.save_charts(self.conn, [changed, bad])
        self.assertEqual(analysis.latest(self.conn)[0]["entries"][0]["name"], "Game A")
        with self.assertRaises(ValueError):
            db.save_charts(self.conn, [replace(BASE, entries=BASE.entries[:1])])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0], 2)

    def test_repeat_runs_and_enrichment_keep_provenance(self):
        for _ in range(2):
            db.save_charts(self.conn, [BASE])
            db.save_metrics(
                self.conn,
                [METRIC, replace(METRIC, provider="other"), replace(METRIC, country="GB")],
            )
        db.save_metrics(self.conn, [replace(METRIC, value=555)])
        result = analysis.profile(self.conn, "ios", "1")
        self.assertEqual(len(result["ranks"]), 1)
        self.assertEqual(sorted(m["value"] for m in result["estimates"]), [100, 100, 555])
        with self.assertRaises(ValueError):
            analysis.profile(self.conn, "android", "1")
        with self.assertRaises(ValueError):
            db.save_metrics(self.conn, [replace(METRIC, value=float("nan"))])
        with self.assertRaises(ValueError):
            db.save_metrics(self.conn, [replace(METRIC, end=DAY - timedelta(days=1))])

    def test_schema_indexes_foreign_keys_and_rollback(self):
        demo.seed(self.conn)
        self.assertEqual(self.conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        for table in ("positions", "estimates"):
            plan = self.conn.execute(
                f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE listing_id=?", (1,)
            ).fetchone()
            self.assertIn("INDEX", plan[3])
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("DELETE FROM listings")
        self.conn.rollback()
        for name in reversed(db.SCHEMA):
            self.conn.executescript((db.MIGRATIONS / f"{name}.down.sql").read_text())
        self.assertEqual(self.conn.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertEqual(
            self.conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[
                0
            ],
            0,
        )
        self.conn.close()
        reopened = db.connect(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.execute("PRAGMA user_version").fetchone()[0], len(db.SCHEMA))

    def test_shortlist_needs_complete_daily_coverage_across_markets(self):
        demo.seed(self.conn)
        day = date(2026, 3, 8)
        result = analysis.shortlist(self.conn, day)
        self.assertEqual([x["app_id"] for x in result], ["demo.6"])
        self.assertEqual(len(result[0]["markets"]), 2)
        self.conn.execute("DELETE FROM snapshots WHERE country='CA' AND day='2026-03-05'")
        self.assertEqual(analysis.shortlist(self.conn, day), [])
        self.assertEqual(len(analysis.shortlist(self.conn, day, markets=1)), 1)


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        env = patch.dict(os.environ, {"CHARTHARBOR_HOME": temp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def call(self, cmd, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            actual = cli.main(cmd.split())
        self.assertEqual(actual, code, out.getvalue())
        return out.getvalue()

    def test_providers_never_print_credentials(self):
        os.environ["APPMAGIC_PASSWORD"] = "mock-sensitive-value"
        self.assertNotIn("mock-sensitive-value", self.call("providers"))

    @patch.object(http, "build_opener")
    def test_preview_does_not_read_keys_write_db_or_call_network(self, network):
        for name, cfg in pipeline.SOURCES.items():
            if not cfg.credentials:
                continue
            if cfg.estimates:
                ids = "567=123" if name == "appfigures" else "123"
                country = "" if name in {"appbrain", "appstorespy"} else "--country CA"
                self.assertIn(
                    "Preview only", self.call(f"enrich {name} {ids} --store ios {country}")
                )
            if cfg.charts:
                self.assertIn(
                    "Preview only", self.call(f"collect {name} --store android --country CA")
                )
        network.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])

    @patch.object(http, "build_opener")
    def test_no_accidental_fallback_or_metered_call(self, network):
        self.call("enrich appbrain 123 --store ios --execute", 1)
        self.call("collect apple --store android --country CA", 1)
        self.call("collect pastcharts --store ios --country GB --category strategy", 1)
        self.call("--demo collect apple --store ios --country CA", 1)
        network.assert_not_called()

    @patch.object(pipeline.brain, "lookup", return_value=([METRIC], []))
    def test_explicit_enrichment(self, collect):
        os.environ["APPBRAIN_KEY"] = "test-key"
        self.call("enrich appbrain 1 --store ios --execute")
        collect.assert_called_once_with("test-key", "ios", ["1"])
        self.assertIn("downloads", self.call("profile ios 1"))

    @patch.object(http, "build_opener")
    def test_offline_demo_has_its_own_workspace(self, network):
        self.call("demo")
        self.assertTrue((self.folder / "demo" / "report.html").is_file())
        self.assertFalse((self.folder / "live").exists())
        self.assertIn("Polar Parcels", self.call("--demo brief"))
        self.assertEqual(self.call("charts").strip(), "[]")
        network.assert_not_called()

    @patch.object(pipeline, "collect")
    def test_scout_isolates_failed_sources(self, fetch):
        fetch.side_effect = [ProviderError("unavailable"), [BASE], [], []]
        self.call("scout --country GB --depth 2", 1)
        self.assertIn("strategy", self.call("charts"))
        self.assertTrue((self.folder / "live" / "report.html").is_file())
        self.assertEqual({c.args[0] for c in fetch.call_args_list}, {"apple", "pastcharts"})

    @patch.object(http, "build_opener")
    def test_transport_redacts_urls_and_rejects_plain_http(self, build):
        url = "https://example.invalid/?access=mock-sensitive-value"
        build.return_value.open.side_effect = HTTPError(url, 403, "bad key", {}, None)
        with self.assertRaises(ProviderError) as err:
            http.get_json(url)
        self.assertNotIn("mock-sensitive-value", str(err.exception))
        with self.assertRaises(ProviderError):
            http.get_json("http://example.invalid")
