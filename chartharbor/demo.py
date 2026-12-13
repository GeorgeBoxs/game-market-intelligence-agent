"""Deterministic fictional data in a separate database, independent of all accounts."""

from datetime import date, timedelta

from .db import save_charts, save_metrics
from .models import Entry, Metric, Snapshot

TITLES = [
    "Orbit Orchard",
    "Ember Tram",
    "Pocket Reef",
    "Glassbound",
    "Rooftop Rally",
    "Kite Arcade",
    "Polar Parcels",
    "Meadow Tactics",
    "Drift Atlas",
]


def seed(conn) -> None:
    end = date(2026, 3, 8)
    snapshots = []
    for country in ("GB", "CA"):
        for offset in range(8):
            order = list(range(8))
            order.remove(6)
            order.insert(max(0, 6 - offset + (country == "CA")), 6)
            if offset >= 5:
                order[-1] = 8
            entries = tuple(
                Entry(f"demo.{i}", TITLES[i], f"Example Studio {i % 4 + 1}", pos)
                for pos, i in enumerate(order, 1)
            )
            snapshots.append(
                Snapshot(
                    "demo",
                    "android",
                    country,
                    "games",
                    end - timedelta(days=7 - offset),
                    8,
                    entries,
                )
            )
    save_charts(conn, snapshots)
    save_metrics(
        conn,
        [
            Metric("demo", "android", "demo.6", "GB", end, end, "downloads", 4200, "count"),
            Metric("demo", "android", "demo.6", "GB", end, end, "revenue", 830, "USD"),
        ],
    )
