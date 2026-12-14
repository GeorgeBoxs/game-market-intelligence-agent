"""Stream a local Google Ads Transparency Center creative_stats JSON Lines shard."""

import gzip
import json
import re
import zlib
from pathlib import Path
from typing import BinaryIO

from chartharbor.creatives import EU_COUNTRIES, Ad, AdBatch
from chartharbor.models import ProviderError

MAX_LINE_BYTES = 1 << 20
MAX_SCAN_BYTES = 2 << 30
COUNTRIES = EU_COUNTRIES | {"IS", "LI", "NO", "TR"}


def _bound(value: str | int | None) -> int | None:
    # BigQuery's JSON export may represent INT64 fields as strings.
    if value is None:
        return None
    if not re.fullmatch(r"[0-9]{1,19}", str(value)):
        raise ValueError("Invalid impression bound")
    return int(value)


def _match(row: dict, advertiser_id: str, country: str) -> Ad | None:
    if row["advertiser_id"] != advertiser_id:
        return None
    # Ignore advertiser_location, the EEA aggregate and every other market.
    regions = [item for item in row["region_stats"] if item["region_code"] == country]
    if not regions:
        return None
    if len(regions) != 1:
        raise ValueError("Ambiguous regional statistics")
    region = regions[0]
    ad = Ad(
        provider="google",
        ad_id=row["creative_id"],
        country=country,
        advertiser=row.get("advertiser_disclosed_name") or row.get("advertiser_legal_name") or "",
        title="",
        format=row["ad_format_type"],
        network="Google",
        # Google clips first_shown to March 1, 2023 for older campaigns.
        first_seen=region["first_shown"],
        last_seen=region["last_shown"],
        # times_shown fields are impression bounds, never a count of unique viewers.
        impressions_low=_bound(region.get("times_shown_lower_bound")),
        impressions_high=_bound(region.get("times_shown_upper_bound")),
    )
    ad.validate("google", country)
    return ad


def _scan(stream: BinaryIO, advertiser_id: str, country: str, limit: int) -> AdBatch:
    ads = {}
    remaining = MAX_SCAN_BYTES
    line = 0
    while raw := stream.readline(min(MAX_LINE_BYTES, remaining) + 1):
        line += 1
        if len(raw) > remaining:
            return AdBatch(tuple(ads.values()), has_more=True)
        if len(raw) > MAX_LINE_BYTES:
            raise ProviderError(f"Google creative_stats line {line} exceeds the size limit.")
        remaining -= len(raw)
        if not raw.strip():
            continue
        try:
            ad = _match(json.loads(raw), advertiser_id, country)
        except (ValueError, KeyError, TypeError, RecursionError, AttributeError):
            raise ProviderError(f"Invalid Google creative_stats row on line {line}.") from None
        if ad is None:
            continue
        if ad.ad_id in ads:
            if ads[ad.ad_id] != ad:
                raise ProviderError(f"Conflicting Google creative on line {line}.")
            continue
        if len(ads) == limit:
            return AdBatch(tuple(ads.values()), has_more=True)
        ads[ad.ad_id] = ad
    return AdBatch(tuple(ads.values()))


def read(path: Path, advertiser_id: str, country: str, *, limit: int = 50) -> AdBatch:
    """Scan just this shard, retaining at most one observation per matching creative."""
    if not re.fullmatch(r"AR[0-9]{1,32}", advertiser_id):
        raise ProviderError(
            "Use the Google advertiser ID, beginning with AR and followed by digits."
        )
    if country not in COUNTRIES:
        raise ProviderError("Choose one EEA country or Turkey for Google creative_stats.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ProviderError("Choose a limit of 1 to 100 Google creatives.")
    try:
        if not path.is_file():
            raise ProviderError("Choose a local Google creative_stats file.")
        opener = gzip.open if path.suffix.lower() == ".gz" else open
        with opener(path, "rb") as stream:
            return _scan(stream, advertiser_id, country, limit)
    except (OSError, EOFError, zlib.error):
        raise ProviderError("Could not read the Google creative_stats shard.") from None
