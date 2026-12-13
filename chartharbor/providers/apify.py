"""Google Play charts via the opt-in Apify Game Charts Tracker actor."""

import re
from datetime import date
from urllib.parse import urlencode

from chartharbor.http import get_json
from chartharbor.models import Entry, ProviderError, Snapshot

ENDPOINT = (
    "https://api.apify.com/v2/actors/edgar-sargsyan~google-play-game-charts-tracker/"
    "run-sync-get-dataset-items"
)
CATEGORIES = {"games": "GAME", "strategy": "GAME_STRATEGY"}


def fetch(token: str, country: str, category: str, depth: int) -> Snapshot:
    """Run a single bounded, billable job. A timeout does not imply cancellation."""
    if not token.strip() or any(c.isspace() for c in token):
        raise ProviderError("Apify requires a valid API token.")
    if category not in CATEGORIES or not re.fullmatch(r"[A-Z]{2}", country):
        raise ProviderError("Apify requires an uppercase country code and a supported genre.")
    if type(depth) is not int or not 1 <= depth <= 100:
        raise ProviderError("Apify chart depth must be between 1 and 100.")

    genre = CATEGORIES[category]
    query = urlencode({"maxItems": depth, "maxTotalChargeUsd": "0.10", "format": "json"})
    items = get_json(
        f"{ENDPOINT}?{query}",
        headers={"Authorization": f"Bearer {token}"},
        data={
            "countries": [country.lower()],
            "categories": [genre],
            "charts": ["TOP_FREE"],
            "maxRank": depth,
            "includeDetails": False,
            "reviewsPerGame": 0,
            "trackChanges": False,
            "includeDropped": False,
        },
        timeout=310,
    )
    if not isinstance(items, list) or len(items) != depth:
        raise ProviderError("Apify returned an unexpected number of chart rows.")

    entries = []
    days = set()
    try:
        for item in items:
            if (
                item["type"] != "chart"
                or item["country"].upper() != country
                or item["category"] != genre
                or item["chart"] != "TOP_FREE"
            ):
                raise ProviderError("Apify returned a row from a different chart.")
            days.add(date.fromisoformat(item["chartDate"]))
            app_id = item["appId"].strip()
            name = item["title"].strip()
            publisher = (item.get("developer") or "").strip()
            rank = item["rank"]
            if not app_id or not name or type(rank) is not int:
                raise ProviderError("Invalid app or position in Apify data.")
            entries.append(Entry(app_id, name, publisher, rank))
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ProviderError("Could not read the Apify chart.") from exc

    entries.sort(key=lambda entry: entry.rank)
    if len(days) != 1:
        raise ProviderError("Apify mixed multiple dates.")
    snapshot = Snapshot("apify", "android", country, category, days.pop(), depth, tuple(entries))
    try:
        snapshot.validate()
    except ValueError as exc:
        raise ProviderError("Invalid Apify chart positions or app IDs.") from exc
    return snapshot
