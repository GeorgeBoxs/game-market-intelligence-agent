"""Frozen research briefs tied to store identity, inventories and specific ad observations."""

import hashlib
import json
import re
import sqlite3

from . import db, pipeline, play_planner
from .creatives import check_text, validate_listing


def encode(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(obj) -> str:
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def plain(value: str, limit: int = 400) -> str:
    check_text(value)
    if not value.strip() or len(value) > limit or re.search(r"[\ud800-\udfff]", value):
        raise ValueError(f"Expected 1 to {limit} characters of plain text")
    return value.strip()


def _add_source(conn, store, app_id, provider, data):
    validate_listing(store, app_id)
    listing = db._listing(conn, store, app_id)
    return conn.execute(
        """INSERT INTO play_sources(listing_id,provider,coverage,version,inventory)
        VALUES (?,?,?,?,?)""",
        (listing, provider, data["coverage"], data["version"], encode(data)),
    ).lastrowid


def save_build(conn, store, app_id, data):
    with conn:
        return _add_source(conn, store, app_id, "build", data)


def appbrain(conn, store, ids):
    """Reuse the response already paid for. Persist estimates and libraries together."""
    for app_id in ids:
        validate_listing(store, app_id)
    (key,) = pipeline.credentials("appbrain")
    metrics, reports = pipeline.brain.lookup(key, store, ids)
    with conn:
        db.insert_metrics(conn, metrics)
        sources = []
        for row in reports:
            ref = _add_source(conn, row["store"], row["app_id"], "appbrain", row)
            sources.append(dict(source_id=ref, **row))
    return {"estimates": len(metrics), "inventories": sources}


def inventories(conn, store, app_id):
    validate_listing(store, app_id)
    rows = conn.execute(
        """SELECT s.id,s.provider,s.captured_at,s.inventory FROM play_sources s
        JOIN listings l ON l.id=s.listing_id WHERE l.store=? AND l.app_id=?
        ORDER BY s.id DESC LIMIT 100""",
        (store, app_id),
    )
    return [
        dict(
            source_id=r["id"],
            provider=r["provider"],
            captured_at=r["captured_at"],
            **json.loads(r["inventory"]),
        )
        for r in rows
    ]


def _snapshot(conn, store, app_id, country, creative_ref, run_id):
    row = conn.execute(
        """SELECT o.id observation_id,o.creative_id creative_ref,o.run_id,o.title,c.provider,
            r.hook,r.mechanic,r.hypothesis
           FROM ad_observations o JOIN creatives c ON c.id=o.creative_id
           JOIN ad_listings a ON a.observation_id=o.id JOIN listings l ON l.id=a.listing_id
           LEFT JOIN creative_reviews r ON r.creative_id=c.id
           WHERE l.store=? AND l.app_id=? AND c.country=? AND c.id=? AND o.run_id=?""",
        (store, app_id, country, creative_ref, run_id),
    ).fetchone()
    if not row:
        raise ValueError("Choose a creative and run linked to this exact app and market")
    ad = dict(row)
    ad["formats"] = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT kind FROM ad_assets WHERE observation_id=? ORDER BY kind",
            (row["observation_id"],),
        )
    ]
    return ad


def _custom(brief, evidence):
    if not isinstance(brief, dict) or set(brief) != {"tasks"}:
        raise ValueError("A manual brief requires a tasks array")
    tasks = brief["tasks"]
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 10:
        raise ValueError("Supply 1 to 10 manual tasks")
    fields = ("hypothesis", "alternative", "instruction", "expected", "fallback")
    seen = set()
    result = []
    for task in tasks:
        if not isinstance(task, dict) or set(task) != {"category", "basis", *fields}:
            raise ValueError("Unexpected manual task fields")
        category = task["category"]
        if (
            not isinstance(category, str)
            or category not in play_planner.CATEGORIES
            or category in seen
        ):
            raise ValueError("Choose a distinct supported task category")
        seen.add(category)
        ref = f"E{len(evidence) + 1}"
        evidence.append({"id": ref, "kind": "question", "value": plain(task["basis"])})
        result.append(
            dict(category=category, evidence_ids=[ref], **{k: plain(task[k]) for k in fields})
        )
    return result


