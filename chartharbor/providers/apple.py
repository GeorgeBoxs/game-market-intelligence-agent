"""Current iPhone top-free game charts from Apple's public RSS feed."""

import json
import re
from datetime import UTC, datetime

from chartharbor.http import get_bytes
from chartharbor.models import Entry, ProviderError, Snapshot

GENRES = {"games": 6014, "strategy": 7017}


def fetch(country: str, category: str, depth: int) -> Snapshot:
    """Keep the feed's own update date so a stale response cannot create a new day."""
    if category not in GENRES or not re.fullmatch(r"[A-Z]{2}", country):
        raise ProviderError("Apple requires an uppercase country code and a supported genre.")
    if not 1 <= depth <= 100:
        raise ProviderError("Apple chart depth must be between 1 and 100.")
    url = (
        f"https://itunes.apple.com/{country.lower()}/rss/topfreeapplications/"
        f"limit=100/genre={GENRES[category]}/json"
    )
    payload = get_bytes(url)
    try:
        feed = json.loads(payload)["feed"]
        if feed["id"]["label"] != url:
            raise ProviderError("Apple returned a different storefront or chart.")
        updated = datetime.fromisoformat(feed["updated"]["label"])
        if updated.tzinfo is None:
            raise ProviderError("Apple feed timestamp has no time zone.")
        day = updated.astimezone(UTC).date()
        items = feed["entry"]
        if not isinstance(items, list) or len(items) < depth:
            raise ProviderError("Apple returned an incomplete chart.")
        entries = []
        for rank, item in enumerate(items[:depth], 1):
            app_id = item["id"]["attributes"]["im:id"]
            name = item["im:name"]["label"].strip()
            publisher = item.get("im:artist", {}).get("label", "").strip()
            if not re.fullmatch(r"[0-9]+", app_id) or not name:
                raise ProviderError("Apple returned an invalid game ID or name.")
            entries.append(Entry(app_id, name, publisher, rank))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise ProviderError("Could not read the Apple chart feed.") from None
    return Snapshot("apple", "ios", country, category, day, depth, tuple(entries))
