"""AppstoreSpy chart history and calendar-month estimates."""

import calendar
import re
from datetime import date
from urllib.parse import urlencode

from chartharbor.http import get_json
from chartharbor.models import Entry, Metric, ProviderError, Snapshot

BASE = "https://api.appstorespy.com/v1"
STORES = {"ios": "ios", "android": "play"}
CATEGORIES = {
    "ios": {"games": "GAMES", "strategy": "GAMES_STRATEGY"},
    "android": {"games": "GAME", "strategy": "GAME_STRATEGY"},
}


def _request(token: str, store: str, endpoint: str, params: dict):
    if not token or any(c.isspace() for c in token) or store not in STORES:
        raise ProviderError("AppstoreSpy requires a key and a supported store.")
    url = f"{BASE}/{STORES[store]}/{endpoint}?{urlencode(params)}"
    return get_json(url, headers={"API-KEY": token})


def fetch(token: str, store: str, country: str, category: str, day: date, depth: int) -> Snapshot:
    """Fetch one top-free chart in a single request, without per-app lookups."""
    genre = CATEGORIES.get(store, {}).get(category)
    if not genre or not re.fullmatch(r"[A-Z]{2}", country) or not 1 <= depth <= 100:
        raise ProviderError("Invalid AppstoreSpy chart selection or depth.")
    scope = {
        "country": country,
        "category": genre,
        "collection": "Free" if store == "ios" else "topselling_free",
    }
    if store == "ios":
        scope["platform"] = "iPhone"
    params = dict(
        scope,
        date_start=day.isoformat(),
        date_end=day.isoformat(),
        rank_start=1,
        rank_end=depth,
        limit=depth,
    )
    result = _request(token, store, "rankings", params)
    entries = []
    try:
        rows = result["data"]
        if not isinstance(rows, list) or len(rows) != depth:
            raise ProviderError("AppstoreSpy returned an incomplete chart.")
        for row in rows:
            if row["date"] != day.isoformat() or any(row[k] != v for k, v in scope.items()):
                raise ProviderError("AppstoreSpy returned a different chart or date.")
            app_id = row["app"]
            if not isinstance(app_id, str) or not app_id.strip() or type(row["rank"]) is not int:
                raise ProviderError("Invalid AppstoreSpy app ID or rank.")
            # The rankings endpoint only includes identifiers and positions.
            entries.append(Entry(app_id, app_id, "", row["rank"]))
    except (KeyError, TypeError) as exc:
        raise ProviderError("Unexpected AppstoreSpy chart response.") from exc
    entries.sort(key=lambda entry: entry.rank)
    return Snapshot("appstorespy", store, country, category, day, depth, tuple(entries))


def estimates(token: str, store: str, ids: list[str], start: date, end: date) -> list[Metric]:
    """A single request covers up to 100 IDs and 12 calendar months."""
    pattern = r"[0-9]{1,255}" if store == "ios" else r"[A-Za-z0-9][A-Za-z0-9_.]{0,254}"
    if not 1 <= len(ids) <= 100 or not all(re.fullmatch(pattern, item) for item in ids):
        raise ProviderError("AppstoreSpy requires 1 to 100 individual store IDs.")
    if start > end or (end.year - start.year) * 12 + end.month - start.month >= 12:
        raise ProviderError("Select an ordered range spanning at most 12 calendar months.")
    rows = _request(
        token,
        store,
        "estimates",
        {
            "id": ",".join(dict.fromkeys(ids)),
            "start": start.isoformat(),
            "end": end.isoformat(),
        },
    )
    if not isinstance(rows, list):
        raise ProviderError("Expected an AppstoreSpy estimates array.")
    metrics = []
    seen = set()
    try:
        for row in rows:
            app_id = row["id"]
            first = date.fromisoformat(row["month"] + "-01")
            last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
            if app_id not in ids or last < start or first > end or (app_id, first) in seen:
                raise ProviderError("Unexpected or duplicate AppstoreSpy estimate.")
            seen.add((app_id, first))
            # This endpoint reports no currency, geography or ad revenue breakdown.
            for name, unit in (("downloads", "count"), ("revenue", "unknown")):
                value = row.get(name)
                if value is None:
                    continue
                if type(value) is not int or value < 0:
                    raise ProviderError("Invalid AppstoreSpy estimate.")
                metrics.append(
                    Metric(
                        "appstorespy",
                        store,
                        app_id,
                        "GLOBAL",
                        first,
                        last,
                        name,
                        value,
                        unit,
                    )
                )
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderError("Unexpected AppstoreSpy estimates response.") from exc
    return metrics
