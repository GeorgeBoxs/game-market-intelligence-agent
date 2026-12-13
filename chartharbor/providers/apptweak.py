"""Daily download and revenue estimates from AppTweak App Metrics History."""

import re
from datetime import date
from urllib.parse import urlencode

from chartharbor.http import get_json
from chartharbor.models import Metric, ProviderError

ENDPOINT = "https://public-api.apptweak.com/api/public/store/apps/metrics/history.json"
DEVICES = {"ios": "iphone", "android": "android"}


def estimates(
    token: str,
    store: str,
    country: str,
    ids: list[str],
    start: date,
    end: date,
) -> list[Metric]:
    """Fetch both metrics in one billable request for at most five apps."""
    if not token or any(c.isspace() for c in token):
        raise ProviderError("An AppTweak key is required.")
    if store not in DEVICES or not re.fullmatch(r"[A-Z]{2}", country):
        raise ProviderError("AppTweak requires a supported store and one country.")
    if not 0 <= (end - start).days < 365:
        raise ProviderError("Select 1 to 365 consecutive days for AppTweak.")
    pattern = r"[0-9]{1,255}" if store == "ios" else r"[A-Za-z0-9][A-Za-z0-9_.]{0,254}"
    if not 1 <= len(ids) <= 5 or not all(re.fullmatch(pattern, item) for item in ids):
        raise ProviderError("Select 1 to 5 AppTweak store IDs for a single request.")
    params = urlencode(
        {
            "apps": ",".join(dict.fromkeys(ids)),
            "country": country.lower(),
            "device": DEVICES[store],
            "metrics": "downloads,revenues",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        }
    )
    payload = get_json(f"{ENDPOINT}?{params}", headers={"x-apptweak-key": token})
    metrics = []
    try:
        result = payload["result"]
        if not isinstance(result, dict) or set(result) != set(ids):
            raise ProviderError("AppTweak returned a different set of app IDs.")
        for app_id, series in result.items():
            for key, name in (("downloads", "downloads"), ("revenues", "revenue")):
                points = series[key]
                if not isinstance(points, list):
                    raise ProviderError("Expected daily AppTweak estimates.")
                seen = set()
                for point in points:
                    day = date.fromisoformat(point["date"])
                    if not start <= day <= end or day in seen:
                        raise ProviderError("Unexpected or duplicate AppTweak date.")
                    seen.add(day)
                    value = point["value"]
                    if value is None:
                        continue
                    if type(value) is not int or value < 0:
                        raise ProviderError("Invalid AppTweak estimate.")
                    unit = "count" if name == "downloads" else point["currency"]
                    if name == "revenue" and not re.fullmatch(r"[A-Z]{3}", unit):
                        raise ProviderError("Invalid AppTweak revenue currency.")
                    metrics.append(
                        Metric(
                            "apptweak",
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
        raise ProviderError("Unexpected AppTweak history response.") from exc
    return metrics
