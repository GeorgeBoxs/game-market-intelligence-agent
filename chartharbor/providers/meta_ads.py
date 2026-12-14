"""One authenticated page of Meta Ad Library keyword matches for an EU market."""

import json
import os
import re
from datetime import date
from urllib.parse import urlencode

from chartharbor.creatives import EU_COUNTRIES, Ad, AdBatch, check_text
from chartharbor.http import get_json
from chartharbor.models import ProviderError

ENDPOINT = "https://graph.facebook.com/v27.0/ads_archive"
# Exclude ad_snapshot_url. The provider can embed the user's token in that URL.
FIELDS = (
    "id,page_name,ad_creative_link_titles,ad_creative_bodies,ad_delivery_start_time,"
    "ad_delivery_stop_time,publisher_platforms,eu_total_reach"
)


def validate(keyword: str, country: str, start: str, end: str, *, limit: int = 20) -> None:
    """Validate a request without reading a credential or opening a connection."""
    if country not in EU_COUNTRIES:
        raise ProviderError("Meta commercial ad search requires an EU country code.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ProviderError("Select 1 to 100 Meta ads.")
    try:
        check_text(keyword)
        if not keyword.strip() or len(keyword) > 100:
            raise ValueError
    except ValueError:
        raise ProviderError("Provide 1 to 100 characters of Meta search text.") from None
    try:
        if any(date.fromisoformat(d).isoformat() != d for d in (start, end)) or start > end:
            raise ValueError
    except (TypeError, ValueError):
        raise ProviderError("Meta requires an ordered pair of YYYY-MM-DD dates.") from None


def _ad(row: dict, country: str, token: str) -> Ad:
    ad_id = str(row["id"])
    if not re.fullmatch(r"[0-9]{1,32}", ad_id):
        raise ValueError
    platforms = row.get("publisher_platforms") or []
    if not isinstance(platforms, list):
        raise ValueError
    reach = row.get("eu_total_reach")
    if reach is not None and (type(reach) is not int or reach < 0):
        raise ValueError

    def day(field: str) -> str | None:
        return date.fromisoformat(row[field][:10]).isoformat() if row.get(field) else None

    def title() -> str:
        for field in ("ad_creative_link_titles", "ad_creative_bodies"):
            choices = row.get(field) or []
            if not isinstance(choices, list):
                raise ValueError
            for value in choices:
                # Some ad copy consists of tracking URLs. Skip it without losing the observation.
                try:
                    check_text(value)
                except ValueError:
                    continue
                if value.strip() and token not in value:
                    return value.strip()
        return ""

    ad = Ad(
        provider="meta",
        ad_id=ad_id,
        country=country,
        advertiser=row.get("page_name") or "",
        title=title(),
        format="Unknown",
        network=", ".join(platforms) or "Meta",
        start_date=day("ad_delivery_start_time"),
        end_date=day("ad_delivery_stop_time"),
        reach=f"EU estimate {reach}" if reach is not None else None,
    )
    ad.validate("meta", country)
    if token in ad.advertiser or token in ad.network:
        raise ValueError
    return ad


def collect(keyword: str, country: str, start: str, end: str, *, limit: int = 20) -> AdBatch:
    """Search active and inactive ads without following token-bearing pagination links."""
    validate(keyword, country, start, end, limit=limit)
    token = os.environ.get("META_ACCESS_TOKEN", "")
    if not re.fullmatch(r"[!-~]+", token):
        raise ProviderError("Set META_ACCESS_TOKEN for Meta Ad Library access.")
    params = urlencode(
        {
            "ad_type": "ALL",
            "ad_active_status": "ALL",
            "ad_reached_countries": json.dumps([country]),
            "ad_delivery_date_min": start,
            "ad_delivery_date_max": end,
            "search_terms": keyword.strip(),
            "fields": FIELDS,
            "limit": limit,
        }
    )
    page = get_json(f"{ENDPOINT}?{params}", headers={"Authorization": f"Bearer {token}"})
    try:
        if "error" in page or not isinstance(page["data"], list):
            raise ValueError
        rows = page["data"]
        ads = tuple(_ad(row, country, token) for row in rows[:limit])
        if len({ad.ad_id for ad in ads}) != len(ads):
            raise ValueError
        more = len(rows) > limit or bool(page.get("paging", {}).get("next"))
        return AdBatch(ads, has_more=more)
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ProviderError("Unexpected Meta Ad Library response.") from None
