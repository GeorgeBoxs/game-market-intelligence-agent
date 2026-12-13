"""AppBrain rolling estimates for a caller-selected watchlist."""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from chartharbor.http import get_json
from chartharbor.models import Metric, ProviderError

ENDPOINT = "https://api.appbrain.com/v2/info/getapp"


def estimates(token: str, store: str, ids: list[str]) -> list[Metric]:
    """Fetch one app per distinct ID. Missing download estimates stay missing."""
    if not token or any(c.isspace() for c in token) or store not in {"ios", "android"}:
        raise ProviderError("AppBrain requires a key and a supported store.")
    pattern = r"[0-9]{1,255}" if store == "ios" else r"[A-Za-z0-9][A-Za-z0-9_.]{0,254}"
    if not ids or not all(re.fullmatch(pattern, item) for item in ids):
        raise ProviderError("AppBrain requires individual store IDs.")
    end = datetime.now(UTC).date()
    start = end - timedelta(days=29)
    metrics = []
    for app_id in dict.fromkeys(ids):
        package = f"ios-{app_id}" if store == "ios" else app_id
        # AppBrain requires a query credential. Never propagate the request URL.
        query = urlencode({"apikey": token, "package": package})
        try:
            row = get_json(f"{ENDPOINT}?{query}")
        except ProviderError:
            raise ProviderError("AppBrain lookup failed. Check access and credits.") from None
        if not isinstance(row, dict) or row.get("package") != package:
            raise ProviderError("AppBrain returned a different or missing app ID.")
        value = row.get("estimatedRecentDownloads")
        if value is None:
            continue
        if type(value) is not int or value < 0:
            raise ProviderError("Invalid AppBrain download estimate.")
        metrics.append(
            Metric(
                "appbrain",
                store,
                app_id,
                "GLOBAL",
                start,
                end,
                "downloads",
                value,
                "count",
            )
        )
    return metrics
