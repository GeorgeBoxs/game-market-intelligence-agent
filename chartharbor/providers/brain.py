"""AppBrain rolling estimates and reported library identifiers in one lookup."""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from chartharbor.http import get_json
from chartharbor.models import Metric, ProviderError

ENDPOINT = "https://api.appbrain.com/v2/info/getapp"
MAX_LIBRARIES = 256
_LIBRARY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+()-]*(?: [A-Za-z0-9_.+()-]+){0,5}")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")


def _inventory(row: dict, store: str, app_id: str, token: str) -> dict:
    """Coverage describes the provider list only, never actual SDK activation."""
    version = row.get("versionString")
    if not isinstance(version, str) or not _VERSION.fullmatch(version) or token in version:
        version = None
    labels = set()
    libraries = row.get("libraries")
    coverage = "unknown"
    if isinstance(libraries, list):
        coverage = "complete" if len(libraries) <= MAX_LIBRARIES else "partial"
        # Keep bounded provider identifiers. No implicit library-directory requests.
        for value in libraries[:MAX_LIBRARIES]:
            if (
                isinstance(value, str)
                and len(value) <= 96
                and _LIBRARY.fullmatch(value)
                and token not in value
            ):
                labels.add(value)
            else:
                coverage = "partial"
    return {
        "store": store,
        "app_id": app_id,
        "version": version,
        "sdks": sorted(labels),
        "coverage": coverage,
    }


def estimates(token: str, store: str, ids: list[str]) -> list[Metric]:
    """Compatibility entry point for callers that only need downloads."""
    return lookup(token, store, ids)[0]


def lookup(token: str, store: str, ids: list[str]) -> tuple[list[Metric], list[dict]]:
    """Fetch one app per distinct ID. A missing estimate still yields an inventory."""
    if (
        not isinstance(token, str)
        or not token
        or not token.isprintable()
        or any(c.isspace() for c in token)
        or store not in {"ios", "android"}
    ):
        raise ProviderError("AppBrain requires a key and a supported store.")
    pattern = r"[0-9]{1,255}" if store == "ios" else r"[A-Za-z0-9][A-Za-z0-9_.]{0,254}"
    if (
        not ids
        or not isinstance(ids, list)
        or not all(isinstance(item, str) and re.fullmatch(pattern, item) for item in ids)
    ):
        raise ProviderError("AppBrain requires individual store IDs.")
    end = datetime.now(UTC).date()
    start = end - timedelta(days=29)
    metrics = []
    inventories = []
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
        inventories.append(_inventory(row, store, app_id, token))
        value = row.get("estimatedRecentDownloads")
        if value is None:
            continue
        if type(value) is not int or not 0 <= value < 2**63:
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
    return metrics, inventories
