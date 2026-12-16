"""Geocoding / autocomplete.

OpenRouteService's Pelias (api.heigit.org) when ``ORS_API_KEY`` is set, with
Open-Meteo's free geocoder as the fallback. The key travels in a header so it
never appears in URLs or logs. Results are cached because autocomplete repeats a lot.
"""
from __future__ import annotations

import hashlib
import logging

from django.conf import settings
from django.core.cache import cache

from .http import ProviderError, session

log = logging.getLogger(__name__)
TIMEOUT = 8


def _ors(q: str, limit: int) -> list[dict]:
    r = session().get(
        "https://api.heigit.org/pelias/v1/autocomplete",
        params={"text": q, "size": limit, "layers": "locality,localadmin,county,region,address,venue,postalcode"},
        headers={"Authorization": settings.ORS_API_KEY},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    out = []
    for f in r.json().get("features", []):
        lon, lat = f["geometry"]["coordinates"]
        out.append({"label": f["properties"].get("label") or f["properties"].get("name"), "lon": lon, "lat": lat})
    return out


def _open_meteo(q: str, limit: int) -> list[dict]:
    # Open-Meteo matches place names only, so drop anything after the first comma
    # ("Chicago, IL" → "Chicago") and rank North American results first.
    name = q.split(",")[0].strip()
    r = session().get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": name, "count": max(limit * 2, 10), "language": "en", "format": "json"},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    rows = r.json().get("results") or []
    hint = q.lower()
    rows.sort(key=lambda x: (x.get("country_code") not in ("US", "CA", "MX"),
                             not (x.get("admin1", "").lower() in hint or (x.get("admin1_code") or "").lower() in hint),
                             -(x.get("population") or 0)))
    out = []
    for x in rows[:limit]:
        parts = [x.get("name"), x.get("admin1"), x.get("country_code")]
        out.append({"label": ", ".join(p for p in parts if p), "lon": x["longitude"], "lat": x["latitude"]})
    return out


def search(q: str, limit: int = 5) -> list[dict]:
    q = q.strip()
    if len(q) < 2:
        return []
    if settings.PROVIDER_MODE == "mock":
        from . import mock

        return mock.geocode(q, limit)
    key = "geo:" + hashlib.sha1(f"{q.lower()}|{limit}".encode()).hexdigest()
    hit = cache.get(key)
    if hit is not None:
        return hit
    errors = []
    providers = ([_ors] if settings.ORS_API_KEY else []) + [_open_meteo]
    for provider in providers:
        try:
            res = provider(q, limit)
            cache.set(key, res, 24 * 3600)
            return res
        except Exception as exc:  # try the next provider
            log.warning("geocoder %s failed: %s", provider.__name__, exc)
            errors.append(str(exc))
    raise ProviderError("Location search is unavailable right now. Please try again.")


def resolve(place) -> dict:
    """Accept ``{"lat","lon","label"}`` from the UI, or a free-text string."""
    if isinstance(place, dict) and "lat" in place and "lon" in place:
        return {"lat": float(place["lat"]), "lon": float(place["lon"]), "label": place.get("label") or "Pinned location"}
    text = place.get("label") if isinstance(place, dict) else str(place or "")
    hits = search(text, 1)
    if not hits:
        raise ProviderError(f"Couldn't find “{text}”. Try a city and state.", status=400)
    return hits[0]
