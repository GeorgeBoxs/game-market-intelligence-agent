"""Versioned SQLite storage. One provider batch commits or rolls back as a unit."""

import os
import sqlite3
from pathlib import Path

from .models import Metric, Snapshot

MIGRATIONS = Path(__file__).with_name("migrations")
SCHEMA = ("20261213_000001_initial", "20261214_000002_creatives", "20261214_000003_gameplay")


def data_home() -> Path:
    default = Path.home() / ".local" / "share" / "chartharbor"
    return Path(os.environ.get("CHARTHARBOR_HOME") or default).expanduser().resolve()


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if str(path) != ":memory:" and not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if not 0 <= version <= len(SCHEMA):
            raise ValueError("This database requires a newer release")
        for expected, name in enumerate(SCHEMA[version:], version + 1):
            migration = MIGRATIONS / f"{name}.up.sql"
            # Avoid executescript's implicit commit between the version check and DDL.
            pending = ""
            for line in migration.read_text(encoding="utf-8").splitlines(True):
                pending += line
                if sqlite3.complete_statement(pending):
                    conn.execute(pending)
                    pending = ""
            if pending.strip():
                raise RuntimeError("Incomplete migration")
            if conn.execute("PRAGMA user_version").fetchone()[0] != expected:
                raise RuntimeError("Unexpected migration version")
        conn.commit()
        return conn
    except Exception:
        conn.close()
        raise


def _listing(conn: sqlite3.Connection, store: str, app_id: str) -> int:
    key = store, app_id
    conn.execute("INSERT INTO listings(store, app_id) VALUES (?, ?) ON CONFLICT DO NOTHING", key)
    return conn.execute("SELECT id FROM listings WHERE store=? AND app_id=?", key).fetchone()[0]


def save_charts(conn: sqlite3.Connection, snapshots: list[Snapshot]) -> int:
    """Replace a complete chart atomically, retaining different sources and depths."""
    with conn:
        for chart in snapshots:
            chart.validate()
            scope = (
                chart.provider,
                chart.store,
                chart.country,
                chart.category,
                chart.depth,
                chart.day.isoformat(),
            )
            conn.execute(
                """INSERT INTO snapshots(provider,store,country,category,depth,day)
                   VALUES (?,?,?,?,?,?) ON CONFLICT DO UPDATE SET captured_at=CURRENT_TIMESTAMP""",
                scope,
            )
            snap_id = conn.execute(
                """SELECT id FROM snapshots WHERE provider=? AND store=? AND country=?
                   AND category=? AND depth=? AND day=?""",
                scope,
            ).fetchone()[0]
            conn.execute("DELETE FROM positions WHERE snapshot_id=?", (snap_id,))
            conn.executemany(
                """INSERT INTO positions(snapshot_id, listing_id, rank, name, publisher)
                   VALUES (?,?,?,?,?)""",
                (
                    (
                        snap_id,
                        _listing(conn, chart.store, item.app_id),
                        item.rank,
                        item.name,
                        item.publisher,
                    )
                    for item in chart.entries
                ),
            )
    return len(snapshots)


def save_metrics(conn: sqlite3.Connection, metrics: list[Metric]) -> int:
    with conn:
        return insert_metrics(conn, metrics)


def insert_metrics(conn: sqlite3.Connection, metrics: list[Metric]) -> int:
    """Insert metrics within the caller's transaction."""
    for metric in metrics:
        metric.validate()
        conn.execute(
            """INSERT INTO estimates(listing_id, provider, country, start_day, end_day,
                                        metric, value, unit)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT DO UPDATE SET value=excluded.value, captured_at=CURRENT_TIMESTAMP""",
            (
                _listing(conn, metric.store, metric.app_id),
                metric.provider,
                metric.country,
                metric.start.isoformat(),
                metric.end.isoformat(),
                metric.name,
                metric.value,
                metric.unit,
            ),
        )
    return len(metrics)
