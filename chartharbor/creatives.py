"""Normalized creative observations. Raw vendor payloads and asset URLs stay transient."""

import hashlib
import math
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

EU_COUNTRIES = frozenset(
    "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split()
)


@dataclass(frozen=True)
class Asset:
    kind: str
    fingerprint: str


def asset_from_url(kind: str, url: str) -> Asset | None:
    """A URL-path hint for grouping, never proof that two files are identical."""
    if not isinstance(url, str):
        return None
    try:
        split = urlsplit(url.strip())
        if split.scheme not in ("http", "https") or not split.hostname or not split.path:
            return None
        identity = split.hostname + split.path
    except ValueError:
        return None
    return Asset(kind, hashlib.sha256(identity.encode()).hexdigest())


@dataclass(frozen=True)
class Ad:
    provider: str
    ad_id: str
    country: str
    advertiser: str
    title: str
    format: str
    listings: tuple[tuple[str, str], ...] = ()
    assets: tuple[Asset, ...] = ()
    first_seen: str | None = None
    last_seen: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    impressions: int | None = None
    cta: str = ""
    network: str = ""
    status: str = ""
    score: float | None = None
    reach: str | None = None
    impressions_low: int | None = None
    impressions_high: int | None = None

    def validate(self, provider: str, country: str) -> None:
        if self.provider != provider or self.country != country:
            raise ValueError("Unexpected creative source or market")
        if not re.fullmatch(r"[a-zA-Z0-9._:-]{1,256}", self.ad_id):
            raise ValueError("Invalid ad identifier")
        for store, native in self.listings:
            validate_listing(store, native)
        for field in (
            self.advertiser,
            self.title,
            self.format,
            self.cta,
            self.network,
            self.status,
            self.reach or "",
        ):
            check_text(field)
        for start, end in ((self.first_seen, self.last_seen), (self.start_date, self.end_date)):
            for day in (start, end):
                try:
                    if day is not None and date.fromisoformat(day).isoformat() != day:
                        raise ValueError
                except (TypeError, ValueError):
                    raise ValueError("Expected an ISO day") from None
            if start and end and start > end:
                raise ValueError("Reversed date interval")
        for n in (self.impressions, self.impressions_low, self.impressions_high):
            if n is not None and (type(n) is not int or not 0 <= n < 2**63):
                raise ValueError("Invalid impression count")
        if (
            self.impressions_low is not None
            and self.impressions_high is not None
            and self.impressions_high < self.impressions_low
        ):
            raise ValueError("Reversed impression bounds")
        if self.score is not None and (not math.isfinite(self.score) or self.score < 0):
            raise ValueError("Invalid vendor score")
        for asset in self.assets:
            if not re.fullmatch(r"[a-z_]{1,32}", asset.kind) or not re.fullmatch(
                r"[a-f0-9]{64}", asset.fingerprint
            ):
                raise ValueError("Invalid asset fingerprint")


@dataclass(frozen=True)
class AdBatch:
    ads: tuple[Ad, ...]
    has_more: bool = False


def check_text(value: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) > 4000
        or re.search(
            r"(?i)https?://|\b(?:access_token|token|signature|x-amz-signature)=|[\x00-\x08\x0b-\x0c\x0e-\x1f]",
            value,
        )
    ):
        raise ValueError("Expected short plain text without links or credentials")


def validate_listing(store: str, app_id: str, *, metered: bool = False) -> None:
    pattern = r"[0-9]{1,32}" if store == "ios" else r"[a-zA-Z0-9][a-zA-Z0-9._]{0,254}"
    if store not in ("ios", "android") or not re.fullmatch(pattern, app_id):
        raise ValueError("Expected an iOS numeric ID or Android package")
    if (
        metered
        and store == "android"
        and not re.fullmatch(r"[a-zA-Z]\w*(?:\.[a-zA-Z]\w*)+", app_id, re.ASCII)
    ):
        raise ValueError("Use a complete Android package name for this request")
