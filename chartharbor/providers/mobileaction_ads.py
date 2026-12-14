"""MobileAction Get Creatives. One request costs 200 credits at the published rate."""

import os
import re
from datetime import date, datetime
from urllib.parse import urlencode

from chartharbor.creatives import Ad, AdBatch, asset_from_url, validate_listing
from chartharbor.http import get_json
from chartharbor.models import ProviderError

ENDPOINT = "https://api.mobileaction.co/ad-intelligence/get-creatives-by-track-id"


def validate(
    store: str, app_id: str, country: str, start: str, end: str, *, limit: int = 50
) -> None:
    """Validate the request before reading credentials or using quota."""
    if not re.fullmatch(r"[A-Z]{2}", country) or country == "WW":
        raise ProviderError("Choose a two-letter country code for MobileAction.")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ProviderError("MobileAction accepts 1 to 50 creatives per page.")
    try:
        validate_listing(store, app_id, metered=True)
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if first.isoformat() != start or last.isoformat() != end:
            raise ValueError
    except (TypeError, ValueError):
        raise ProviderError(
            "Choose a valid store ID and YYYY-MM-DD dates for MobileAction."
        ) from None
    if not 0 <= (last - first).days < 30:
        raise ProviderError("Choose an ordered MobileAction interval of at most 30 days.")


def _day(value: str | None) -> str | None:
    return datetime.fromisoformat(value).date().isoformat() if value else None


def _ad(row: dict, store: str, app_id: str, country: str, start: str, end: str) -> Ad:
    markets = row["countryCode"]
    if isinstance(markets, str):
        markets = [markets]
    if str(row["trackId"]) != app_id or not isinstance(markets, list) or country not in markets:
        raise ProviderError("MobileAction returned an unexpected app or market.")
    first, last = _day(row.get("firstSeenDate")), _day(row.get("lastSeenDate"))
    if (first and first > end) or (last and last < start):
        raise ProviderError("MobileAction returned a creative outside the requested interval.")

    tags = row.get("tagType") or ""
    kind = next((k for k in ("playable", "video", "image", "html") if k in tags.lower()), "unknown")
    asset = asset_from_url(kind, row.get("mediaUrl") or row.get("mediaOriginalUrl"))
    networks = dict.fromkeys(n["title"] for n in row.get("network") or [])
    media_id = row["mediaId"]
    if type(media_id) not in (str, int):
        raise ProviderError("Missing MobileAction media ID.")
    ad = Ad(
        provider="mobileaction",
        ad_id=str(media_id),
        country=country,
        advertiser="",
        title=row.get("title") or row.get("fullName") or "",
        format=tags or "unknown",
        listings=((store, app_id),),
        assets=(asset,) if asset else (),
        first_seen=first,
        last_seen=last,
        cta=row.get("action") or "",
        network=", ".join(networks),
        # The API's fractional "impression" field has no documented unit.
    )
    ad.validate("mobileaction", country)
    return ad


def collect(
    store: str, app_id: str, country: str, start: str, end: str, *, limit: int = 50
) -> AdBatch:
    validate(store, app_id, country, start, end, limit=limit)
    token = os.getenv("MOBILEACTION_TOKEN", "")
    if not token or any(c.isspace() for c in token):
        raise ProviderError("MobileAction requires MOBILEACTION_TOKEN.")
    query = urlencode(
        {
            "trackId": app_id,
            "countryCode": country,
            "startDate": start,
            "endDate": end,
            "page": 1,
            "size": limit,
            "token": token,
        }
    )
    try:
        result = get_json(f"{ENDPOINT}?{query}")
    except ProviderError:
        # The vendor embeds the credential in the query. Never forward the URL.
        raise ProviderError("MobileAction lookup failed. Check access and credits.") from None
    try:
        rows = result["data"]
        if result.get("success") is False or not isinstance(rows, list):
            raise ProviderError("Expected a MobileAction creative array.")
        ads = tuple(_ad(row, store, app_id, country, start, end) for row in rows[:limit])
        if any(
            token in text
            for ad in ads
            for text in (ad.title, ad.network, ad.cta, ad.format, ad.ad_id)
        ):
            raise ValueError
        more = len(rows) > limit
        if "total" in result:
            more = more or result["total"] > len(ads)
        elif "totalPages" in result:
            more = more or result["totalPages"] > 1
        else:
            more = more or len(rows) == limit
    except (KeyError, AttributeError, ValueError, TypeError):
        raise ProviderError("Unexpected MobileAction creative response.") from None
    return AdBatch(ads, has_more=more)
