"""Exercise module boundaries through the dependency-free CLI and local SQLite."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from chartharbor import ad_db, cli, db, demo, play_db, play_report, play_session
from chartharbor.report import _digest

APP = "org.example.route"
SCOPE = ["--app-id", APP, "--store", "android"]
PLAN = ["play", "plan", *SCOPE, "--country", "CA", "--target", "Can I choose the next route?"]


class GameplayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        env = patch.dict(
            os.environ, {"CHARTHARBOR_HOME": folder.name, "APPBRAIN_KEY": "example-key"}
        )
        env.start()
        self.addCleanup(env.stop)
        self.db = self.home / "live" / "market.sqlite3"

    def run_cli(self, *args, ok=True):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            status = cli.main([str(a) for a in args])
        self.assertEqual(status, 0 if ok else 1, stream.getvalue())
        return stream.getvalue()

    def call(self, *args):
        return json.loads(self.run_cli(*args))

    def test_preview_does_not_open_data_or_send_requests(self):
        with (
            patch("chartharbor.providers.brain.get_json") as paid,
            patch("chartharbor.play_planner._ollama") as local,
        ):
            self.assertTrue(self.call("play", "sdk", *SCOPE)["preview"])
            self.assertTrue(self.call(*PLAN, "--model", "example:4b")["preview"])
            self.run_cli("--demo", "play", "sdk", *SCOPE, "--execute", ok=False)
            self.run_cli(*PLAN, "--execute", ok=False)
            self.assertFalse(self.db.exists())
            paid.assert_not_called()
            local.assert_not_called()

    def test_metered_modes_reuse_one_response_and_keep_unknowns(self):
        with patch(
            "chartharbor.providers.brain.get_json",
            return_value={
                "package": APP,
                "libraries": ["Test"] + [f"Lib{i}" for i in range(50)] + ["Unity Ads"],
                "estimatedRecentDownloads": 0,
                "versionString": "1.0",
            },
        ) as api:
            self.run_cli("enrich", "appbrain", APP, APP, "--store", "android", "--execute")
            api.assert_called_once()
            self.assertEqual(self.call("play", "sources", *SCOPE)[0]["version"], "1.0")
            plan = self.call(*PLAN)
            self.assertIn("offer", [t["category"] for t in plan["tasks"]])
            api.return_value = {"package": APP}
            result = self.call("play", "sdk", *SCOPE, "--execute")
            self.assertEqual(api.call_count, 2)
            self.assertEqual(result["inventories"][0]["coverage"], "unknown")
            self.assertEqual(result["estimates"], 0)
            self.assertNotIn("example-key", str(result))
        with closing(db.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT value FROM estimates").fetchone()[0], 0)
            self.assertEqual(play_db.get_plan(conn, plan["plan_id"]), plan)

    def test_provider_atomicity(self):
        with (
            closing(db.connect(self.db)) as conn,
            patch(
                "chartharbor.providers.brain.get_json",
                return_value={"package": APP, "estimatedRecentDownloads": 4},
            ) as api,
        ):
            conn.execute(
                "CREATE TRIGGER reject_source BEFORE INSERT ON play_sources BEGIN SELECT RAISE(ABORT,'test'); END;"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                play_db.appbrain(conn, "android", [APP])
            api.assert_called_once()
            for table in ("play_sources", "estimates", "listings"):
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_scan_to_plan_no_raw_assets_and_version_filter(self):
        path = self.home / "unpublished.apk"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(
                "AndroidManifest.xml", f'<manifest package="{APP}" versionName="2.0"/>'
            )
            archive.writestr("assets/private.json", "MoveCost private_value")
            archive.writestr("lib/abi/libil2cpp.so", b"")
        scanned = self.call("play", "scan", *SCOPE, path)
        self.assertEqual(scanned["backend"], "IL2CPP")
        self.assertEqual(scanned["signals"], ["movement_cost"])
        self.assertNotIn("private", str(scanned))
        with patch(
            "chartharbor.providers.brain.get_json",
            return_value={"package": APP, "versionString": "1.0", "libraries": ["Unity Ads"]},
        ):
            self.call("play", "sdk", *SCOPE, "--execute")
        trial = self.call(*PLAN, "--build-id", scanned["source_id"])
        self.assertIn("excluded", trial["sources"][1])
        self.assertNotIn("offer", [t["category"] for t in trial["tasks"]])
        self.assertIn("movement_cost", str(trial["evidence"]))
        base = self.call(*PLAN, "--baseline")
        self.assertFalse(base["sources"])
        self.assertNotEqual(base["plan_id"], trial["plan_id"])
        self.assertEqual(self.call(*PLAN), trial)
        self.run_cli(*PLAN, "--build-id", "999", ok=False)
        self.assertEqual(len(self.call("play", "queue", "--country", "CA")), 2)

    def test_ad_requires_exact_run_scope_and_explicit_review(self):
        with closing(db.connect(self.db)) as conn:
            demo.seed(conn)
            demo.seed(conn)
            self.assertEqual(conn.execute("SELECT count(*) FROM play_sessions").fetchone()[0], 1)
            raw = play_db.get_plan(conn, 1)
            ad = raw["ad"]
            scope = dict(creative_ref=ad["creative_ref"], run_id=ad["run_id"], target="New target")
            for store, app, country in [
                ("ios", "6", "CA"),
                ("android", "demo.6", "GB"),
                ("android", "demo.0", "CA"),
            ]:
                with self.assertRaises(ValueError):
                    play_db.create_plan(conn, store, app, country, **scope)
            for change in (
                dict(run_id=999),
                dict(run_id=None),
                dict(surface="image", ad_at_ms=0),
                dict(surface="video"),
                dict(ad_at_ms=10),
            ):
                with self.assertRaises(ValueError):
                    play_db.create_plan(conn, "android", "demo.6", "CA", **(scope | change))
            ref = play_db.create_plan(conn, "android", "demo.6", "CA", **scope)
            self.assertNotIn("ad_at_ms", play_db.get_plan(conn, ref)["ad"])
            ad_db.review(conn, ad["creative_ref"], "Another hook", "Another mechanic", "Changed")
            self.assertEqual(play_db.get_plan(conn, 1), raw)
            self.assertNotEqual(play_db.create_plan(conn, "android", "demo.6", "CA", **scope), ref)

    def test_manual_brief_and_local_editor(self):
        brief = self.home / "brief.json"
        task = dict(
            category="choice",
            basis="Research note",
            hypothesis="Two actions may be available",
            alternative="One button",
            instruction="Check both routes",
            expected="Two choices",
            fallback="Log the gate",
        )
        brief.write_text(json.dumps({"tasks": [task]}))
        plan = self.call(*PLAN, "--brief", brief, "--name", "</script><img src=x>")
        self.assertEqual(plan["planner"], "manual")
        self.assertEqual(plan, self.call("play", "tasks", "--plan", 1))
        self.assertEqual(plan["tasks"][0]["evidence_ids"], ["E3"])
        report = Path(self.run_cli("play", "report").strip()).read_text()
        self.assertNotIn("</script><img", report)
        self.assertIn("&lt;/script&gt;", report)
        self.assertIn('pattern="[A-Z]{2}"', report)
        self.assertIn("default-src 'none'", report)
        self.assertIn(_digest(play_report._JS), report)
        self.assertIn(_digest(play_report._CSS), report)
        self.assertNotIn(str(brief), report)
        for text in ('{"tasks":[]}', json.dumps({"tasks": [task, task]}), "bad data", "[" * 10000):
            brief.write_text(text)
            self.run_cli(*PLAN, "--brief", brief, ok=False)

    def test_cli_sessions_revision_and_comparison(self):
        self.call(*PLAN)
        data = self.call("play", "template", "--plan", 1)
        data.update(
            entry_state="fresh",
            entry_route="icon",
            observed_ms=65000,
            end_reason="End of test",
            continuous_until_ms=65000,
            reviewed_until_ms=65000,
            events=[
                dict(elapsed_ms=62000, code="action", agency="free", note="Observed a response")
            ],
        )
        path = self.home / "session.json"
        path.write_text(json.dumps(data))
        self.assertTrue(self.call("play", "import", path)["created"])
        self.assertFalse(self.call("play", "import", path)["created"])
        result = self.call("play", "compare", "--horizon", 60)[0]
        self.assertEqual(result["target_result"], "later")
        self.assertEqual(result["ad_result"], "unverified_ad")
        edited = self.call("play", "export", 1)
        edited["events"][0]["elapsed_ms"] = 53000
        path.write_text(json.dumps(edited))
        self.assertEqual(self.call("play", "import", path)["revision"], 2)
        (result,) = self.call("play", "compare", "--plan", "1", "--horizon", "60")
        self.assertEqual(result["target_result"], "within")
        self.run_cli("play", "compare", "--plan", 999, ok=False)
        self.run_cli("play", "compare", "--horizon", 0, ok=False)

    def test_v2_upgrade_and_downgrade_preserve_ad_records(self):
        with closing(db.connect(self.db)) as conn:
            demo.seed(conn)
            for table, field in (
                ("play_sources", "listing_id"),
                ("play_sessions", "plan_id"),
                ("play_events", "session_id"),
                ("play_plans", "observation_id"),
            ):
                plan = conn.execute(
                    f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE {field}=?", (1,)
                )
                self.assertIn("INDEX", plan.fetchone()[3])
            self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())
            conn.executescript((db.MIGRATIONS / f"{db.SCHEMA[2]}.down.sql").read_text())
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
        with closing(db.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("SELECT count(*) FROM ad_observations").fetchone()[0], 4)
            self.assertFalse(play_session.compare(conn))
            demo.seed(conn)
            self.assertEqual(play_session.compare(conn)[0]["first_free_ms"], 74000)
