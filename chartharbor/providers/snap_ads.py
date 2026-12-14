"""Snap Ads Gallery search by paying advertiser, including multi-snap stories."""

import re
from datetime import date
from urllib.parse import parse_qs, urlencode, urlsplit

from chartharbor.creatives import EU_COUNTRIES, Ad, AdBatch, asset_from_url, check_text
from chartharbor.http import get_json, public_page
from chartharbor.models import ProviderError

ENDPOINT = "https://adsapi.snapchat.com/v1/ads_library/ads/search"
MEDIA = {"VIDEO": "video", "IMAGE": "image", "LENS_PACKAGE": "lens"}


def _store_ids(preview: dict):
    ios = str(preview.get("ios_app_id", ""))
    if re.fullmatch(r"[0-9]{1,20}", ios):
        yield ("ios", ios)
    # Snap can return the Android package directly despite the field's name.
    android = preview.get("android_app_url") or ""
    if android.startswith("https://play.google.com/store/apps/details?"):
        ids = parse_qs(urlsplit(android).query, max_num_fields=64).get("id", [])
        android = ids[0] if len(ids) == 1 else ""
    if len(android) <= 255 and re.fullmatch(r"[a-zA-Z]\w*(?:\.[a-zA-Z]\w*)+", android, re.ASCII):
        yield ("android", android)


def _ad(row: dict, country: str, market: str) -> Ad:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", row["id"]):
        raise ProviderError("Invalid Snap ad ID.")
    impressions = (row.get("impressions_map") or {}).get(market)
    if impressions is not None and (type(impressions) is not int or impressions < 0):
        raise ProviderError("Invalid Snap country impression count.")
    listings, assets = [], []
    story = row.get("composite_preview") or {}
    for snap in [row, *(story.get("ad_snaps") or [])]:
        kind = MEDIA.get(snap.get("top_snap_media_type"))
        if kind:
            assets.append(asset_from_url(kind, snap.get("top_snap_media_download_link")))
        install = snap.get("app_install_preview") or {}
        listings.extend(_store_ids(install))
        playable = install.get("playable_media_properties") or {}
        assets.append(asset_from_url("playable", playable.get("playable_media_download_link")))

    def day(field: str) -> str | None:
        return date.fromisoformat(row[field][:10]).isoformat() if row.get(field) else None

    def title() -> str:
        for field in ("headline", "brand_name", "ad_account_name"):
            label = row.get(field)
            try:
                check_text(label)
            except ValueError:
                continue
            if label.strip():
                return label.strip()
        return ""

    return Ad(
        provider="snap",
        ad_id=row["id"],
        country=country,
        advertiser=row["paying_advertiser_name"],
        title=title(),
        format=row.get("ad_type") or row["creative_type"],
        network="Snapchat",
        status=row.get("status") or "",
        cta=row.get("call_to_action") or "",
        listings=tuple(dict.fromkeys(listings)),
        assets=tuple(dict.fromkeys(asset for asset in assets if asset)),
        start_date=day("start_date"),
        end_date=day("end_date"),
        impressions=impressions,
    )


def _next_page(link: str) -> str:
    """Rebuild the HTTPS request from only the cursor. Never follow arbitrary URLs."""
    parts = urlsplit(link)
    if parts._replace(query="").geturl() != ENDPOINT or len(parts.query) > 8192:
        raise ProviderError("Invalid Snap pagination URL.")
    cursor = parse_qs(parts.query, strict_parsing=True, max_num_fields=1)["cursor"][0]
    return ENDPOINT + "?" + urlencode({"cursor": cursor})


def collect(advertiser: str, country: str, *, limit: int = 50) -> AdBatch:
    """Collect at most ten pages and retain only the selected market's impressions."""
    if not 1 <= len(advertiser.strip()) <= 255 or country not in EU_COUNTRIES:
        raise ProviderError("Snap ads require a paying advertiser and an EU country code.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ProviderError("Select 1 to 100 Snap ads.")
    market = "el" if country == "GR" else country.lower()
    body = {"countries": [market], "paying_advertiser_name": advertiser.strip()}
    url = ENDPOINT
    ads, visited = {}, set()
    try:
        for _ in range(10):
            if url in visited:
                raise ProviderError("Snap returned a repeated cursor.")
            visited.add(url)
            page = public_page(get_json, url, followup=len(visited) > 1, data=body)
            if page["request_status"] != "SUCCESS" or not isinstance(page["ad_previews"], list):
                raise ProviderError("Snap ad search failed.")
            link = page.get("paging", {}).get("next_link")
            rows = page["ad_previews"]
            for index, result in enumerate(rows, 1):
                if result["sub_request_status"] != "SUCCESS":
                    raise ProviderError("Snap returned an incomplete ad preview.")
                ad = _ad(result["ad_preview"], country, market)
                ad.validate("snap", country)
                ads.setdefault(ad.ad_id, ad)
                if len(ads) == limit:
                    return AdBatch(tuple(ads.values()), has_more=index < len(rows) or bool(link))
            if not link:
                return AdBatch(tuple(ads.values()))
            url = _next_page(link)
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ProviderError("Unexpected Snap Ads Gallery response.") from None
    return AdBatch(tuple(ads.values()), has_more=True)
