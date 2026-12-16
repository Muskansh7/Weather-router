"""Geocoding / autocomplete.

OpenRouteService (Pelias) when ``ORS_API_KEY`` is set, otherwise Photon (komoot),
which needs no key. Results are cached because autocomplete repeats a lot.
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
        "https://api.openrouteservice.org/geocode/autocomplete",
        params={"api_key": settings.ORS_API_KEY, "text": q, "size": limit, "boundary.country": "US,CA,MX"},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    out = []
    for f in r.json().get("features", []):
        lon, lat = f["geometry"]["coordinates"]
        out.append({"label": f["properties"].get("label") or f["properties"].get("name"), "lon": lon, "lat": lat})
    return out


def _photon(q: str, limit: int) -> list[dict]:
    r = session().get("https://photon.komoot.io/api/", params={"q": q, "limit": limit, "lang": "en"}, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for f in r.json().get("features", []):
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        parts = [p.get("name"), p.get("city") if p.get("city") != p.get("name") else None, p.get("state"), p.get("country")]
        out.append({"label": ", ".join(x for x in parts if x), "lon": lon, "lat": lat})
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
    providers = ([_ors] if settings.ORS_API_KEY else []) + [_photon]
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
