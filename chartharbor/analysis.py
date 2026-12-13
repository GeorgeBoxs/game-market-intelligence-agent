"""Deterministic evidence for CLI reports and read-only assistant tools."""

import sqlite3
from datetime import date, timedelta


def charts(conn: sqlite3.Connection) -> list[dict]:
    return [
        dict(row)
        for row in conn.execute(
            """SELECT provider,store,country,category,depth,MIN(day) AS first_day,
                  MAX(day) AS day,COUNT(*) AS samples FROM snapshots
           GROUP BY provider,store,country,category,depth
           ORDER BY day DESC, provider,store,country,category,depth"""
        )
    ]


def _snapshot(conn, scope, day):
    return conn.execute(
        """SELECT id FROM snapshots WHERE provider=? AND store=? AND country=?
           AND category=? AND depth=? AND day=?""",
        (*scope, day.isoformat()),
    ).fetchone()


def movers(
    conn: sqlite3.Connection,
    provider: str,
    store: str,
    country: str,
    category: str,
    depth: int,
    day: date,
    days: int = 7,
) -> dict:
    """Compare exact calendar endpoints. An absent baseline never creates a new entry."""
    if not 1 <= days <= 365 or day.toordinal() <= days:
        raise ValueError("Use a lookback of 1 to 365 days and a valid comparison date")
    previous = day - timedelta(days=days)
    scope = provider, store, country, category, depth
    current = _snapshot(conn, scope, day)
    if current is None:
        raise ValueError("No matching chart on that date. Check available charts first.")
    baseline = _snapshot(conn, scope, previous)
    rows = conn.execute(
        """SELECT l.app_id, p.name, p.publisher, p.rank, b.rank AS previous_rank
           FROM positions p JOIN listings l ON p.listing_id=l.id
           LEFT JOIN positions b ON b.listing_id=p.listing_id AND b.snapshot_id=?
           WHERE p.snapshot_id=? ORDER BY p.rank""",
        (baseline[0] if baseline else None, current[0]),
    )
    items = []
    for row in rows:
        item = dict(row)
        before = item["previous_rank"]
        item["gain"] = before - item["rank"] if before is not None else None
        item["status"] = (
            "no_baseline" if baseline is None else "entered" if before is None else "ranked"
        )
        items.append(item)
    return dict(
        provider=provider,
        store=store,
        country=country,
        category=category,
        depth=depth,
        day=day.isoformat(),
        baseline=previous.isoformat(),
        comparable=baseline is not None,
        entries=items,
    )


def profile(conn: sqlite3.Connection, store: str, app_id: str) -> dict:
    listing = conn.execute(
        "SELECT id FROM listings WHERE store=? AND app_id=?", (store, app_id)
    ).fetchone()
    if listing is None:
        raise ValueError("Unknown listing")
    key = (listing[0],)
    ranks = conn.execute(
        """SELECT s.day,s.provider,s.country,s.category,s.depth,p.rank,p.name,p.publisher
           FROM positions p JOIN snapshots s ON s.id=p.snapshot_id
           WHERE p.listing_id=? ORDER BY s.day DESC,s.id DESC LIMIT 100""",
        key,
    )
    estimates = conn.execute(
        """SELECT provider,country,start_day,end_day,metric,value,unit
           FROM estimates WHERE listing_id=? ORDER BY end_day DESC,id DESC LIMIT 100""",
        key,
    )
    return dict(
        store=store,
        app_id=app_id,
        ranks=[dict(r) for r in ranks],
        estimates=[dict(m) for m in estimates],
    )


def latest(conn: sqlite3.Connection, days: int = 7) -> list[dict]:
    return [
        movers(
            conn,
            c["provider"],
            c["store"],
            c["country"],
            c["category"],
            c["depth"],
            date.fromisoformat(c["day"]),
            days,
        )
        for c in charts(conn)
    ]


def brief(conn: sqlite3.Connection) -> list[dict]:
    """The five largest observed weekly gains across each series' latest day."""
    choices = []
    for chart in latest(conn):
        entries = chart.pop("entries")
        for entry in entries:
            if (entry["gain"] or 0) > 0:
                choices.append({**chart, **entry})
    return sorted(choices, key=lambda x: (-x["gain"], x["rank"], x["app_id"]))[:5]


def shortlist(
    conn: sqlite3.Connection, day: date, days: int = 7, min_gain: int = 5, markets: int = 2
) -> list[dict]:
    """Find sustained cross-market movers with full daily coverage in each market."""
    if not 1 <= days <= 365 or day.toordinal() <= days or min_gain < 1 or markets < 1:
        raise ValueError("Check date, lookback, minimum gain and market count")
    start = (day - timedelta(days=days)).isoformat()
    rows = conn.execute(
        """SELECT s.provider, s.store, s.category, s.depth, l.app_id, s.country,
                  MAX(CASE WHEN s.day=:start THEN p.rank END) AS old_rank,
                  MAX(CASE WHEN s.day=:end THEN p.rank END) AS recent_rank,
                  MAX(CASE WHEN s.day=:end THEN p.name END) AS title
           FROM snapshots s JOIN positions p ON p.snapshot_id=s.id
           JOIN listings l ON l.id=p.listing_id
           WHERE s.day BETWEEN :start AND :end
           GROUP BY s.provider,s.store,s.category,s.depth,l.app_id,s.country
           HAVING COUNT(*)=:samples AND old_rank-recent_rank>=:gain
           ORDER BY s.country""",
        {"start": start, "end": day.isoformat(), "samples": days + 1, "gain": min_gain},
    )
    games = {}
    for r in rows:
        key = tuple(r[k] for k in ("provider", "store", "category", "depth", "app_id"))
        item = games.setdefault(
            key,
            {
                "provider": r["provider"],
                "store": r["store"],
                "category": r["category"],
                "depth": r["depth"],
                "app_id": r["app_id"],
                "start": start,
                "end": day.isoformat(),
                "markets": [],
                "min_gain": r["depth"],
            },
        )
        gain = r["old_rank"] - r["recent_rank"]
        item["markets"].append(
            {
                "country": r["country"],
                "title": r["title"],
                "previous": r["old_rank"],
                "current": r["recent_rank"],
                "gain": gain,
            }
        )
        item["min_gain"] = min(item["min_gain"], gain)
    return sorted(
        (g for g in games.values() if len(g["markets"]) >= markets),
        key=lambda g: (-len(g["markets"]), -g["min_gain"], g["app_id"]),
    )
