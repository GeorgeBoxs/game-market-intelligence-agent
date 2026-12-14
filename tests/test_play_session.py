"""Manual session imports, measurement semantics and the restricted MCP read view."""

import json
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from chartharbor import db, play_db
from chartharbor import play_session as sessions

APP = "org.example.cove"
VIDEO = {"duration_ms": 125_000, "sha256": "f" * 64}


def event(code, ms, agency="free", **details):
    return {"code": code, "elapsed_ms": ms, "agency": agency, "note": "Private note", **details}


def observation(plan, *events):
    return dict(
        sessions.template(plan),
        observed_ms=120_000,
        continuous_until_ms=120_000,
        reviewed_until_ms=120_000,
        entry_state="fresh",
        entry_route="icon",
        end_reason="Private stopping point",
        events=list(events),
    )


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(Path(":memory:"))
        self.addCleanup(self.conn.close)
        self.plan = self.make_plan()
        self.data = observation(self.plan, event("action", 15_000))

    def make_plan(self, app_id=APP, target="Private action question"):
        ref = play_db.create_plan(self.conn, "android", app_id, "CA", target=target)
        return play_db.get_plan(self.conn, ref)

    def test_exact_plan_and_listing_required(self):
        other = self.make_plan(target="Alternate research question")
        for field, value in [
            ("plan_id", other["plan_id"]),
            ("plan_hash", other["plan_hash"]),
            ("app_id", "org.example.bay"),
            ("store", "ios"),
            ("plan_id", True),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                sessions.save(self.conn, dict(self.data, **{field: value}))
        self.assertEqual(sessions.compare(self.conn), [])

    def test_can_restore_an_earlier_value_from_latest_revision(self):
        sessions.save(self.conn, self.data)
        sessions.save(self.conn, dict(self.data, revision=1, end_reason="Updated value"))
        restored = sessions.save(self.conn, dict(self.data, revision=2))
        self.assertEqual(restored["revision"], 3)
        self.assertFalse(sessions.save(self.conn, dict(self.data, revision=2))["created"])
        self.assertEqual(len(sessions.compare(self.conn)), 1)

    def test_invalid_headers_and_timing_do_not_create_rows(self):
        for change in [
            {"unexpected": True},
            {"session_key": "path/key"},
            {"revision": True},
            {"observed_at": "2024-01-01T10:00:00"},
            {"end_reason": " "},
            {"country": "ca"},
            {"entry_state": "new"},
            {"observed_ms": 0},
            {"observed_ms": sessions.LIMIT + 1},
            {"continuous_until_ms": -1},
            {"reviewed_until_ms": 120_001},
            {"video_offset_ms": 1},
            {"events": [event("action", 10), event("action", 9)]},
            {"events": [event("action", 1)] * 1001},
        ]:
            with self.subTest(field=next(iter(change))), self.assertRaises(ValueError):
                sessions.save(self.conn, {**self.data, **change})
        self.assertEqual(sessions.compare(self.conn), [])

    def test_reject_ambiguous_or_malformed_event_details(self):
        for item in [
            event("unlisted", 1),
            event("input", 1, "automated"),
            event("action", True),
            event("action", 120_001),
            event("action", 1, note="https://example.org"),
            event("action", 1, end_ms=5),
            event("block", 10, end_ms=10),
            event("choice", 1, "guided", alternative="Different route"),
            event("choice", 1),
            event("cycle", 1),
            event("repeat", 1, cycle="loop", prompted=1),
            event("action", 1, mandatory=True),
            event("source", 1, resource="coin", before=2),
            event("sink", 1, price=2),
            event("sink", 1, resource="coin", before=0, after=2**53),
            event("offer", 1, resource="coin", price=False),
            event("action", 1, unsupported=True),
        ]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                sessions.save(self.conn, dict(self.data, events=[item]))
        self.assertEqual(sessions.compare(self.conn), [])

    def test_append_only_retry_and_concurrent_edit(self):
        first = sessions.save(self.conn, self.data)
        retry = sessions.save(self.conn, self.data)
        self.assertEqual(retry, {**first, "created": False})
        revised = dict(self.data, revision=1, events=[event("action", 60_001)])
        second = sessions.save(self.conn, revised)
        self.assertEqual(second["revision"], 2)
        self.assertFalse(sessions.save(self.conn, revised)["created"])
        with self.assertRaisesRegex(ValueError, "Stale"):
            sessions.save(self.conn, dict(self.data, revision=1, end_reason="Another edit"))
        old = sessions.read(self.conn, first["session_id"])
        self.assertEqual(old["events"], self.data["events"])
        (latest,) = sessions.compare(self.conn, self.plan["plan_id"], 60)
        self.assertEqual(latest["session_id"], second["session_id"])
        self.assertEqual(latest["target_result"], "later")

    def test_event_write_failure_rolls_back_whole_session(self):
        self.conn.execute(
            """CREATE TEMP TRIGGER fail_second BEFORE INSERT ON play_events
               WHEN NEW.seq = 1 BEGIN SELECT RAISE(ABORT, 'fixture error'); END"""
        )
        self.data["events"].append(event("cycle", 20_000, cycle="loop"))
        with self.assertRaises(sqlite3.IntegrityError):
            sessions.save(self.conn, self.data)
        for table in ("play_sessions", "play_events"):
            self.assertEqual(self.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        self.assertFalse(self.conn.in_transaction)

    @patch.object(sessions, "recording", return_value=VIDEO)
    def test_video_offset_revisions_and_reuse(self, recording):
        clip = Path("private.mp4")
        with self.assertRaises(ValueError):
            sessions.save(self.conn, dict(self.data, video_offset_ms=5001), clip)
        original = dict(self.data, video_offset_ms=5000)
        first = sessions.save(self.conn, original, clip)
        saved = sessions.read(self.conn, first["session_id"])
        self.assertEqual(saved["video"], VIDEO)
        self.assertNotIn(str(clip), json.dumps(saved))
        for duplicate in [observation(self.plan), observation(self.make_plan("org.example.bay"))]:
            with self.assertRaises(ValueError):
                sessions.save(self.conn, duplicate, clip)
        edited = dict(self.data, revision=1, end_reason="Correction")
        with self.assertRaises(ValueError):
            sessions.save(self.conn, edited)
        recording.return_value = dict(VIDEO, sha256="e" * 64)
        with self.assertRaises(ValueError):
            sessions.save(self.conn, edited, clip)
        recording.return_value = VIDEO
        self.assertEqual(sessions.save(self.conn, edited, clip)["revision"], 2)

    @patch.object(sessions, "recording", return_value=VIDEO)
    def test_public_summary_is_scoped_and_excludes_private_data(self, _recording):
        self.data["events"].append(event("source", 30_000, resource="Private resource"))
        saved = sessions.save(self.conn, self.data, Path("private.mp4"))
        sessions.save(self.conn, observation(self.make_plan("org.example.other")))
        (row,) = sessions.public_summary(self.conn, "android", APP, 60)
        self.assertEqual(row["session_id"], saved["session_id"])
        self.assertEqual(row["first_free_ms"], 15_000)
        for token in ("Private", "video", "economy", VIDEO["sha256"], self.data["session_key"]):
            self.assertNotIn(token, json.dumps(row))
        self.assertEqual(sessions.public_summary(self.conn, "ios", "123", 60), [])
        for horizon in [True, 0, 7201]:
            with self.assertRaises(ValueError):
                sessions.public_summary(self.conn, "android", APP, horizon)


class EvaluationTests(unittest.TestCase):
    plan = {"ad": {"ad_at_ms": 0}, "country": "CA"}

    def evaluate(self, *events, **changes):
        data = {
            "country": "CA",
            "entry_state": "fresh",
            "entry_route": "icon",
            "observed_ms": 120_000,
            "continuous_until_ms": 120_000,
            "reviewed_until_ms": 120_000,
            "events": list(events),
            **changes,
        }
        return sessions.evaluate(self.plan, data, 60_000)

    def test_guidance_is_not_free_control_and_window_is_inclusive(self):
        events = [event("action", 0, "shown"), event("action", 5000, "guided")]
        self.assertEqual(self.evaluate(*events)["target_result"], "not_seen_in_window")
        within = self.evaluate(*events, event("action", 60_000))
        self.assertEqual(within["observed_actions_ms"]["shown"], 0)
        self.assertEqual(within["first_free_ms"], 60_000)
        self.assertEqual(within["ad_result"], "within")
        later = self.evaluate(*events, event("action", 60_001))
        self.assertEqual(later["target_result"], "later")
        self.assertEqual(later["first_free_ms"], 60_001)

    def test_first_unknown_and_unreviewed_window(self):
        unknown = event("action", 100, "unknown")
        free = event("action", 500)
        for change in [{"continuous_until_ms": None}, {"reviewed_until_ms": 499}]:
            self.assertEqual(self.evaluate(**change)["target_result"], "insufficient")
            seen = self.evaluate(free, **change)
            self.assertEqual(seen["target_result"], "seen_first_unknown")
            self.assertIsNone(seen["first_free_ms"])
        self.assertEqual(self.evaluate(unknown)["target_result"], "insufficient")
        self.assertEqual(self.evaluate(unknown, free)["target_result"], "seen_first_unknown")
        self.assertEqual(self.evaluate(free, reviewed_until_ms=500)["target_result"], "within")

    def test_ad_requires_attestation_and_matching_context(self):
        for change in [{"country": "GB"}, {"entry_route": "link"}, {"entry_state": "returning"}]:
            result = self.evaluate(event("action", 0), **change)
            self.assertEqual(result["target_result"], "within")
            self.assertEqual(result["ad_result"], "different_context")
        for ad in [None, {"title": "A vendor claim"}]:
            self.plan = {"country": "CA", "ad": ad}
            self.assertEqual(self.evaluate(event("action", 0))["ad_result"], "unverified_ad")

    def test_overlapping_blocks_clipped_to_window_and_open_intervals(self):
        blocks = [
            event("block", 1000, end_ms=10_000),
            event("block", 2000, end_ms=3000),
            event("block", 5000, end_ms=12_000),
            event("block", 59_000, end_ms=90_000),
        ]
        result = self.evaluate(*blocks)
        self.assertEqual(result["known_blocked_ms"], 12_000)
        self.assertTrue(result["block_coverage_complete"])
        self.assertFalse(
            self.evaluate(*blocks, reviewed_until_ms=59_999)["block_coverage_complete"]
        )
        opened = self.evaluate(*blocks, event("block", 59_500))
        self.assertFalse(opened["block_coverage_complete"])
        self.assertEqual(opened["known_blocked_ms"], 12_000)

    def test_milestones_require_matching_cycles_and_mandatory_switch(self):
        result = self.evaluate(
            event("input", 0, "shown"),
            event("input", 100, "guided"),
            event("repeat", 200, cycle="loop"),
            event("cycle", 300, "guided", cycle="loop"),
            event("repeat", 400, cycle="other"),
            event("repeat", 500, "guided", cycle="loop"),
            event("repeat", 600, cycle="loop", prompted=True),
            event("switch", 700, mandatory=False),
            event("cycle", 800, cycle="loop"),
            event("switch", 900, mandatory=True),
            event("cycle", 1000, cycle="loop"),
            event("offer", 60_001),
        )
        milestones = result["observed_in_window_ms"]
        self.assertEqual(milestones["input"], 100)
        self.assertEqual(milestones["repeat"], 600)
        self.assertNotIn("offer", milestones)
        self.assertEqual(result["cycles_before_switch"], 2)

    def test_repeat_after_mandatory_switch_is_outside_initial_cycle(self):
        row = self.evaluate(
            event("cycle", 10, cycle="loop"),
            event("switch", 30, mandatory=True),
            event("repeat", 50, cycle="loop", prompted=True),
        )
        self.assertNotIn("repeat", row["observed_in_window_ms"])

    def test_ledger_preserves_stated_price_and_net_change_separately(self):
        result = self.evaluate(
            event("offer", 100, resource="shell", price=8),
            event("sink", 200, resource="shell", price=8, before=10, after=5),
            event("source", 300, resource="shell", before=5, after=5),
            event("source", 60_001, resource="shell", before=5, after=9),
        )
        self.assertEqual(
            [(e["displayed_price"], e["net_change"]) for e in result["economy"]],
            [(8, None), (8, -5), (None, 0)],
        )
