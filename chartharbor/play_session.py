"""Manual play observations. All clocks are milliseconds since the first app frame."""

import json
import re
import uuid
from datetime import UTC, datetime

from .play_db import encode, fingerprint, get_plan, plain
from .play_planner import CATEGORIES
from .play_video import recording

LIMIT = 7_200_000
AGENCY = ("shown", "guided", "free", "unknown")


def template(plan):
    return {
        "protocol": 1,
        "plan_id": plan["plan_id"],
        "plan_hash": plan["plan_hash"],
        "session_key": uuid.uuid4().hex,
        "revision": 0,
        "store": plan["store"],
        "app_id": plan["app_id"],
        "country": plan["country"],
        "locale": "unknown",
        "build": "unknown",
        "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "entry_state": "unknown",
        "entry_route": "unknown",
        "observed_ms": 0,
        "continuous_until_ms": None,
        "reviewed_until_ms": None,
        "end_reason": "",
        "video_offset_ms": 0,
        "events": [],
    }


def _ms(value, upper=LIMIT):
    if type(value) is not int or not 0 <= value <= upper:
        raise ValueError(f"Expected whole milliseconds between 0 and {upper}")
    return value


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", value):
        raise ValueError("Invalid session or cycle identifier")
    return value


def _validate_event(e, total):
    required = {"code", "elapsed_ms", "agency", "note"}
    optional = {
        "end_ms",
        "cycle",
        "mandatory",
        "prompted",
        "resource",
        "before",
        "after",
        "price",
        "alternative",
    }
    if not isinstance(e, dict) or not required <= e.keys() <= required | optional:
        raise ValueError("Unexpected event fields")
    code = e["code"]
    if not isinstance(code, str) or code not in CATEGORIES or e["agency"] not in AGENCY:
        raise ValueError("Invalid event code or agency")
    plain(e["note"], 800)
    start = _ms(e["elapsed_ms"], total)
    if "end_ms" in e and (code != "block" or _ms(e["end_ms"], total) <= start):
        raise ValueError("Only a block can have an end, after its start")
    if code in ("cycle", "repeat") or "cycle" in e:
        _identifier(e.get("cycle"))
    if code == "choice" and e["agency"] != "free":
        raise ValueError("A choice requires independent control. Use action for a guided step.")
    if code == "choice" or "alternative" in e:
        plain(e.get("alternative"))
    for field, codes in (("mandatory", ("offer", "switch")), ("prompted", ("repeat",))):
        if field in e and (code not in codes or type(e[field]) is not bool):
            raise ValueError(f"Invalid {field} flag")
    if "resource" in e:
        plain(e["resource"], 80)
    if ("before" in e) != ("after" in e):
        raise ValueError("Record both balances or leave both blank")
    for field in ("before", "after", "price"):
        if field in e and (
            "resource" not in e or type(e[field]) is not int or not 0 <= e[field] < 2**53
        ):
            raise ValueError("Use a named resource and nonnegative whole units")


def _validate(plan, data, video):
    if (
        data.keys() != template(plan).keys()
        or type(data["protocol"]) is not int
        or data["protocol"] != 1
    ):
        raise ValueError("Use an unmodified session template structure")
    for field in ("plan_id", "plan_hash", "store", "app_id"):
        if data[field] != plan[field]:
            raise ValueError("Session does not belong to this version of the plan")
    _identifier(data["session_key"])
    if type(data["revision"]) is not int or not 0 <= data["revision"] < 2**31:
        raise ValueError("Invalid base revision")
    if not re.fullmatch("[A-Z]{2}", plain(data["country"], 2)):
        raise ValueError("Invalid session country")
    plain(data["locale"], 32)
    plain(data["build"], 80)
    plain(data["end_reason"])
    if datetime.fromisoformat(plain(data["observed_at"], 48)).tzinfo is None:
        raise ValueError("Use ISO time with a UTC offset")
    if data["entry_state"] not in ("fresh", "returning", "unknown") or data["entry_route"] not in (
        "icon",
        "link",
        "unknown",
    ):
        raise ValueError("Invalid starting conditions")
    total = _ms(data["observed_ms"])
    if total == 0:
        raise ValueError("Set the actual observation duration")
    for key in ("continuous_until_ms", "reviewed_until_ms"):
        if data[key] is not None:
            _ms(data[key], total)
    offset = _ms(data["video_offset_ms"])
    if (offset and not video) or (video and total + offset > video["duration_ms"]):
        raise ValueError("Session must fit the supplied video after the start offset")
    events = data["events"]
    if not isinstance(events, list) or len(events) > 1000:
        raise ValueError("Supply at most 1,000 confirmed events")
    prev = -1
    for e in events:
        _validate_event(e, total)
        if e["elapsed_ms"] < prev:
            raise ValueError("Order events by elapsed time")
        prev = e["elapsed_ms"]


