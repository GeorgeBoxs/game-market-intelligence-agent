"""Creative Intelligence orchestration. Credentialed adapters receive one explicit call."""

import csv
import os
import re
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType

from . import ad_db, db
from .creatives import Ad, AdBatch, check_text
from .models import ProviderError
from .providers import apple_ads, appmagic_ads, meta_ads, mobileaction_ads, snap_ads, tiktok_ads


@dataclass(frozen=True)
class Source:
    adapter: ModuleType
    lookup: str
    limit: int
    credentials: tuple[str, ...] = ()
    cost: str = "Keyless"


SOURCES = {
    "apple": Source(apple_ads, "ios", 50),
    "snap": Source(snap_ads, "advertiser", 10),
    "meta": Source(meta_ads, "keyword", 20, ("META_ACCESS_TOKEN",), "Approved API access"),
    "tiktok": Source(tiktok_ads, "keyword", 10, ("TIKTOK_ACCESS_TOKEN",), "Approved API access"),
    "appmagic": Source(
        appmagic_ads, "listing", 50, ("APPMAGIC_LOGIN", "APPMAGIC_PASSWORD"), "Metered by contract"
    ),
    "mobileaction": Source(
        mobileaction_ads,
        "listing",
        50,
        ("MOBILEACTION_TOKEN",),
        "200 credits per request. Verify current terms.",
    ),
}


def register(sub, country_type, depth_type) -> None:
    root = sub.add_parser("ads", help="Collect and investigate creative evidence")
    actions = root.add_subparsers(dest="action", required=True)
    actions.add_parser("providers", help="Check access requirements without contacting providers")
    collect = actions.add_parser("collect", help="Query one ad library")
    choices = collect.add_subparsers(dest="provider", required=True)
    for name, cfg in SOURCES.items():
        p = choices.add_parser(name, allow_abbrev=False, help=cfg.cost)
        p.add_argument("--country", type=country_type, required=True)
        p.add_argument("--limit", type=depth_type, default=cfg.limit)
        if cfg.lookup == "listing":
            p.add_argument("--store", choices=("ios", "android"), required=True)
        if cfg.lookup in {"listing", "ios"}:
            p.add_argument("--app-id", required=True)
        else:
            p.add_argument("--" + cfg.lookup, required=True)
        if cfg.credentials:
            p.add_argument("--start", type=date.fromisoformat, required=True)
            p.add_argument("--end", type=date.fromisoformat, required=True)
            p.add_argument("--execute", action="store_true", help="Authorize one external request")
    for mode in ("google", "csv"):
        p = actions.add_parser("import-" + mode, help=f"Import a local {mode.upper()} sample")
        p.add_argument("file", type=Path)
        p.add_argument("--country", type=country_type, required=True)
        if mode == "google":
            p.add_argument("--advertiser-id", required=True)
            p.add_argument("--limit", type=depth_type, default=50)
        else:
            p.add_argument("--source", required=True, help="Short label for the export")
    p = actions.add_parser("list", help="Latest observation per ad and country")
    p.add_argument("--country", type=country_type)
    p.add_argument("--provider")
    p.add_argument("--store", choices=("ios", "android"))
    p.add_argument("--app-id")
    p.add_argument("--limit", type=int, default=50)
    actions.add_parser("runs", help="Check coverage, truncation and failures")
    p = actions.add_parser("history", help="View prior measurements for a local reference")
    p.add_argument("ref", type=int)
    p = actions.add_parser("review", help="Save or replace your three review fields")
    p.add_argument("ref", type=int)
    for field in ("hook", "mechanic", "hypothesis"):
        p.add_argument("--" + field, required=True)
    p = actions.add_parser(
        "analyze", help="Compare an authorized local MP4 or MOV without uploading"
    )
    p.add_argument("file", type=Path)
    p.add_argument("--ref", type=int, help="Optionally link this local clip to an ad")
    actions.add_parser("report", help="Write the offline creative report")


def _prepare(a) -> tuple[dict, str]:
    source = SOURCES[a.provider]
    params = {"country": a.country, "limit": a.limit}
    if source.lookup == "listing":
        params["store"] = a.store
    if source.lookup in {"listing", "ios"}:
        params["app_id"] = a.app_id
    else:
        params[source.lookup] = getattr(a, source.lookup).strip()
    if source.credentials:
        if a.end > datetime.now(UTC).date() or a.start > a.end:
            raise ValueError("Choose an ordered date range ending no later than today")
        params.update(start=a.start.isoformat(), end=a.end.isoformat())
        source.adapter.validate(**params)
    fields = [str(v) for k, v in params.items() if k not in ("country", "limit")]
    if a.provider == "apple":
        fields.append("LAST_90_DAYS")
    scope = " · ".join([*fields, f"limit {a.limit}"])
    check_text(scope)
    return params, scope


