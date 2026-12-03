"""Geocoding: Photon (primary) with Nominatim fallback, short TTL cache."""

from __future__ import annotations

import logging
from typing import Any

from django.conf import settings

from ..cache import TTLCache
from .http import UpstreamError, get_json

logger = logging.getLogger(__name__)

_cache = TTLCache(ttl_seconds=15 * 60, maxsize=1024)

US_STATE_ABBR = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA",
    "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC",
    "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL",
    "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
    "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY",
    "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR",
    "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD",
    "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA",
    "Washington": "WA", "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY",
}


def _label(name: str | None, city: str | None, state: str | None, country: str | None) -> str:
    us = country in ("United States", "United States of America", "USA")
    state_txt = US_STATE_ABBR.get(state or "", state) if us else state
    parts: list[str] = []
    for part in (name, city if city != name else None, state_txt, None if us else country):
        if part and part not in parts:
            parts.append(part)
    return ", ".join(parts)


def _result(name, city, state, country, lat, lon) -> dict[str, Any]:
    return {
        "label": _label(name, city, state, country),
        "city": city or name or "",
        "state": state or "",
        "country": country or "",
        "lat": round(float(lat), 6),
        "lon": round(float(lon), 6),
    }


def parse_photon(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for feature in payload.get("features") or []:
        props = feature.get("properties") or {}
        coords = (feature.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2:
            continue
        name = props.get("name") or props.get("street")
        city = props.get("city") or (name if props.get("type") == "city" else None)
        out.append(_result(name, city, props.get("state"), props.get("country"), coords[1], coords[0]))
    return out


def parse_nominatim(payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for item in payload or []:
        addr = item.get("address") or {}
        city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("hamlet")
        name = item.get("name") or city or (item.get("display_name") or "").split(",")[0]
        out.append(_result(name, city, addr.get("state"), addr.get("country"), item["lat"], item["lon"]))
    return out


def _dedupe(results: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    seen, out = set(), []
    for r in results:
        if r["label"] in seen:
            continue
        seen.add(r["label"])
        out.append(r)
    return out[:limit]


def geocode(query: str, limit: int = 6) -> list[dict[str, Any]]:
    q = " ".join(query.split())
    if not q:
        return []
    key = (q.lower(), limit)
    cached = _cache.get(key)
    if cached is not None:
        return cached

    results: list[dict[str, Any]] = []
    photon_answered = False
    try:
        payload = get_json(
            settings.PHOTON_URL, {"q": q, "limit": limit, "lang": "en"}, timeout=8.0, retries=1, provider="Photon"
        )
        results = parse_photon(payload) if isinstance(payload, dict) else []
        photon_answered = isinstance(payload, dict) and "features" in payload
    except (UpstreamError, KeyError, TypeError, ValueError) as exc:
        logger.warning("Photon failed, falling back to Nominatim: %s", exc)

    if not results:
        try:
            payload = get_json(
                settings.NOMINATIM_URL,
                {"q": q, "format": "jsonv2", "limit": limit, "addressdetails": 1},
                timeout=8.0,
                retries=1,
                provider="Nominatim",
            )
            results = parse_nominatim(payload) if isinstance(payload, list) else []
        except (UpstreamError, KeyError, TypeError, ValueError) as exc:
            if not photon_answered:  # both providers down: surface it
                raise UpstreamError(f"Geocoding unavailable: {exc}") from exc
            logger.warning("Nominatim fallback failed after Photon found no match: %s", exc)

    results = _dedupe(results, limit)
    _cache.set(key, results)
    return results