def create_plan(
    conn: sqlite3.Connection,
    store: str,
    app_id: str,
    country: str,
    *,
    target: str,
    name=None,
    creative_ref=None,
    run_id=None,
    surface=None,
    ad_at_ms=None,
    baseline=False,
    model=None,
    brief=None,
    build_id=None,
):
    """An explicit timestamp attests to a human review of this particular ad surface."""
    validate_listing(store, app_id)
    if not re.fullmatch("[A-Z]{2}", country):
        raise ValueError("Expected a country code")
    if (model and brief is not None) or (baseline and build_id is not None):
        raise ValueError("Conflicting planner or evidence options")
    if (creative_ref is None) != (run_id is None):
        raise ValueError("Supply both --creative-ref and --run-id")
    ad = None
    if creative_ref is not None:
        ad = _snapshot(conn, store, app_id, country, creative_ref, run_id)
    if surface is not None or ad_at_ms is not None:
        if (
            not ad
            or surface not in ("video", "playable", "image")
            or surface not in ad["formats"]
            or type(ad_at_ms) is not int
            or not 0 <= ad_at_ms <= 7200000
        ):
            raise ValueError("Confirm the linked ad surface and its independent timestamp")
        ad.update(surface=surface, ad_at_ms=ad_at_ms)
    if name is None:
        row = conn.execute(
            """SELECT p.name FROM positions p JOIN listings l ON l.id=p.listing_id
         JOIN snapshots s ON s.id=p.snapshot_id WHERE l.store=? AND l.app_id=?
         ORDER BY (s.country=?) DESC,s.day DESC,s.id DESC LIMIT 1""",
            (store, app_id, country),
        ).fetchone()
        name = row[0][:200] if row else app_id
    target = plain(target)
    evidence = []

    def add(kind, value, **meta):
        evidence.append(dict(id=f"E{len(evidence) + 1}", kind=kind, value=value, **meta))

    add(
        "baseline",
        "Observe first play from launch. Separate demonstration, tutorial and free control.",
    )
    add("question", target)
    if ad:
        for key in ("title", "hook", "mechanic", "hypothesis"):
            if ad[key] and ad[key].strip():
                add("ad" if key == "title" else "review", plain(ad[key], 4000), field=key)
    tasks = _custom(brief, evidence) if brief is not None else None
    sources = []
    if not baseline:
        for provider in ("build", "appbrain"):
            pinned = build_id if provider == "build" else None
            row = conn.execute(
                """SELECT s.* FROM play_sources s JOIN listings l ON l.id=s.listing_id
                WHERE l.store=? AND l.app_id=? AND s.provider=? AND (? IS NULL OR s.id=?)
                ORDER BY s.id DESC LIMIT 1""",
                (store, app_id, provider, pinned, pinned),
            ).fetchone()
            if row:
                src = json.loads(row["inventory"])
                sources.append(
                    dict(
                        id=row["id"],
                        provider=provider,
                        version=row["version"],
                        coverage=row["coverage"],
                        captured_at=row["captured_at"],
                        identity_verified=src.get("identity_verified", True),
                        engine=src.get("engine"),
                        backend=src.get("backend"),
                        sdk_count=len(src["sdks"]),
                    )
                )
                if (
                    provider == "appbrain"
                    and sources[0]["provider"] == "build"
                    and row["version"]
                    and sources[0]["version"]
                    and row["version"] != sources[0]["version"]
                ):
                    sources[-1]["excluded"] = "Different build version"
                    continue
                for signal in src.get("signals", []):
                    add("signal", signal, source_id=row["id"])
                ranked = sorted(src["sdks"], key=lambda sdk: not play_planner.sdk_offer_hint(sdk))
                for sdk in ranked[:20]:
                    if len(evidence) < 64:
                        add("sdk", sdk, source_id=row["id"])
            elif pinned is not None:
                raise ValueError("Build does not match this listing")
    if tasks is None:
        tasks = play_planner.plan(evidence, model=model)
    document = dict(
        store=store,
        app_id=app_id,
        country=country,
        name=plain(name, 255),
        target=target,
        planner="manual" if brief is not None else (f"ollama/{model}" if model else "rules"),
        ad=ad,
        sources=sources,
        evidence=evidence,
        tasks=tasks,
    )
    digest = fingerprint(document)
    with conn:
        listing = db._listing(conn, store, app_id)
        conn.execute(
            """INSERT INTO play_plans(listing_id,country,observation_id,fingerprint,document)
            VALUES(?,?,?,?,?) ON CONFLICT(fingerprint) DO NOTHING""",
            (listing, country, ad["observation_id"] if ad else None, digest, encode(document)),
        )
        return conn.execute("SELECT id FROM play_plans WHERE fingerprint=?", (digest,)).fetchone()[
            0
        ]


def get_plan(conn, plan_id):
    row = conn.execute("SELECT * FROM play_plans WHERE id=?", (plan_id,)).fetchone()
    if not row:
        raise ValueError("Unknown gameplay plan")
    return dict(
        plan_id=row["id"],
        plan_hash=row["fingerprint"],
        created_at=row["created_at"],
        **json.loads(row["document"]),
    )


def queue(conn, country=None, limit=50):
    rows = conn.execute(
        """WITH candidates AS (
        SELECT listing_id,country FROM play_plans
        UNION SELECT a.listing_id,c.country FROM ad_listings a
            JOIN ad_observations o ON o.id=a.observation_id JOIN creatives c ON c.id=o.creative_id
        UNION SELECT p.listing_id,s.country FROM positions p JOIN snapshots s ON s.id=p.snapshot_id
    ), ads AS (
        SELECT a.listing_id,c.country,count(DISTINCT c.id) ads,count(DISTINCT r.creative_id) reviews
        FROM ad_listings a JOIN ad_observations o ON o.id=a.observation_id
        JOIN creatives c ON c.id=o.creative_id LEFT JOIN creative_reviews r ON r.creative_id=c.id
        GROUP BY a.listing_id,c.country
    )
    SELECT l.store,l.app_id,k.country,coalesce(ads,0) ads,coalesce(reviews,0) reviews,
        p.id plan_id,(SELECT count(DISTINCT s.session_key) FROM play_sessions s WHERE s.plan_id=p.id) sessions
    FROM candidates k JOIN listings l ON l.id=k.listing_id
    LEFT JOIN ads a ON a.listing_id=l.id AND a.country=k.country
    LEFT JOIN play_plans p ON p.listing_id=l.id AND p.country=k.country
    WHERE (? IS NULL OR k.country=?)
    ORDER BY sessions>0,p.id IS NULL,reviews>0 DESC,ads>0 DESC,p.id,l.app_id,l.store,k.country LIMIT ?""",
        (country, country, limit),
    )
    output = []
    for row in rows:
        if row["plan_id"] is not None:
            title = get_plan(conn, row["plan_id"])["name"]
        else:
            name = conn.execute(
                """SELECT p.name FROM positions p JOIN listings l ON p.listing_id=l.id
                JOIN snapshots s ON s.id=p.snapshot_id WHERE l.store=? AND l.app_id=? AND s.country=?
                ORDER BY s.day DESC,s.id DESC LIMIT 1""",
                (row["store"], row["app_id"], row["country"]),
            ).fetchone()
            title = name[0] if name else None
        output.append(dict(row, name=title))
    return output