def _csv(path: Path, provider: str, country: str) -> AdBatch:
    required = {"ad_id", "advertiser", "title", "format"}
    optional = {"store", "app_id", "network", "cta", "first_seen", "last_seen"}
    if not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Use a local CSV export up to 4 MiB")
    ads = []
    try:
        with path.open(encoding="utf-8-sig", newline="") as fp:
            reader = csv.DictReader(fp)
            fields = reader.fieldnames or []
            if not required <= set(fields) <= required | optional or len(set(fields)) != len(
                fields
            ):
                raise ValueError("Unexpected CSV columns. Check the export template.")
            for row in reader:
                if None in row or None in row.values() or len(ads) >= 1000:
                    raise ValueError("Check CSV rows and the 1000-record limit")
                store, native = row.pop("store", ""), row.pop("app_id", "")
                listings = ((store, native),) if store or native else ()
                for k in ("first_seen", "last_seen"):
                    row[k] = row.get(k) or None
                ads.append(Ad(provider=provider, country=country, listings=listings, **row))
    except (csv.Error, UnicodeError):
        raise ValueError("Invalid UTF-8 CSV export") from None
    if not ads:
        raise ValueError("Empty import")
    return AdBatch(tuple(ads))


def run(a, path: Path) -> int:
    from .cli import _print, write_report

    if a.action == "providers":
        _print(
            {
                name: dict(
                    lookup=cfg.lookup,
                    required_env=cfg.credentials,
                    configured=all(os.environ.get(k) for k in cfg.credentials),
                    requires_execute=bool(cfg.credentials),
                    cost=cfg.cost,
                )
                for name, cfg in SOURCES.items()
            }
        )
        return 0
    if a.demo and a.action in {"collect", "import-google", "import-csv", "analyze"}:
        raise ValueError("Use the live workspace for collection, imports and media")
    if a.action == "collect":
        params, scope = _prepare(a)
        source = SOURCES[a.provider]
        if source.credentials:
            if not a.execute:
                print("Preview only. No requests sent. Add --execute to authorize one request.")
                _print(
                    dict(
                        provider=a.provider, scope=params, env=source.credentials, cost=source.cost
                    )
                )
                return 0
            missing = [k for k in source.credentials if not os.environ.get(k)]
            if missing:
                raise ValueError("Missing environment variables: " + ", ".join(missing))
    with closing(db.connect(path)) as conn:
        if a.action == "collect":
            try:
                batch = source.adapter.collect(**params)
                result = ad_db.save(conn, a.provider, a.country, scope, batch)
            except (ProviderError, ValueError):
                ad_db.save(conn, a.provider, a.country, scope, None)
                raise
            _print(result)
        elif a.action == "import-google":
            from .providers import google_ads

            batch = google_ads.read(a.file, a.advertiser_id, a.country, limit=a.limit)
            _print(
                ad_db.save(
                    conn,
                    "google",
                    a.country,
                    f"Local file · {a.advertiser_id} · limit {a.limit}",
                    batch,
                )
            )
        elif a.action == "import-csv":
            if not re.fullmatch("[a-z0-9_-]{1,32}", a.source):
                raise ValueError("Use a short lowercase source label")
            provider = "import-" + a.source
            _print(
                ad_db.save(
                    conn, provider, a.country, "Local CSV", _csv(a.file, provider, a.country)
                )
            )
        elif a.action == "list":
            _print(ad_db.library(conn, a.store, a.app_id, a.country, a.limit, a.provider))
        elif a.action == "runs":
            _print(ad_db.runs(conn))
        elif a.action == "history":
            _print(ad_db.history(conn, a.ref))
        elif a.action == "review":
            ad_db.review(conn, a.ref, a.hook, a.mechanic, a.hypothesis)
            _print(dict(reviewed=a.ref))
        elif a.action == "analyze":
            from .media import analyze

            if a.ref is not None:
                ad_db.require_ref(conn, a.ref)
            _print(ad_db.save_clip(conn, analyze(a.file), a.ref))
        elif a.action == "report":
            from .ad_report import render

            write_report(path.parent / "creative-report.html", render(conn))
    return 0