def save(conn, data, video_path=None):
    """Retrying identical input is safe. Changes require the latest revision number."""
    if not isinstance(data, dict) or type(data.get("plan_id")) is not int:
        raise ValueError("Missing or invalid plan ID")
    plan = get_plan(conn, data["plan_id"])
    video = recording(video_path) if video_path else None
    _validate(plan, data, video)
    header = dict(data)
    events = header.pop("events")
    base = header.pop("revision")
    header["video"] = video
    sha = video["sha256"] if video else None
    key = header["plan_id"], header["session_key"]
    digest = fingerprint([header, events])
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        previous = conn.execute(
            """SELECT id,revision,fingerprint,recording_hash FROM play_sessions
            WHERE plan_id=? AND session_key=? ORDER BY revision DESC LIMIT 1""",
            key,
        ).fetchone()
        if previous and previous["fingerprint"] == digest:
            return dict(session_id=previous["id"], revision=previous["revision"], created=False)
        if base != (previous["revision"] if previous else 0):
            raise ValueError("Stale session. Start from the latest revision")
        if previous and previous["recording_hash"] and previous["recording_hash"] != sha:
            raise ValueError("Supply the original recording for a revision")
        if (
            sha
            and conn.execute(
                """SELECT 1 FROM play_sessions s JOIN play_plans p ON p.id=s.plan_id
            JOIN listings l ON l.id=p.listing_id WHERE s.recording_hash=? AND
             ((s.plan_id=? AND s.session_key<>?) OR l.store<>? OR l.app_id<>?)""",
                (sha, *key, plan["store"], plan["app_id"]),
            ).fetchone()
        ):
            raise ValueError("This video is already assigned to another session or listing")
        ref = conn.execute(
            """INSERT INTO play_sessions
            (plan_id,session_key,revision,fingerprint,recording_hash,header) VALUES(?,?,?,?,?,?)""",
            (*key, base + 1, digest, sha, encode(header)),
        ).lastrowid
        conn.executemany(
            "INSERT INTO play_events(session_id,seq,elapsed_ms,code,details) VALUES(?,?,?,?,?)",
            [
                (
                    ref,
                    i,
                    e["elapsed_ms"],
                    e["code"],
                    encode({k: v for k, v in e.items() if k not in ("elapsed_ms", "code")}),
                )
                for i, e in enumerate(events)
            ],
        )
        return dict(session_id=ref, revision=base + 1, created=True)


def read(conn, session_id):
    row = conn.execute("SELECT * FROM play_sessions WHERE id=?", (session_id,)).fetchone()
    if not row:
        raise ValueError("Unknown session")
    events = conn.execute(
        "SELECT * FROM play_events WHERE session_id=? ORDER BY seq", (session_id,)
    )
    return dict(
        **json.loads(row["header"]),
        revision=row["revision"],
        events=[
            dict(elapsed_ms=r["elapsed_ms"], code=r["code"], **json.loads(r["details"]))
            for r in events
        ],
    )


def _blocked(events, limit):
    total = last = 0
    complete = True
    for e in events:
        if e["code"] != "block" or e["elapsed_ms"] >= limit:
            continue
        if "end_ms" not in e:
            complete = False
            continue
        end = min(limit, e["end_ms"])
        total += max(0, end - max(last, e["elapsed_ms"]))
        last = max(last, end)
    return total, complete


