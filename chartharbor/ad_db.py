"""Append-only campaign observations, local decisions and bounded read views."""

import json
import re
import sqlite3

from .creatives import AdBatch, check_text, validate_listing
from .db import _listing


def save(
    conn: sqlite3.Connection,
    provider: str,
    country: str,
    scope: str,
    batch: AdBatch | None,
) -> dict:
    """A failed request has no batch. A successful empty result has an empty batch."""
    if not re.fullmatch(r"[a-z0-9_-]{1,48}", provider) or not re.fullmatch(r"[A-Z]{2}", country):
        raise ValueError("Invalid source or market")
    check_text(scope)
    ads = batch.ads if batch is not None else ()
    if len({ad.ad_id for ad in ads}) != len(ads):
        raise ValueError("Duplicate ad ID in one batch")
    if batch is None:
        outcome = "failed"
    elif batch.has_more:
        outcome = "partial"
    elif provider.startswith("import-") or provider in {"demo", "google"}:
        outcome = "sample"
    else:
        outcome = "complete" if ads else "empty"
    with conn:
        run_id = conn.execute(
            "INSERT INTO ad_runs(provider,country,scope,outcome,result_count) VALUES (?,?,?,?,?)",
            (provider, country, scope, outcome, len(ads)),
        ).lastrowid
        for ad in ads:
            ad.validate(provider, country)
            key = provider, country, ad.ad_id
            conn.execute(
                "INSERT INTO creatives(provider,country,ad_id) VALUES (?,?,?) ON CONFLICT DO NOTHING",
                key,
            )
            ref = conn.execute(
                "SELECT id FROM creatives WHERE provider=? AND country=? AND ad_id=?", key
            ).fetchone()[0]
            obs = conn.execute(
                """INSERT INTO ad_observations
                   (creative_id,run_id,advertiser,title,format,network,status,cta,
                    first_seen,last_seen,start_date,end_date,impressions,score,reach,impressions_low,impressions_high)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ref,
                    run_id,
                    ad.advertiser,
                    ad.title,
                    ad.format,
                    ad.network,
                    ad.status,
                    ad.cta,
                    ad.first_seen,
                    ad.last_seen,
                    ad.start_date,
                    ad.end_date,
                    ad.impressions,
                    ad.score,
                    ad.reach,
                    ad.impressions_low,
                    ad.impressions_high,
                ),
            ).lastrowid
            for store, native in dict.fromkeys(ad.listings):
                conn.execute(
                    "INSERT INTO ad_listings VALUES (?,?)", (obs, _listing(conn, store, native))
                )
            conn.executemany(
                "INSERT INTO ad_assets VALUES (?,?,?)",
                ((obs, a.kind, a.fingerprint) for a in dict.fromkeys(ad.assets)),
            )
    return dict(run_id=run_id, provider=provider, country=country, outcome=outcome, count=len(ads))


def require_ref(conn, ref: int) -> None:
    if (
        not 1 <= ref < 2**63
        or not conn.execute("SELECT 1 FROM creatives WHERE id=?", (ref,)).fetchone()
    ):
        raise ValueError("Unknown reference. Check ads list in this workspace.")


def review(conn, ref: int, hook: str, mechanic: str, hypothesis: str) -> None:
    require_ref(conn, ref)
    for field in (hook, mechanic, hypothesis):
        check_text(field)
        if not field.strip():
            raise ValueError("Complete all three review fields")
    with conn:
        conn.execute(
            """INSERT INTO creative_reviews(creative_id,hook,mechanic,hypothesis) VALUES (?,?,?,?)
               ON CONFLICT(creative_id) DO UPDATE SET hook=excluded.hook,mechanic=excluded.mechanic,
               hypothesis=excluded.hypothesis,reviewed_at=CURRENT_TIMESTAMP""",
            (ref, hook, mechanic, hypothesis),
        )


def save_clip(conn, features: dict, ref: int | None = None) -> dict:
    from .media import similarity

    if ref is not None:
        require_ref(conn, ref)
    digest = features["sha256"]
    matches = []
    known = False
    for other, raw in conn.execute("SELECT sha256,features FROM clip_analyses"):
        if other == digest:
            known = True
        else:
            matches.append(
                dict(sha256=other, similarity=round(similarity(features, json.loads(raw)), 4))
            )
    with conn:
        conn.execute(
            """INSERT INTO clip_analyses(sha256,features) VALUES (?,?)
               ON CONFLICT(sha256) DO UPDATE SET features=excluded.features, analyzed_at=CURRENT_TIMESTAMP""",
            (digest, json.dumps(features, allow_nan=False)),
        )
        if ref is not None:
            conn.execute(
                "INSERT INTO creative_clips VALUES (?,?) ON CONFLICT DO NOTHING", (ref, digest)
            )
    top = sorted(matches, key=lambda item: item["similarity"], reverse=True)[:3]
    return dict(
        sha256=digest,
        known=known,
        ref=ref,
        width=features["width"],
        height=features["height"],
        duration=features["duration"],
        samples=len(features["frames"]),
        cuts=features["cuts"],
        closest=top,
    )


def runs(conn, limit: int = 100) -> list[dict]:
    return [
        dict(row)
        for row in conn.execute("SELECT * FROM ad_runs ORDER BY id DESC LIMIT ?", (limit,))
    ]


def history(conn, ref: int) -> list[dict]:
    require_ref(conn, ref)
    return [
        dict(row)
        for row in conn.execute(
            """SELECT r.id AS run_id,r.captured_at,r.scope,r.outcome,o.impressions,o.score,o.reach,
                  o.impressions_low,o.impressions_high,o.status,o.first_seen,o.last_seen,o.start_date,o.end_date
           FROM ad_observations o JOIN ad_runs r ON r.id=o.run_id
           WHERE o.creative_id=? ORDER BY o.run_id DESC LIMIT 100""",
            (ref,),
        )
    ]


def library(
    conn,
    store: str | None = None,
    app_id: str | None = None,
    country: str | None = None,
    limit: int = 50,
    provider: str | None = None,
    *,
    details=False,
) -> list[dict]:
    """One latest observation per provider, market and ad ID. Never sum cumulative counts."""
    if store is not None or app_id is not None:
        validate_listing(store or "", app_id or "")
    if country is not None and not re.fullmatch("[A-Z]{2}", country):
        raise ValueError("Invalid market")
    if not 1 <= limit <= 1000:
        raise ValueError("Use a limit of 1 to 1000")
    result = []
    query = """
    SELECT c.id AS ref,c.provider,c.ad_id,c.country,o.id AS obs,o.advertiser,o.title,o.format,
           o.cta,o.network,o.status,o.first_seen,o.last_seen,o.start_date,o.end_date,
           o.impressions,o.impressions_low,o.impressions_high,o.score,o.reach,r.scope,r.captured_at,r.outcome,
           v.hook,v.mechanic,v.hypothesis,
           (SELECT count(*) FROM ad_observations h WHERE h.creative_id=c.id) AS observations
    FROM creatives c
    JOIN ad_observations o ON o.creative_id=c.id AND o.run_id=(
        SELECT max(h.run_id) FROM ad_observations h WHERE h.creative_id=c.id
        AND (:native IS NULL OR EXISTS (
          SELECT 1 FROM ad_listings a JOIN listings l ON a.listing_id=l.id
          WHERE a.observation_id=h.id AND l.store=:store AND l.app_id=:native)))
    JOIN ad_runs r ON r.id=o.run_id
    LEFT JOIN creative_reviews v ON v.creative_id=c.id
    WHERE (:market IS NULL OR c.country=:market) AND (:provider IS NULL OR c.provider=:provider)
    ORDER BY r.id DESC,c.id LIMIT :limit"""
    params = dict(market=country, provider=provider, native=app_id, store=store, limit=limit)
    for row in conn.execute(query, params):
        item = dict(row)
        obs = item.pop("obs")
        # A localized chart name requires the same market. Never guess from the advertiser.
        item["listings"] = [
            dict(x)
            for x in conn.execute(
                """SELECT l.store,l.app_id,(SELECT p.name FROM positions p JOIN snapshots s ON s.id=p.snapshot_id
               WHERE p.listing_id=l.id AND s.country=? ORDER BY s.day DESC,s.id DESC LIMIT 1) AS chart_name
               FROM ad_listings a JOIN listings l ON l.id=a.listing_id WHERE a.observation_id=?
               ORDER BY l.store,l.app_id""",
                (item["country"], obs),
            )
        ]
        assets = conn.execute(
            "SELECT kind,fingerprint FROM ad_assets WHERE observation_id=? ORDER BY kind,fingerprint",
            (obs,),
        ).fetchall()
        item["assets"] = sorted({a["kind"] for a in assets})
        if details:
            item["paths"] = [tuple(a) for a in assets]
        item["clips"] = [
            x[0]
            for x in conn.execute(
                "SELECT sha256 FROM creative_clips WHERE creative_id=? ORDER BY sha256",
                (item["ref"],),
            )
        ]
        result.append(item)
    return result
