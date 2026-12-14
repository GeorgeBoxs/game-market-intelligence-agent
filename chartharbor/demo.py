"""Deterministic fictional data in a separate database, independent of all accounts."""

from datetime import date, timedelta

from . import ad_db
from .creatives import Ad, AdBatch, Asset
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
    if conn.execute("SELECT 1 FROM ad_runs WHERE provider='demo'").fetchone():
        return
    ads = []
    for i, (game, title, kinds) in enumerate(
        (
            (6, "One crate left on the ice", ("video", "playable")),
            (6, "Can the last crate reach the ship?", ("video",)),
            (0, "Harvest before the eclipse", ("image",)),
            (8, "Pick the next island", ("video", "image")),
        )
    ):
        ads.append(
            Ad(
                "demo",
                f"sample-{i}",
                "CA",
                f"Example Studio {game % 4 + 1}",
                title,
                " + ".join(kinds),
                (("android", f"demo.{game}"),),
                tuple(Asset(kind, str(max(1, i)) * 64) for kind in kinds),
                first_seen=f"2026-03-0{i + 1}",
                last_seen="2026-03-08",
                impressions=[4100, 0, None, 1150][i],
                network="Example Network",
                cta="Play",
            )
        )
    ad_db.save(conn, "demo", "CA", "Fictional campaign sample", AdBatch(tuple(ads)))
    ref = conn.execute(
        "SELECT id FROM creatives WHERE provider='demo' AND ad_id='sample-0'"
    ).fetchone()[0]
    ad_db.review(
        conn,
        ref,
        "A crate starts to slide at 0:01",
        "Route a parcel across the ice",
        "Compare starting with the slide against starting with a route choice.",
    )