def evaluate(plan, data, horizon_ms):
    if not _ms(horizon_ms):
        raise ValueError("Select a positive horizon")
    events = data["events"]
    continuous = data["continuous_until_ms"]
    reviewed = data["reviewed_until_ms"]
    through = -1 if None in (continuous, reviewed) else min(continuous, reviewed)
    times = {a: None for a in AGENCY}
    for e in events:
        if e["code"] == "action" and times[e["agency"]] is None:
            times[e["agency"]] = e["elapsed_ms"]
    free = times["free"]
    unclear = times["unknown"]
    first_known = free is not None and free <= through and (unclear is None or unclear >= free)
    if free is not None and free <= horizon_ms:
        result = "within" if first_known else "seen_first_unknown"
    elif through < horizon_ms or (unclear is not None and unclear <= horizon_ms):
        result = "insufficient"
    elif first_known:
        result = "later"
    else:
        result = "not_seen_in_window"
    if not plan["ad"] or "ad_at_ms" not in plan["ad"]:
        verdict = "unverified_ad"
    elif (
        data["country"] != plan["country"]
        or data["entry_state"] != "fresh"
        or data["entry_route"] != "icon"
    ):
        verdict = "different_context"
    else:
        verdict = result
    bound = min(data["observed_ms"], horizon_ms)
    window = [e for e in events if e["elapsed_ms"] <= bound]
    blocked, closed = _blocked(window, bound)
    milestones = {}
    repeat_prompted = None
    completed = set()
    cycles = 0
    switched = False
    ledger = []
    for e in window:
        code = e["code"]
        t = e["elapsed_ms"]
        if (
            code == "input"
            and e["agency"] in ("free", "guided")
            or code in ("choice", "offer", "switch")
        ):
            milestones.setdefault(code, t)
        if code == "switch" and e.get("mandatory") is True:
            switched = True
        if (
            code == "repeat"
            and not switched
            and e["agency"] == "free"
            and e["cycle"] in completed
            and "repeat" not in milestones
        ):
            milestones["repeat"] = t
            repeat_prompted = e.get("prompted")
        if code == "cycle" and e["agency"] in ("free", "guided"):
            completed.add(e["cycle"])
            milestones.setdefault("cycle", t)
            if not switched:
                cycles += 1
        if "resource" in e:
            ledger.append(
                dict(
                    code=code,
                    elapsed_ms=t,
                    resource=e["resource"],
                    displayed_price=e.get("price"),
                    net_change=e["after"] - e["before"] if "after" in e else None,
                )
            )
    return dict(
        target_result=result,
        ad_result=verdict,
        horizon_ms=horizon_ms,
        through_ms=through if through >= 0 else None,
        observed_actions_ms=times,
        first_free_ms=free if first_known else None,
        observed_in_window_ms=milestones,
        cycles_before_switch=cycles,
        repeat_prompted=repeat_prompted,
        known_blocked_ms=blocked,
        block_coverage_complete=closed and through >= horizon_ms,
        economy=ledger,
    )


def compare(conn, plan_id=None, horizon=600, *, store=None, app_id=None, limit=100):
    if type(horizon) is not int or not 1 <= horizon <= 7200:
        raise ValueError("Select a horizon of 1 to 7,200 seconds")
    if plan_id is not None:
        get_plan(conn, plan_id)
    rows = conn.execute(
        """SELECT s.id,s.plan_id,s.revision FROM play_sessions s
        JOIN play_plans p ON p.id=s.plan_id JOIN listings l ON l.id=p.listing_id
        WHERE (? IS NULL OR p.id=?) AND (? IS NULL OR (l.store=? AND l.app_id=?))
        AND NOT EXISTS (SELECT 1 FROM play_sessions n WHERE n.plan_id=s.plan_id
         AND n.session_key=s.session_key AND n.revision>s.revision)
        ORDER BY s.id DESC LIMIT ?""",
        (plan_id, plan_id, store, store, app_id, limit),
    )
    result = []
    for row in rows:
        plan = get_plan(conn, row["plan_id"])
        data = read(conn, row["id"])
        result.append(
            dict(
                session_id=row["id"],
                plan_id=row["plan_id"],
                revision=row["revision"],
                store=plan["store"],
                app_id=plan["app_id"],
                country=data["country"],
                entry_state=data["entry_state"],
                entry_route=data["entry_route"],
                **evaluate(plan, data, horizon * 1000),
            )
        )
    return result


def public_summary(conn, store, app_id, horizon):
    """The MCP view excludes notes, questions, resource names and media identifiers."""
    from .creatives import validate_listing

    validate_listing(store, app_id)
    keys = (
        "plan_id",
        "session_id",
        "country",
        "entry_state",
        "entry_route",
        "target_result",
        "ad_result",
        "horizon_ms",
        "through_ms",
        "first_free_ms",
        "cycles_before_switch",
        "known_blocked_ms",
        "block_coverage_complete",
    )
    return [
        {k: r[k] for k in keys}
        for r in compare(conn, horizon=horizon, store=store, app_id=app_id, limit=25)
    ]
