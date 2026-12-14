"""One metered page from AppMagic Ad Intelligence, without media downloads."""

import base64
import os
from datetime import date
from urllib.parse import urlencode

from chartharbor.creatives import Ad, AdBatch, asset_from_url, validate_listing
from chartharbor.http import get_json
from chartharbor.models import ProviderError

ENDPOINT = "https://api.appmagic.rocks/v1/adint/application-ads"
# Country codes supported by this endpoint, excluding aggregate regions.
COUNTRIES = frozenset(
    "US GB AU CA DE FR NL CH SE PL BE NO AT DK IE RU NG ZA BR MX AR IT ES CO JP CN HK KR IN ID "
    "TW TH MY SG PH TR SA IR AE EG IL VN NZ FI PK CL PT PE KW EC UA RO DZ HU DO BY AZ KZ CZ LB "
    "GR BD BH GE IQ JO KH MA MM MO OM QA UY UZ".split()
)


def validate(
    store: str, app_id: str, country: str, start: str, end: str, *, limit: int = 50
) -> None:
    """Validate the request before reading credentials or using quota."""
    if country not in COUNTRIES or type(limit) is not int or not 1 <= limit <= 100:
        raise ProviderError("Select an AppMagic ad market and a limit of 1 to 100 creatives.")
    try:
        validate_listing(store, app_id, metered=True)
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if first.isoformat() != start or last.isoformat() != end:
            raise ValueError
    except (TypeError, ValueError):
        raise ProviderError("Choose a valid store ID and YYYY-MM-DD dates for AppMagic.") from None
    if first < date(2015, 1, 1) or first > last:
        raise ProviderError("Select an ordered AppMagic interval from 2015 onward.")


def _ad(row: dict, store: str, app_id: str, country: str) -> Ad:
    # AppMagic returns separate iPhone and iPad identifiers for the iOS platform.
    stores = {2, 3} if store == "ios" else {1}
    if (
        row["storeApplicationId"] != app_id
        or type(row["store"]) is not int
        or row["store"] not in stores
    ):
        raise ProviderError("AppMagic returned an unexpected app or platform.")
    if (
        not isinstance(row["type"], list)
        or not all(isinstance(item, str) for item in row["type"])
        or type(row["score"]) is not int
        or row["score"] < 0
        or type(row["isPlayable"]) is not bool
    ):
        raise ProviderError("Invalid AppMagic creative metadata.")

    html_kind = "playable" if row["isPlayable"] or "playable" in row["type"] else "html"
    fields = [("video", "videoUrl"), ("image", "endImageUrl"), (html_kind, "htmlUrl")]
    assets = tuple(
        asset
        for kind, field in fields
        if row.get(field) and (asset := asset_from_url(kind, row[field]))
    )
    active = row.get("active")
    ad = Ad(
        provider="appmagic",
        ad_id=row["id"],
        country=country,
        advertiser="",
        title="",
        format="+".join(row["type"]) or "unknown",
        listings=((store, app_id),),
        assets=assets,
        first_seen=row["createdDate"],
        last_seen=row.get("lastSeenDate") or None,
        status="active" if active is True else "inactive" if active is False else "",
        # A vendor impression score is distinct from a platform impression count.
        score=row["score"],
    )
    ad.validate("appmagic", country)
    return ad


def collect(
    store: str, app_id: str, country: str, start: str, end: str, *, limit: int = 50
) -> AdBatch:
    validate(store, app_id, country, start, end, limit=limit)
    login, password = os.getenv("APPMAGIC_LOGIN", ""), os.getenv("APPMAGIC_PASSWORD", "")
    if not login.strip() or ":" in login or not password:
        raise ProviderError("AppMagic requires APPMAGIC_LOGIN and APPMAGIC_PASSWORD.")
    basic = base64.b64encode(f"{login}:{password}".encode()).decode("ascii")
    query = urlencode(
        {
            "appIds": app_id,
            "platform": store,
            "country": country,
            "dateFrom": start,
            "dateTo": end,
            "loadLastSeen": "true",
            "sort": "createdDate",
            "aggregation": "day",
            "count": limit,
            "offset": 0,
        }
    )
    headers = {"Authorization": f"Basic {basic}", "Accept": "application/json"}
    rows = get_json(f"{ENDPOINT}?{query}", headers=headers)
    if not isinstance(rows, list):
        raise ProviderError("Expected an AppMagic creative array.")
    try:
        ads = tuple(_ad(row, store, app_id, country) for row in rows[:limit])
        if any(
            secret in text
            for secret in (password, basic)
            for ad in ads
            for text in (ad.ad_id, ad.format)
        ):
            raise ValueError
    except (KeyError, AttributeError, ValueError, TypeError, OverflowError):
        raise ProviderError("Unexpected AppMagic creative response.") from None
    # No total count is provided. A full page may be truncated.
    return AdBatch(ads, has_more=len(rows) >= limit)
