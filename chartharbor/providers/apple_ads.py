"""Apple Ad Repository metadata, limited to App Store ads in one EU market."""

import re
from datetime import date
from urllib.parse import urlencode

from chartharbor.creatives import EU_COUNTRIES, Ad, AdBatch, asset_from_url
from chartharbor.http import get_json, public_page
from chartharbor.models import ProviderError

ENDPOINT = "https://adrepository.apple.com/api/v1/ad-repository-ads"


def _ad(row: dict, app_id: str, country: str) -> Ad:
    if str(row["appId"]) != app_id or row["countryOrRegion"] != country:
        raise ProviderError("Apple returned an ad from a different app or country.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", row["adId"]):
        raise ProviderError("Invalid Apple ad ID.")
    banner = row.get("adBanner") or {}
    assets = [asset_from_url("icon", banner.get("iconPictureUrl"))]
    for item in row.get("adAssets") or []:
        assets.append(asset_from_url("image", item.get("pictureUrl")))
        assets.append(asset_from_url("video", item.get("videoUrl")))

    def day(field: str) -> str | None:
        # A first impression can predate the selected reporting window.
        return date.fromisoformat(row[field][:10]).isoformat() if row.get(field) else None

    return Ad(
        provider="apple",
        ad_id=row["adId"],
        country=country,
        advertiser=row.get("legalName") or row.get("developerName") or "",
        title=row["appName"],
        format=row["format"],
        network=row["placement"],
        listings=(("ios", app_id),),
        assets=tuple(dict.fromkeys(asset for asset in assets if asset)),
        first_seen=day("firstImpressionDate"),
        last_seen=day("lastImpressionDate"),
    )


def collect(app_id: str, country: str, *, limit: int = 50) -> AdBatch:
    """Fetch up to 100 ads, including the default locale's asset references."""
    if not re.fullmatch(r"[0-9]{1,20}", app_id) or country not in EU_COUNTRIES:
        raise ProviderError("Apple ads require a numeric iOS ID and an EU country code.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ProviderError("Select 1 to 100 Apple ads.")
    query = f"type==APP;id=={app_id};countryOrRegion=in=({country});datePreset==LAST_90_DAYS"
    ads = {}
    offset = 0
    try:
        for _ in range(10):
            params = urlencode({"ql": query, "offset": offset, "limit": min(50, limit - offset)})
            page = public_page(
                get_json,
                f"{ENDPOINT}?{params}",
                followup=offset > 0,
                headers={"Accept": "application/json"},
            )
            rows, info = page["data"], page["pagination"]
            total = info["totalResults"]
            if (
                not isinstance(rows, list)
                or type(total) is not int
                or info["startIndex"] != offset
                or offset + len(rows) > total
                or (not rows and offset < total)
            ):
                raise ProviderError("Inconsistent Apple ad pagination.")
            for row in rows[: limit - offset]:
                ad = _ad(row, app_id, country)
                ad.validate("apple", country)
                if ad.ad_id in ads:
                    raise ProviderError("Duplicate Apple ad ID across pages.")
                ads[ad.ad_id] = ad
            offset += len(rows)
            if offset >= min(total, limit):
                return AdBatch(tuple(ads.values()), has_more=total > limit)
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ProviderError("Unexpected Apple Ad Repository response.") from None
    return AdBatch(tuple(ads.values()), has_more=True)
