"""Local command line. Credentialed requests always require an explicit --execute."""

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from . import __version__, ad_cli, analysis, db, demo, pipeline, play_cli, play_db
from .models import ProviderError

STORES = ("ios", "android")


def _country(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z]{2}", value):
        raise argparse.ArgumentTypeError("Use a two-letter country code")
    return value.upper()


def _depth(value: str) -> int:
    result = int(value)
    if not 1 <= result <= 100:
        raise argparse.ArgumentTypeError("Depth must be between 1 and 100")
    return result


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="chartharbor", description=__doc__)
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("--demo", action="store_true", help="Read the isolated demo database")
    sub = root.add_subparsers(dest="command", required=True)
    ad_cli.register(sub, _country, _depth)
    play_cli.register(sub, _country, _depth)
    sub.add_parser("demo", help="Create a fictional database and offline HTML report")
    sub.add_parser("providers", help="Show available integrations and credential status")
    sub.add_parser("charts", help="List chart coverage as JSON")
    sub.add_parser("brief", help="Find up to five weekly movers as JSON")
    shortlist = sub.add_parser("shortlist", help="Identify sustained gains across markets")
    shortlist.add_argument("--end", type=date.fromisoformat, required=True)
    shortlist.add_argument("--days", type=int, default=7)
    shortlist.add_argument("--min-gain", type=int, default=5)
    shortlist.add_argument("--markets", type=int, default=2)
    sub.add_parser("mcp", help="Start read-only MCP tools on stdio")
    profile = sub.add_parser("profile", help="Inspect a game's ranks and estimates")
    profile.add_argument("store", choices=STORES)
    profile.add_argument("app_id")
    report = sub.add_parser("report", help="Write an offline HTML report to the data folder")
    report.add_argument("--days", type=int, default=7, help="Lookback in calendar days")
    scout = sub.add_parser("scout", help="Run the keyless pipeline and write a report")
    scout.add_argument("--country", action="append", type=_country, help="Repeat for more markets")
    scout.add_argument("--depth", type=_depth, default=100)
    for name in ("collect", "enrich"):
        capability = "charts" if name == "collect" else "estimates"
        p = sub.add_parser(name, help=f"Fetch {capability} from one provider", allow_abbrev=False)
        p.add_argument(
            "provider", choices=[k for k, v in pipeline.SOURCES.items() if getattr(v, capability)]
        )
        p.add_argument("--store", choices=STORES, required=True)
        p.add_argument("--country", type=str.upper, help="Two-letter market where applicable")
        p.add_argument("--start", type=date.fromisoformat, help="First day, YYYY-MM-DD")
        p.add_argument("--end", type=date.fromisoformat, help="Last day, YYYY-MM-DD")
        p.add_argument("--execute", action="store_true", help="Authorize this metered request")
        if name == "collect":
            p.add_argument("--category", choices=("games", "strategy"), default="games")
            p.add_argument("--depth", type=_depth, default=100)
        else:
            p.add_argument("ids", nargs="+", help="Native IDs or Appfigures productID=nativeID")
    return root


def _print(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=True))


def _plan(a) -> dict:
    today = datetime.now(UTC).date()
    if a.start and not a.end:
        raise ValueError("Provide --end with --start")
    start = a.start or a.end or today
    end = a.end or today
    if start > end or end > today or (end - start).days > 365:
        raise ValueError("Select an ordered, nonfuture period of up to 366 days")
    if a.country and not re.fullmatch("[A-Z]{2}|GLOBAL", a.country):
        raise ValueError("Invalid country")
    scope = dict(provider=a.provider, store=a.store, country=a.country, start=start, end=end)
    if a.command == "collect":
        if not a.country or a.country == "GLOBAL":
            raise ValueError("Select a country with --country")
        if a.provider in {"apple", "asomobile", "apify"} and a.end:
            raise ValueError("This provider only supports the live chart")
        if a.provider == "apple" and a.store != "ios":
            raise ValueError("Apple requires --store ios")
        if a.provider == "apify" and a.store != "android":
            raise ValueError("Apify requires --store android")
        if a.provider == "pastcharts" and a.category != "games":
            raise ValueError("PastCharts only supports the games chart")
        if a.provider == "appstorespy" and start != end:
            raise ValueError("Request a single chart day using --end")
        return dict(**scope, category=a.category, depth=a.depth)
    if a.provider == "appbrain" and a.end:
        raise ValueError("AppBrain only supports the latest 30 days")
    if a.provider in {"appbrain", "appstorespy"}:
        if a.country not in {None, "GLOBAL"}:
            raise ValueError("These estimates are global. Omit --country.")
        scope["country"] = "GLOBAL"
    elif not a.country or (a.country == "GLOBAL" and a.provider != "appmagic"):
        raise ValueError("Choose a supported market with --country")
    products = {}
    if a.provider == "appfigures":
        for raw in a.ids:
            product, _, native = raw.partition("=")
            if not product.isdigit() or not native or product in products:
                raise ValueError("Appfigures requires distinct productID=nativeID pairs")
            products[product] = native
    ids = list(dict.fromkeys(products.values() if products else a.ids))
    pattern = r"[0-9]{1,255}" if a.store == "ios" else r"[a-zA-Z0-9][a-zA-Z0-9._]{0,254}"
    if len(ids) > (5 if a.provider == "apptweak" else 100) or not all(
        re.fullmatch(pattern, item) for item in ids
    ):
        raise ValueError("Check store IDs and provider batch size")
    return dict(**scope, ids=ids, products=products)


