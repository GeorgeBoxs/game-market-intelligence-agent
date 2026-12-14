"""Deterministic fictional data in a separate database, independent of all accounts."""

from datetime import date, timedelta

from . import ad_db, play_db, play_session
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
        _play(conn)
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
    _play(conn)


def _play(conn):
    row = conn.execute("""SELECT c.id,o.run_id FROM creatives c JOIN ad_observations o ON o.creative_id=c.id
        WHERE c.provider='demo' AND c.ad_id='sample-0' AND c.country='CA' ORDER BY o.id LIMIT 1""").fetchone()
    if (
        not row
        or conn.execute("SELECT 1 FROM play_sessions WHERE session_key='sample-route'").fetchone()
    ):
        return
    ref = play_db.create_plan(
        conn,
        "android",
        "demo.6",
        "CA",
        target="Choose a route and slide a crate across the ice.",
        creative_ref=row["id"],
        run_id=row["run_id"],
        surface="video",
        ad_at_ms=1000,
    )
    data = play_session.template(play_db.get_plan(conn, ref))
    data.update(
        session_key="sample-route",
        locale="en-CA",
        build="1.0",
        observed_at="2026-03-08T12:00:00Z",
        entry_state="fresh",
        entry_route="icon",
        observed_ms=180000,
        continuous_until_ms=180000,
        reviewed_until_ms=180000,
        end_reason="End of three-minute test",
    )
    data["events"] = [
        dict(elapsed_ms=17000, code="action", agency="shown", note="An animation routes a crate."),
        dict(elapsed_ms=42000, code="input", agency="guided", note="Swipe moves the crate."),
        dict(elapsed_ms=42000, code="action", agency="guided", note="Only the marked route works."),
        dict(
            elapsed_ms=74000,
            code="choice",
            agency="free",
            note="Chose the longer route.",
            alternative="Use the bridge.",
        ),
        dict(
            elapsed_ms=74000,
            code="action",
            agency="free",
            note="The crate slides along the selected path.",
        ),
        dict(
            elapsed_ms=105000,
            code="cycle",
            agency="free",
            cycle="delivery",
            note="Parcel delivered. New route opens.",
        ),
        dict(
            elapsed_ms=105000,
            code="source",
            agency="free",
            resource="stamps",
            before=2,
            after=5,
            note="Delivery reward.",
        ),
        dict(
            elapsed_ms=128000,
            code="repeat",
            agency="free",
            cycle="delivery",
            prompted=True,
            note="Selected the next parcel.",
        ),
    ]
    play_session.save(conn, data)
