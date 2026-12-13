"""Daily downloads and net revenue from AppMagic's application history API."""

import base64
import re
from datetime import date
from urllib.parse import urlencode

from chartharbor.http import get_json
from chartharbor.models import Metric, ProviderError

ENDPOINT = "https://api.appmagic.rocks/v1/history/application"
STORES = {"android": 1, "ios": 2}  # iPhone only. AppMagic reports iPad separately.


def estimates(
    login: str,
    password: str,
    store: str,
    country: str,
    ids: list[str],
    start: date,
    end: date,
) -> list[Metric]:
    """Request daily history once per distinct native store ID, with no retries."""
    if not login.strip() or ":" in login or not password:
        raise ProviderError("AppMagic requires an API login and password.")
    if store not in STORES or not re.fullmatch(r"[A-Z]{2}|GLOBAL", country) or country == "WW":
        raise ProviderError("Select an AppMagic store and one country or GLOBAL.")
    if start < date(2015, 1, 1) or end < start:
        raise ProviderError("Select an ordered AppMagic interval from 2015 onward.")
    pattern = r"[0-9]{1,255}" if store == "ios" else r"[A-Za-z0-9][A-Za-z0-9_.]{0,254}"
    if not 1 <= len(ids) <= 100 or not all(re.fullmatch(pattern, item) for item in ids):
        raise ProviderError("Supply 1 to 100 native store IDs for AppMagic.")

    basic = base64.b64encode(f"{login}:{password}".encode()).decode("ascii")
    headers = {"Authorization": f"Basic {basic}", "Accept": "application/json"}
    region = "WW" if country == "GLOBAL" else country
    metrics = []
    for app_id in dict.fromkeys(ids):
        scope = {"store": STORES[store], "store_application_id": app_id, "country": region}
        query = urlencode(
            {
                **scope,
                "aggregation": "daily",
                "date_from": start.isoformat(),
                "date_to": end.isoformat(),
            }
        )
        rows = get_json(f"{ENDPOINT}?{query}", headers=headers)
        if not isinstance(rows, list):
            raise ProviderError("Expected an AppMagic history array.")
        seen = {}
        try:
            for row in rows:
                day = date.fromisoformat(row["date"])
                if (
                    not start <= day <= end
                    or type(row["store"]) is not int
                    or any(row[key] != value for key, value in scope.items())
                ):
                    raise ProviderError("AppMagic returned an unexpected app, market or date.")
                for name, unit in (("downloads", "count"), ("revenue", "USD")):
                    value = row[name]
                    if value is None:
                        continue
                    if type(value) is not int or value < 0:
                        raise ProviderError("Invalid AppMagic estimate.")
                    # The history schema includes category ranks. Count an app's
                    # daily estimate only once even if multiple categories match.
                    if (day, name) in seen:
                        if seen[day, name] != value:
                            raise ProviderError("Conflicting daily estimates from AppMagic.")
                        continue
                    seen[day, name] = value
                    metrics.append(
                        Metric(
                            "appmagic",
                            store,
                            app_id,
                            country,
                            day,
                            day,
                            name,
                            value,
                            unit,
                        )
                    )
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Unexpected AppMagic history response.") from exc
    return metrics
