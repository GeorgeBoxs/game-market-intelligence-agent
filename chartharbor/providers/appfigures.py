"""Daily, country-level estimates from the Appfigures Public Data API."""

import math
import re
from datetime import date
from urllib.parse import urlencode

from chartharbor.http import get_json
from chartharbor.models import Metric, ProviderError

ENDPOINT = "https://api.appfigures.com/v2/reports/estimates"


def estimates(
    token: str,
    store: str,
    country: str,
    products: dict[str, str],
    start: date,
    end: date,
) -> list[Metric]:
    """Fetch one inclusive interval. Map provider product IDs to native store IDs."""
    if not token.strip() or any(c.isspace() for c in token):
        raise ProviderError("Appfigures requires a personal access token.")
    if store not in {"ios", "android"} or not re.fullmatch(r"[A-Z]{2}", country):
        raise ProviderError("Appfigures requires a supported store and one country.")
    if start > end:
        raise ProviderError("Appfigures start date must not follow the end date.")
    # An empty product filter defaults to every active product on the account.
    if not products or any(
        not re.fullmatch(r"[0-9]+", pid)
        or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,254}", native_id)
        for pid, native_id in products.items()
    ):
        raise ProviderError("Map each numeric Appfigures product ID to a native store ID.")
    if len(set(products.values())) != len(products):
        raise ProviderError("Each Appfigures product must map to a distinct listing.")

    query = urlencode(
        {
            "products": ",".join(products),
            "countries": country,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "group_by": "product,date,country",
            "format": "json",
        }
    )
    payload = get_json(f"{ENDPOINT}?{query}", headers={"Authorization": f"Bearer {token}"})
    result = []
    try:
        for product_id, dates in payload.items():
            if product_id not in products:
                raise ProviderError("Appfigures returned an unrequested product.")
            for day_text, countries in dates.items():
                day = date.fromisoformat(day_text)
                if not start <= day <= end or set(countries) != {country}:
                    raise ProviderError("Unexpected country or day in Appfigures data.")
                row = countries[country]
                if (
                    row.get("date", day_text) != day_text
                    or row.get("iso", country) != country
                    or str(row.get("product_id", product_id)) != product_id
                ):
                    raise ProviderError("Inconsistent Appfigures estimate dimensions.")
                if "downloads" not in row and "revenue" not in row:
                    raise ProviderError("Appfigures returned no known estimate fields.")

                # The estimates contract does not guarantee a revenue currency.
                for name, unit in (("downloads", "count"), ("revenue", "unknown")):
                    raw = row.get(name)
                    if raw is None:
                        continue
                    if isinstance(raw, bool):
                        raise ProviderError("Invalid Appfigures estimate.")
                    value = float(raw)
                    if not math.isfinite(value) or value < 0:
                        raise ProviderError("Invalid Appfigures estimate.")
                    result.append(
                        Metric(
                            "appfigures",
                            store,
                            products[product_id],
                            country,
                            day,
                            day,
                            name,
                            value,
                            unit,
                        )
                    )
    except (AttributeError, TypeError, KeyError, ValueError, OverflowError) as exc:
        raise ProviderError("Could not read the Appfigures estimates.") from exc
    return result
