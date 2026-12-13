"""Monthly top-free Games archives from https://pastcharts.com/data/."""

import csv
import gzip
import io
import re
import zlib
from collections import defaultdict
from datetime import date

from chartharbor.http import get_bytes
from chartharbor.models import Entry, ProviderError, Snapshot

STORES = {"ios": "app-store", "android": "google-play"}
FIELDS = {"date", "chart", "category", "rank", "app_id", "name", "developer"}
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024


def _read_month(
    payload: bytes, month: date, start: date, end: date, depth: int
) -> dict[date, list[Entry]]:
    # Bound expanded bytes independently of the HTTP download limit.
    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as archive:
        expanded = archive.read(MAX_ARCHIVE_BYTES + 1)
    if len(expanded) > MAX_ARCHIVE_BYTES:
        raise ProviderError("PastCharts archive exceeded the expanded size limit.")
    groups: dict[date, list[Entry]] = defaultdict(list)
    with io.TextIOWrapper(io.BytesIO(expanded), encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream, strict=True)
        if not FIELDS.issubset(rows.fieldnames or ()):
            raise ProviderError("PastCharts archive is missing required columns.")
        for row in rows:
            if row["chart"] != "free" or row["category"] != "Games":
                continue
            day = date.fromisoformat(row["date"])
            if day.replace(day=1) != month:
                raise ProviderError("PastCharts returned a different month.")
            if not start <= day <= end:
                continue
            rank = int(row["rank"])
            if rank > depth:
                continue
            app_id, name = row["app_id"].strip(), row["name"].strip()
            if rank < 1 or not app_id or not name:
                raise ProviderError("PastCharts returned an invalid chart row.")
            groups[day].append(Entry(app_id, name, row["developer"].strip(), rank))
    return groups


def fetch(store: str, country: str, start: date, end: date, depth: int) -> list[Snapshot]:
    """Read each requested month once. Missing days never become empty charts."""
    if store not in STORES or not re.fullmatch(r"[A-Z]{2}", country):
        raise ProviderError("PastCharts requires a supported store and uppercase country code.")
    if start > end or not 1 <= depth <= 100:
        raise ProviderError("PastCharts requires an ordered date range and depth 1 to 100.")
    month = start.replace(day=1)
    snapshots = []
    while True:
        url = (
            f"https://pastcharts.com/data/charts/{STORES[store]}/"
            f"{country.lower()}/{month:%Y-%m}.csv.gz"
        )
        payload = get_bytes(url)
        try:
            groups = _read_month(payload, month, start, end, depth)
        except (OSError, EOFError, zlib.error, csv.Error, AttributeError, TypeError, ValueError):
            raise ProviderError(f"Could not read PastCharts archive for {month:%Y-%m}.") from None
        for day, entries in sorted(groups.items()):
            ordered = tuple(sorted(entries, key=lambda row: row.rank))
            snapshots.append(Snapshot("pastcharts", store, country, "games", day, depth, ordered))
        if month == end.replace(day=1):
            return snapshots
        month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