def _report(conn, folder: Path, days: int) -> None:
    from .report import render

    if not 1 <= days <= 365:
        raise ValueError("Use a lookback of 1 to 365 days")
    write_report(folder / "report.html", render(conn, days))


def write_report(dest: Path, content: str) -> None:
    f = tempfile.NamedTemporaryFile(mode="wb", dir=dest.parent, delete=False)
    try:
        with f:
            f.write(content.encode("utf-8"))
        os.replace(f.name, dest)
    finally:
        Path(f.name).unlink(missing_ok=True)
    print(dest)


def _scout(conn, folder: Path, countries: list[str], depth: int) -> int:
    end = datetime.now(UTC).date() - timedelta(days=1)
    failed = False
    for country in dict.fromkeys(countries):
        for provider, store, category in (
            ("apple", "ios", "games"),
            ("apple", "ios", "strategy"),
            ("pastcharts", "ios", "games"),
            ("pastcharts", "android", "games"),
        ):
            label = f"{provider} {store} {country} {category}"
            try:
                charts = pipeline.collect(
                    provider, store, country, category, depth, end - timedelta(days=7), end
                )
                if not charts:
                    raise ProviderError("No complete charts available")
                total = db.save_charts(conn, charts)
                expected = 8 if provider == "pastcharts" else 1
                print(f"{label} · {total}/{expected} requested daily snapshots saved")
            except (ProviderError, ValueError) as exc:
                failed = True
                print(f"{label} · {exc}", file=sys.stderr)
    _report(conn, folder, 7)
    return 1 if failed else 0


def run(a) -> int:
    if a.command == "providers":
        _print(
            {
                name: {
                    "charts": cfg.charts,
                    "estimates": cfg.estimates,
                    "requires_execute": bool(cfg.credentials),
                    "required_env": cfg.credentials,
                    "configured": all(os.getenv(k) for k in cfg.credentials),
                }
                for name, cfg in pipeline.SOURCES.items()
            }
        )
        return 0
    if a.demo and a.command in {"collect", "enrich", "scout"}:
        raise ValueError("Use the live workspace for collection and enrichment")
    folder = db.data_home() / ("demo" if a.demo or a.command == "demo" else "live")
    path = folder / "market.sqlite3"
    if a.command == "ads":
        return ad_cli.run(a, path)
    if a.command == "play":
        return play_cli.run(a, path)
    if a.command == "mcp":
        from .mcp_server import serve

        if not path.is_file():
            raise ValueError("Collect data or run demo before starting MCP")
        serve(path)
        return 0
    if a.command in {"collect", "enrich"}:
        plan = _plan(a)
        src = pipeline.SOURCES[a.provider]
        if src.credentials and not a.execute:
            print("Preview only. No requests sent. Add --execute to use provider credits.")
            _print(
                {
                    "env": src.credentials,
                    "scope": {k: str(v) if isinstance(v, date) else v for k, v in plan.items()},
                }
            )
            return 0
    with closing(db.connect(path)) as conn:
        if a.command == "demo":
            demo.seed(conn)
            _report(conn, folder, 7)
        elif a.command == "collect":
            batch = pipeline.collect(**plan)
            if not batch:
                raise ProviderError("No matching snapshots in the requested period")
            total = db.save_charts(conn, batch)
            print(f"Saved {total} complete snapshots through {max(s.day for s in batch)}")
        elif a.command == "enrich" and a.provider == "appbrain":
            result = play_db.appbrain(conn, a.store, plan["ids"])
            print(
                f"Saved {result['estimates']} estimates and {len(result['inventories'])} SDK inventories"
            )
        elif a.command == "enrich":
            print(f"Saved {db.save_metrics(conn, pipeline.enrich(**plan))} estimates")
        elif a.command == "scout":
            return _scout(conn, folder, a.country or ["US"], a.depth)
        elif a.command == "charts":
            _print(analysis.charts(conn))
        elif a.command == "brief":
            _print(analysis.brief(conn))
        elif a.command == "shortlist":
            _print(analysis.shortlist(conn, a.end, a.days, a.min_gain, a.markets))
        elif a.command == "profile":
            _print(analysis.profile(conn, a.store, a.app_id))
        elif a.command == "report":
            _report(conn, folder, a.days)
    return 0


def main(argv=None) -> int:
    try:
        return run(parser().parse_args(argv))
    except (ValueError, ProviderError, sqlite3.Error, OSError, OverflowError) as exc:
        print(f"ChartHarbor: {exc}", file=sys.stderr)
        return 1
