"""Bounded HTTPS transport. Never include request URLs or response bodies in errors."""

import json
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .models import ProviderError


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get_bytes(
    url: str,
    *,
    headers: dict | None = None,
    limit: int = 33554432,
    data: dict | None = None,
    timeout: int = 30,
) -> bytes:
    if urlsplit(url).scheme != "https":
        raise ProviderError("Only HTTPS provider requests are supported")
    fields = {"User-Agent": "ChartHarbor/0.1", **(headers or {})}
    body = None
    if data is not None:
        fields["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    try:
        request = Request(url, headers=fields, data=body)
        with build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            result = response.read(limit + 1)
    except HTTPError as exc:
        exc.close()
        raise ProviderError(f"Provider returned HTTP {exc.code}") from None
    except (HTTPException, OSError, ValueError) as exc:
        raise ProviderError(f"Provider request failed ({type(exc).__name__})") from None
    if len(result) > limit:
        raise ProviderError("Provider response exceeded size limit")
    return result


def get_json(
    url: str,
    *,
    headers: dict | None = None,
    data: dict | None = None,
    timeout: int = 30,
) -> Any:
    raw = get_bytes(url, headers=headers, data=data, timeout=timeout)
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise ProviderError("Invalid JSON response") from None
