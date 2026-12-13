"""ASOMobile top-free charts with reference lookup and bounded ticket polling."""

import re
import time
from datetime import UTC, datetime
from urllib.parse import urlencode

from chartharbor.http import get_json
from chartharbor.models import Entry, ProviderError, Snapshot

BASE = "https://app.asomobile.net/asomobile-public-api"
POLL_ATTEMPTS = 10


def _request(token: str, endpoint: str, **params) -> dict:
    url = f"{BASE}/{endpoint}?{urlencode(params)}"
    response = get_json(url, headers={"Authorization": f"Bearer {token}"})
    if not isinstance(response, dict) or response.get("code") not in (200, 201, 202):
        raise ProviderError("ASOMobile did not accept the request.")
    return response


def _category_id(token: str, platform: str, category: str) -> str:
    response = _request(token, "reference/categories", platform=platform)
    if response["code"] != 200 or not isinstance(response.get("data"), list):
        raise ProviderError("ASOMobile returned an invalid category list.")
    matches = [
        row["category_id"]
        for row in response["data"]
        if isinstance(row, dict)
        and str(row.get("name")).strip().lower() == category
        and row.get("category_id")
    ]
    if len(matches) != 1:
        raise ProviderError("ASOMobile could not resolve the category uniquely.")
    return str(matches[0])


def _result(token: str, params: dict) -> list:
    # Create a single report. Reissuing the first request can spend extra credits.
    report = _request(token, "top-charts", **params)
    if report["code"] != 200:
        ticket = report["data"]["ticket_id"]
        if not isinstance(ticket, (str, int)) or not ticket:
            raise ProviderError("Invalid ASOMobile ticket.")
        for _ in range(POLL_ATTEMPTS):
            time.sleep(2)
            report = _request(token, "top-charts/result", ticket_id=ticket)
            if report["code"] == 200:
                break
        else:
            raise ProviderError("ASOMobile report is still pending. No new report requested.")
    return report["data"]["apps"]


def fetch(token: str, store: str, country: str, category: str, depth: int) -> Snapshot:
    """Resolve the provider's category ID and record today's UTC observation."""
    if not token or any(c.isspace() for c in token) or store not in {"ios", "android"}:
        raise ProviderError("ASOMobile requires a key and a supported store.")
    if category not in {"games", "strategy"} or not re.fullmatch(r"[A-Z]{2}", country):
        raise ProviderError("Invalid ASOMobile category or country.")
    if not 1 <= depth <= 100:
        raise ProviderError("Chart depth must be between 1 and 100.")
    params = {
        "platform": store.upper(),
        "country": country,
        "category_id": _category_id(token, store.upper(), category),
        "chart": "FREE",
        "count": depth,
    }
    if store == "ios":
        params["ios_device"] = "IPHONE"
    entries = []
    try:
        rows = _result(token, params)
        if not isinstance(rows, list) or len(rows) != depth:
            raise ProviderError("ASOMobile returned an incomplete chart.")
        for row in rows:
            app = row["app"]
            app_id = app["app_id"]
            rank = row["rank"]["value"]
            if not isinstance(app_id, str) or not app_id.strip() or type(rank) is not int:
                raise ProviderError("Invalid ASOMobile app ID or rank.")
            publisher = (app.get("publisher") or {}).get("name") or ""
            entries.append(Entry(app_id, app["title"].strip(), publisher.strip(), rank))
    except (AttributeError, KeyError, TypeError) as exc:
        raise ProviderError("Unexpected ASOMobile response.") from exc
    entries.sort(key=lambda entry: entry.rank)
    day = datetime.now(UTC).date()
    return Snapshot("asomobile", store, country, category, day, depth, tuple(entries))
