"""Shared HTTP plumbing for upstream clients: User-Agent, timeouts, retries."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class UpstreamError(Exception):
    """An upstream provider failed or returned an unusable response."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code

    @property
    def rate_limited(self) -> bool:
        return self.status_code == 429


def default_headers() -> dict[str, str]:
    return {"User-Agent": settings.HTTP_USER_AGENT, "Accept": "application/json"}


def get_json(
    url: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 15.0,
    retries: int = 2,
    backoff: float = 0.6,
    provider: str = "upstream",
) -> Any:
    """GET ``url`` and decode JSON, retrying transient 429/5xx and network errors."""
    last_exc: Exception | None = None
    rate_limited = False
    for attempt in range(retries + 1):
        try:
            response = httpx.get(url, params=params, headers=default_headers(), timeout=timeout)
        except httpx.HTTPError as exc:  # network / timeout
            last_exc = exc
            logger.warning("%s request failed (attempt %d): %s", provider, attempt + 1, exc)
        else:
            if response.status_code in RETRY_STATUS and attempt < retries:
                retry_after = response.headers.get("Retry-After")
                if response.status_code == 429:
                    if rate_limited:  # quota windows are ~1 minute; more retries only stall the request
                        raise UpstreamError(f"{provider} rate limit reached", 429)
                    rate_limited = True
                delay = float(retry_after) if retry_after and retry_after.isdigit() else backoff * (2**attempt)
                logger.warning("%s returned %d; retrying in %.1fs", provider, response.status_code, delay)
                time.sleep(min(delay, 5.0))
                continue
            try:
                payload = response.json()
            except ValueError as exc:
                if response.status_code >= 400:
                    raise UpstreamError(f"{provider} responded with HTTP {response.status_code}", response.status_code) from exc
                raise UpstreamError(f"{provider} returned invalid JSON", response.status_code) from exc
            if response.status_code >= 400:
                return _error_payload(provider, response.status_code, payload)
            return payload
        if attempt < retries:
            time.sleep(backoff * (2**attempt))
    raise UpstreamError(f"{provider} is unreachable: {last_exc}")


def _error_payload(provider: str, status: int, payload: Any) -> Any:
    """4xx with a JSON body is returned to the caller (OSRM uses 400 for NoRoute)."""
    if status == 429:
        raise UpstreamError(f"{provider} rate limit reached", 429)
    if status < 500 and isinstance(payload, dict):
        payload.setdefault("_http_status", status)
        return payload
    raise UpstreamError(f"{provider} responded with HTTP {status}", status)
