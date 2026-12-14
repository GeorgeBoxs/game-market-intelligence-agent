"""Offline integration tests for creative workflows, storage and privacy boundaries."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from chartharbor import ad_cli, ad_db, ad_report, cli, db, demo, http, mcp_server
from chartharbor.creatives import Ad, AdBatch, asset_from_url
from chartharbor.models import ProviderError

AD = Ad(
    "snap",
    "example-1",
    "DE",
    "Example Studio",
    "Sample",
    "Video",
    (("ios", "123"),),
    impressions=17,
)
CLIP = dict(
    sha256="a" * 64,
    width=10,
    height=20,
    duration=1.0,
    frames=[dict(time=0, hash="0" * 16, rgb=[0, 0, 0])],
    cuts=[],
)


class CreativeStorageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "store.sqlite3"
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)

    def save(self, *ads):
        return ad_db.save(self.conn, "snap", "DE", "studio", AdBatch(ads))

    def test_upgrade_round_trip_preserves_market_data_and_checks_indexes(self):
        with self.conn:
            self.conn.execute("INSERT INTO listings(store,app_id) VALUES ('ios','123')")
        for name in reversed(db.SCHEMA[1:]):
            self.conn.executescript((db.MIGRATIONS / f"{name}.down.sql").read_text())
        self.conn.close()
        with closing(db.connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], len(db.SCHEMA))
            ad_db.save(conn, "snap", "DE", "studio", AdBatch((AD,)))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0], 1)
            for table, field in (
                ("ad_listings", "listing_id"),
                ("ad_observations", "creative_id"),
                ("ad_assets", "observation_id"),
                ("creative_clips", "sha256"),
            ):
                plan = conn.execute(
                    f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE {field}=?", (1,)
                )
                self.assertIn("INDEX", plan.fetchone()[3])
            self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            for name in reversed(db.SCHEMA[1:]):
                conn.executescript((db.MIGRATIONS / f"{name}.down.sql").read_text())
            self.assertEqual(conn.execute("SELECT app_id FROM listings").fetchone()[0], "123")

    def test_faulty_migration_rolls_back_ddl_and_version(self):
        self.conn.close()
        folder = self.path.parent
        name = "broken"
        (folder / f"{name}.up.sql").write_text("CREATE TABLE fault (id INTEGER);\nBAD SQL;\n")
        with patch.object(db, "MIGRATIONS", folder), patch.object(db, "SCHEMA", (*db.SCHEMA, name)):
            with self.assertRaises(sqlite3.OperationalError):
                db.connect(self.path)
        with closing(db.connect(self.path)) as conn:
            self.assertFalse(
                conn.execute("SELECT 1 FROM sqlite_master WHERE name='fault'").fetchall()
            )
            conn.execute("PRAGMA user_version=999")
        with self.assertRaises(ValueError):
            db.connect(self.path)

    def test_append_history_and_retain_latest_matching_listing(self):
        self.save(AD)
        self.save(replace(AD, impressions=0))
        self.save(replace(AD, listings=(("android", "sample.game"),), impressions=None))
        self.assertEqual([x["impressions"] for x in ad_db.history(self.conn, 1)], [None, 0, 17])
        self.assertEqual(len(ad_db.library(self.conn)), 1)
        self.assertIsNone(ad_db.library(self.conn)[0]["impressions"])
        self.assertEqual(ad_db.library(self.conn, "ios", "123")[0]["impressions"], 0)
        self.assertFalse(ad_db.library(self.conn, "ios", "123", "GB"))
        self.assertFalse(ad_db.library(self.conn, "ios", "456"))
        with self.assertRaises(ValueError):
            ad_db.library(self.conn, "ios")

    def test_same_id_other_country_or_provider_is_separate(self):
        self.save(AD)
        for provider, country in [("apple", "DE"), ("snap", "FR")]:
            other = replace(AD, provider=provider, country=country)
            ad_db.save(self.conn, provider, country, "new", AdBatch((other,)))
        self.assertEqual(len(ad_db.library(self.conn)), 3)
        self.assertEqual(len(ad_db.library(self.conn, provider="snap")), 2)

    def test_invalid_second_row_or_duplicates_rollback_entire_run(self):
        for change in (
            {"country": "GB"},
            {"score": float("inf")},
            {"impressions": -1},
            {"impressions_low": 700, "impressions_high": 15},
            {"first_seen": "oops"},
            {"listings": (("ios", "app"),)},
            {"title": "https://example.test/a?token=hidden"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(AD, replace(AD, ad_id="other", **change))
        with self.assertRaises(ValueError):
            self.save(AD, AD)
        self.assertEqual(ad_db.runs(self.conn), [])
        self.assertEqual(ad_db.library(self.conn), [])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM listings").fetchone()[0], 0)

    def test_asset_path_hints_untrusted_content_and_private_review(self):
        asset = asset_from_url("video", "https://cdn.example/a?token=private")
        self.assertEqual(asset, asset_from_url("video", "https://cdn.example/a?token=new"))
        self.assertIsNone(asset_from_url("video", "file:///tmp/sample"))
        self.save(replace(AD, title="<script>untrusted()</script>", assets=(asset, asset)))
        ad_db.review(self.conn, 1, "At zero", "Choose left", "Check timing")
        ad_db.review(self.conn, 1, "<b>test</b>", "Choose right", "Private prompt")
        self.assertFalse(ad_db.save_clip(self.conn, CLIP, 1)["known"])
        self.assertTrue(ad_db.save_clip(self.conn, CLIP, 1)["known"])
        top = ad_db.save_clip(self.conn, dict(CLIP, sha256="b" * 64))["closest"]
        self.assertEqual(top[0]["similarity"], 1.0)
        self.assertEqual(ad_db.library(self.conn)[0]["clips"], ["a" * 64])
        self.assertNotIn("token=private", "".join(self.conn.iterdump()))
        page = ad_report.render(self.conn)
        self.assertIn("Content-Security-Policy", page)
        self.assertIn("&lt;script&gt;untrusted()", page)
        self.assertIn("&lt;b&gt;test", page)
        self.assertNotIn("<script>untrusted()", page)
        self.assertNotIn("cdn.example", page)
        public = mcp_server._read(self.path, mcp_server._ads)["data"][0]
        self.assertEqual(public["ref"], 1)
        self.assertFalse(set(public) & {"hook", "mechanic", "hypothesis", "scope", "clips"})
        with self.assertRaises(ValueError):
            ad_db.review(self.conn, 999, "a", "b", "c")

    def test_demo_is_idempotent(self):
        demo.seed(self.conn)
        demo.seed(self.conn)
        self.assertEqual(len(ad_db.runs(self.conn)), 1)
        ads = ad_db.library(self.conn, "android", "demo.6", "CA")
        self.assertEqual(len(ads), 2)
        self.assertEqual(ads[0]["listings"][0]["chart_name"], "Polar Parcels")


class CreativeCommandTests(unittest.TestCase):
    @patch.object(http.time, "sleep")
    def test_keyless_pagination_pacing_and_bounded_retry(self, pause):
        with patch.object(http, "get_json", side_effect=[http.RateLimited(), {"ok": 1}]) as fetch:
            self.assertEqual(http.public_page(fetch, "public", followup=True), {"ok": 1})
            self.assertEqual([x.args[0] for x in pause.call_args_list], [2, 5])
            self.assertEqual(fetch.call_count, 2)
        for wait, calls in (("60", 1), ("tomorrow", 1), ("4", 2)):
            with patch.object(http, "get_json", side_effect=http.RateLimited(wait)) as fetch:
                with self.assertRaises(http.RateLimited):
                    http.public_page(fetch, "public", followup=False)
                self.assertEqual(fetch.call_count, calls)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        env = patch.dict(os.environ, {"CHARTHARBOR_HOME": folder.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def call(self, args, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            actual = cli.main(args.split())
        self.assertEqual(actual, code, out.getvalue())
        return out.getvalue()

    @patch.object(http, "build_opener")
    def test_all_credentialed_sources_require_explicit_execution(self, opener):
        day = (datetime.now(UTC).date() - timedelta(days=2)).isoformat()
        for name, cfg in ad_cli.SOURCES.items():
            if not cfg.credentials:
                continue
            lookup = "--keyword test" if cfg.lookup == "keyword" else "--store ios --app-id 123"
            args = f"ads collect {name} {lookup} --country DE --start {day} --end {day}"
            with (
                self.subTest(name=name),
                patch.object(cfg.adapter, "collect", return_value=AdBatch(())) as collect,
            ):
                self.assertIn("Preview only", self.call(args))
                self.call(args + " --execute", 1)
                self.call("--demo " + args + " --execute", 1)
                collect.assert_not_called()
                with patch.dict(os.environ, dict.fromkeys(cfg.credentials, "fixture-value")):
                    self.assertNotIn("fixture-value", self.call("ads providers"))
                    self.assertIn("Preview only", self.call(args))
                    collect.assert_not_called()
                    self.call(args + " --execute")
                    collect.assert_called_once()
        opener.assert_not_called()

    @patch.object(http, "build_opener")
    def test_invalid_requests_and_previews_leave_no_database(self, opener):
        args = "ads collect mobileaction --store ios --app-id 123 --country DE --start 2025-01-01"
        self.assertIn("200 credits", self.call(args + " --end 2025-01-15"))
        self.call(args + " --end 2025-01-31 --execute", 1)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main((args + " --end 2025-01-15 --exec").split())
        opener.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])

    @patch.object(ad_cli.snap_ads, "collect")
    def test_failed_empty_and_partial_runs_are_distinct(self, fetch):
        fetch.side_effect = [AdBatch((AD,), True), AdBatch(()), ProviderError("unavailable")]
        args = "ads collect snap --advertiser Studio --country DE"
        self.call(args)
        self.call(args)
        self.call(args, 1)
        runs = json.loads(self.call("ads runs"))
        self.assertEqual([r["outcome"] for r in runs], ["failed", "empty", "partial"])
        self.assertEqual(len(json.loads(self.call("ads list"))), 1)
        self.assertEqual(len(json.loads(self.call("ads history 1"))), 1)
        self.call("ads review 1 --hook start --mechanic jump --hypothesis compare")
        self.assertIn("compare", Path(self.call("ads report").strip()).read_text())
        self.assertFalse((self.folder / "demo").exists())

    @patch.object(http, "build_opener")
    def test_local_imports_never_contact_a_provider(self, opener):
        file = self.folder / "example.csv"
        header = "ad_id,advertiser,title,format,first_seen\n"
        cmd = f"ads import-csv {file} --country DE --source apple"
        file.write_text(header + "abc,Example,Sample,video,2025-01-01\n")
        self.assertIn("sample", self.call(cmd))
        self.assertIn("import-apple", self.call("ads list"))
        file.write_text(header + "bad,Example,Title,video,https://example.org/?token=hidden\n")
        self.assertNotIn("hidden", self.call(cmd, 1))
        file.write_text(header + "bad,Example,Title,video,2025-01-02,extra\n")
        self.call(cmd, 1)
        file.write_text(
            json.dumps(
                dict(
                    advertiser_id="AR1",
                    creative_id="CR1",
                    ad_format_type="video",
                    region_stats=[
                        dict(
                            region_code="DE",
                            first_shown="2025-01-01",
                            last_shown="2025-01-02",
                            times_shown_lower_bound=100,
                            times_shown_upper_bound=200,
                        )
                    ],
                )
            )
        )
        self.call(f"ads import-google {file} --advertiser-id AR1 --country DE")
        self.assertIn("100–200", Path(self.call("ads report").strip()).read_text())
        self.assertEqual(len(json.loads(self.call("ads runs"))), 2)
        opener.assert_not_called()
