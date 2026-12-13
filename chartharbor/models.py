"""Provider-independent data contracts. Dates represent inclusive UTC calendar days."""

import math
import re
from dataclasses import dataclass
from datetime import date


class ProviderError(Exception):
    """Report a source failure without leaking request bodies or authentication."""


@dataclass(frozen=True, slots=True)
class Entry:
    app_id: str
    name: str
    publisher: str
    rank: int


@dataclass(frozen=True, slots=True)
class Snapshot:
    provider: str
    store: str
    country: str
    category: str
    day: date
    depth: int
    entries: tuple[Entry, ...]

    def validate(self) -> None:
        _scope(self.provider, self.store, self.country)
        if self.category not in {"games", "strategy"} or type(self.day) is not date:
            raise ValueError("Invalid snapshot dimensions")
        if type(self.depth) is not int or not 1 <= self.depth <= 100:
            raise ValueError("Chart depth must be between 1 and 100")
        if len(self.entries) != self.depth or {
            e.rank for e in self.entries if type(e.rank) is int
        } != set(range(1, self.depth + 1)):
            raise ValueError("Incomplete or duplicate chart positions")
        if len({e.app_id for e in self.entries}) != self.depth:
            raise ValueError("Duplicate app ID within one chart")
        for entry in self.entries:
            _identifier(entry.app_id)
            if not isinstance(entry.name, str) or not isinstance(entry.publisher, str):
                raise ValueError("Invalid app metadata")


@dataclass(frozen=True, slots=True)
class Metric:
    provider: str
    store: str
    app_id: str
    country: str
    start: date
    end: date
    name: str
    value: float
    unit: str
    kind: str = "estimate"

    def validate(self) -> None:
        _scope(self.provider, self.store, self.country, global_allowed=True)
        _identifier(self.app_id)
        if type(self.start) is not date or type(self.end) is not date or self.end < self.start:
            raise ValueError("Invalid measurement period")
        if self.kind != "estimate" or self.name not in {"downloads", "revenue"}:
            raise ValueError("Only estimated downloads and revenue are supported")
        if type(self.value) not in (int, float) or not math.isfinite(self.value) or self.value < 0:
            raise ValueError("Expected a finite nonnegative estimate")
        if self.name == "downloads" and self.unit != "count":
            raise ValueError("Download estimates must be counts")
        if self.name == "revenue" and not re.fullmatch(r"[A-Z]{3}|unknown", self.unit):
            raise ValueError("Provide a currency code or 'unknown'")


def _identifier(app_id: str) -> None:
    if not isinstance(app_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,254}", app_id):
        raise ValueError("Invalid native store ID")


def _scope(provider: str, store: str, country: str, global_allowed: bool = False) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", provider) or store not in {"ios", "android"}:
        raise ValueError("Invalid provider or store")
    if global_allowed and country == "GLOBAL":
        return
    if not re.fullmatch(r"[A-Z]{2}", country):
        raise ValueError("Use a two-letter country code")
