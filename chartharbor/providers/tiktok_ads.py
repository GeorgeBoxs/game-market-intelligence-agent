"""TikTok Commercial Content API, one exact-phrase ad query per call."""

import os
import re
from datetime import UTC, date, datetime

from chartharbor.creatives import Ad, AdBatch, asset_from_url, check_text
from chartharbor.http import get_json
from chartharbor.models import ProviderError

ENDPOINT = "https://open.tiktokapis.com/v2/research/adlib/ad/query/"
FIELDS = (
    "ad.id,ad.first_shown_date,ad.last_shown_date,ad.status,ad.videos,"
    "ad.image_urls,ad.reach,advertiser.business_name"
)
COUNTRIES = frozenset(
    "AT BE BG CH CY CZ DE DK EE ES FI FR GB GR HR HU IE IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK".split()
)


def validate(keyword: str, country: str, start: str, end: str, *, limit: int = 10) -> None:
    """Validate the search window and targeting before accessing credentials."""
    if country not in COUNTRIES or type(limit) is not int or not 1 <= limit <= 10:
        raise ProviderError("Choose an EEA, GB or CH market and a TikTok limit of 1 to 10 ads.")
    try:
        check_text(keyword)
        if not keyword.strip() or len(keyword) > 50 or not keyword.isprintable():
            raise ValueError
    except ValueError:
        raise ProviderError("Use a plain TikTok search phrase of 1 to 50 characters.") from None
    today = datetime.now(UTC).date()
    try:
        earliest = today.replace(year=today.year - 1)
    except ValueError:  # February 29
        earliest = today.replace(year=today.year - 1, day=28)
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if (
            first.isoformat() != start
            or last.isoformat() != end
            or not earliest <= first <= last <= today
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise ProviderError(
            "Use ordered YYYY-MM-DD dates within the past year for TikTok."
        ) from None


def _day(value: int | str | None) -> str | None:
    if value is None:
        return None
    if not re.fullmatch(r"[0-9]{8}", str(value)):
        raise ValueError
    return date.fromisoformat(str(value)).isoformat()


def _ad(row: dict, country: str) -> Ad:
    detail = row["ad"]
    identifier = str(detail["id"])
    if not re.fullmatch(r"[1-9][0-9]{0,18}", identifier):
        raise ValueError
    videos = detail.get("videos") or []
    images = detail.get("image_urls") or []
    if not isinstance(videos, list) or not isinstance(images, list):
        raise ValueError
    assets = [asset_from_url("video", item["url"]) for item in videos]
    assets.extend(asset_from_url("image", url) for url in images)
    distinct = tuple(dict.fromkeys(asset for asset in assets if asset))
    # TikTok's response example uses the singular form, its schema uses the plural.
    reach = detail.get("reach") or {}
    audience = reach.get("unique_users_seen") or reach.get("unique_user_seen")
    if audience is not None and not isinstance(audience, str):
        raise ValueError
    ad = Ad(
        provider="tiktok",
        ad_id=identifier,
        country=country,
        advertiser=(row.get("advertiser") or {}).get("business_name") or "",
        title="",
        format="+".join(dict.fromkeys(asset.kind for asset in distinct)) or "unknown",
        assets=distinct,
        first_seen=_day(detail.get("first_shown_date")),
        last_seen=_day(detail.get("last_shown_date")),
        network="TikTok",
        status=detail.get("status") or "",
        reach=audience,
    )
    ad.validate("tiktok", country)
    return ad


def collect(keyword: str, country: str, start: str, end: str, *, limit: int = 10) -> AdBatch:
    validate(keyword, country, start, end, limit=limit)
    token = os.getenv("TIKTOK_ACCESS_TOKEN", "")
    if not re.fullmatch(r"[!-~]+", token):
        raise ProviderError("TikTok requires TIKTOK_ACCESS_TOKEN with research.adlib.basic access.")
    body = {
        "filters": {
            "country_code_list": [country],
            "ad_published_date_range": {"min": start.replace("-", ""), "max": end.replace("-", "")},
        },
        "search_term": keyword,
        "search_type": "exact_phrase",
        "max_count": limit,
    }
    response = get_json(
        f"{ENDPOINT}?fields={FIELDS}", headers={"Authorization": f"Bearer {token}"}, data=body
    )
    try:
        if response["error"]["code"] != "ok":
            raise ProviderError("TikTok rejected the query. Check access, dates and quota.")
        data = response["data"]
        rows, more = data["ads"], data["has_more"]
        if isinstance(more, str) and more in ("true", "false"):
            more = more == "true"
        if not isinstance(rows, list) or type(more) is not bool:
            raise ValueError
        ads = tuple(_ad(row, country) for row in rows[:limit])
        if len({ad.ad_id for ad in ads}) != len(ads):
            raise ValueError
        # Fail closed if a provider echoes the credential into a free-text field.
        if any(
            token in value for ad in ads for value in (ad.advertiser, ad.status, ad.reach or "")
        ):
            raise ValueError
    except (KeyError, AttributeError, ValueError, TypeError):
        raise ProviderError("Unexpected TikTok Commercial Content API response.") from None
    return AdBatch(ads, has_more=more or len(rows) > limit)
