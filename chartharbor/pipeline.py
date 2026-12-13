"""Plan one narrowly scoped collection before looking up any credentials."""

import os
from dataclasses import dataclass
from datetime import date

from .models import Metric, Snapshot
from .providers import (
    apify,
    appfigures,
    apple,
    appmagic,
    apptweak,
    aso,
    brain,
    pastcharts,
    spy,
)


@dataclass(frozen=True)
class Source:
    charts: bool
    estimates: bool
    credentials: tuple[str, ...] = ()


SOURCES = {
    "apple": Source(True, False),
    "pastcharts": Source(True, False),
    "apify": Source(True, False, ("APIFY_TOKEN",)),
    "asomobile": Source(True, False, ("ASOMOBILE_TOKEN",)),
    "appstorespy": Source(True, True, ("APPSTORESPY_KEY",)),
    "appbrain": Source(False, True, ("APPBRAIN_KEY",)),
    "appmagic": Source(False, True, ("APPMAGIC_LOGIN", "APPMAGIC_PASSWORD")),
    "appfigures": Source(False, True, ("APPFIGURES_TOKEN",)),
    "apptweak": Source(False, True, ("APPTWEAK_KEY",)),
}


def credentials(provider: str) -> tuple[str, ...]:
    names = SOURCES[provider].credentials
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise ValueError("Missing environment variables: " + ", ".join(missing))
    return tuple(os.environ[name] for name in names)


def collect(
    provider: str, store: str, country: str, category: str, depth: int, start: date, end: date
) -> list[Snapshot]:
    if provider == "apple":
        return [apple.fetch(country, category, depth)]
    if provider == "pastcharts":
        return pastcharts.fetch(store, country, start, end, depth)
    (token,) = credentials(provider)
    if provider == "appstorespy":
        return [spy.fetch(token, store, country, category, end, depth)]
    if provider == "apify":
        return [apify.fetch(token, country, category, depth)]
    if provider == "asomobile":
        return [aso.fetch(token, store, country, category, depth)]
    raise ValueError("Unsupported chart source")


def enrich(
    provider: str,
    store: str,
    country: str,
    ids: list[str],
    start: date,
    end: date,
    products: dict[str, str],
) -> list[Metric]:
    keys = credentials(provider)
    if provider == "appbrain":
        return brain.estimates(keys[0], store, ids)
    if provider == "appstorespy":
        return spy.estimates(keys[0], store, ids, start, end)
    if provider == "appfigures":
        return appfigures.estimates(keys[0], store, country, products, start, end)
    if provider == "appmagic":
        return appmagic.estimates(*keys, store, country, ids, start, end)
    if provider == "apptweak":
        return apptweak.estimates(keys[0], store, country, ids, start, end)
    raise ValueError("Unsupported estimate source")
