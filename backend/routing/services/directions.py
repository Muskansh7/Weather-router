"""Route alternatives from a routing API.

Primary: OpenRouteService ``driving-hgv`` (truck profile; respects HGV
restrictions and truck speeds, and we pass the gross vehicle weight).
Fallback (no key / ORS down): the public OSRM server (car profile).

ORS only returns native alternatives on shorter trips (its public API caps
``alternative_routes`` by distance), so when fewer than three distinct routes
come back we generate more by routing through via-points offset to either
side of the origin→destination line, and keep only ones that are genuinely
different (<75 % overlap) and not absurdly slow (≤ 1.6× the fastest).
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from django.conf import settings

from .. import geo
from .http import ProviderError, session

log = logging.getLogger(__name__)
TIMEOUT = 25
# api.openrouteservice.org was retired (HTTP 410) in favour of api.heigit.org.
ORS_BASE = "https://api.heigit.org/openrouteservice"
TRUCK_MAX_MPH = 65.0       # cap per-segment speeds: trucks don't do 75+ even where cars may
TRACTOR_TARE_LBS = 35_000  # typical tractor + empty 53' trailer
MAX_OVERLAP = 0.75
MAX_SLOWDOWN = 1.6
WANTED = 3


@dataclass
class RawRoute:
    coords: list[tuple[float, float]]
    # Driving seconds at each coordinate (same length as coords, starts at 0).
    cum_drive_s: list[float]
    provider: str
    via: tuple[float, float] | None = None
    summary: str = ""
    cum_mi: list[float] = field(default_factory=list)

    @property
    def distance_mi(self) -> float:
        return self.cum_mi[-1]

    @property
    def duration_s(self) -> float:
        return self.cum_drive_s[-1]


def _finalize(coords, seg_durations, provider, via=None, summary="") -> RawRoute:
    """Build cumulative distance/time, capping each segment at truck speed."""
    coords = [tuple(c[:2]) for c in coords]
    cum_mi = geo.cumulative_miles(coords)
    cum_s = [0.0]
    for i in range(1, len(coords)):
        d = cum_mi[i] - cum_mi[i - 1]
        api_s = seg_durations[i - 1] if seg_durations is not None else 0.0
        floor_s = d / TRUCK_MAX_MPH * 3600
        cum_s.append(cum_s[-1] + max(api_s, floor_s))
    return RawRoute(coords=coords, cum_drive_s=cum_s, provider=provider, via=via, summary=summary, cum_mi=cum_mi)


def _spread(coords, spans) -> list[float]:
    """ORS gives durations per step (span of coordinate indices); spread by distance."""
    n = len(coords)
    seg = [0.0] * max(0, n - 1)
    for (a, b, dur) in spans:
        if b <= a:
            continue
        lens = [geo.haversine_mi(coords[i], coords[i + 1]) for i in range(a, b)]
        total = sum(lens) or 1.0
        for k, i in enumerate(range(a, b)):
            if i < len(seg):
                seg[i] += dur * lens[k] / total
    return seg


# --- OpenRouteService ------------------------------------------------------

def _ors_request(points, load_lbs, alternatives: bool, use_weight=True) -> list[RawRoute]:
    body = {
        "coordinates": [[p[0], p[1]] for p in points],
        "instructions": True,
        "instructions_format": "text",
        "preference": "recommended",
        "units": "m",
        # Via-points can land in fields/forests; let ORS snap to the nearest road at any distance.
        "radiuses": [-1] * len(points),
    }
    if alternatives:
        body["alternative_routes"] = {"target_count": WANTED, "weight_factor": 1.6, "share_factor": 0.6}
    if use_weight:
        gross_t = (TRACTOR_TARE_LBS + max(0, load_lbs)) * 0.000453592
        body["options"] = {"vehicle_type": "hgv", "profile_params": {"restrictions": {"weight": round(min(gross_t, 60), 1)}}}
    r = session().post(
        f"{ORS_BASE}/v2/directions/driving-hgv/geojson",
        json=body,
        headers={"Authorization": settings.ORS_API_KEY, "Content-Type": "application/json"},
        timeout=TIMEOUT,
    )
    if r.status_code >= 400:
        try:
            err = r.json().get("error", {})
            msg = err.get("message") if isinstance(err, dict) else str(err)
        except ValueError:
            msg = r.text[:200]
        raise ProviderError(f"ORS {r.status_code}: {msg}", status=r.status_code)
    out = []
    for f in r.json().get("features", []):
        coords = f["geometry"]["coordinates"]
        spans = []
        for segment in f["properties"].get("segments", []):
            for step in segment.get("steps", []):
                a, b = step["way_points"]
                spans.append((a, b, step.get("duration", 0.0)))
        summary = _ors_summary(f["properties"])
        out.append(_finalize(coords, _spread(coords, spans), "openrouteservice-hgv", summary=summary))
    return out


def _ors_summary(props) -> str:
    names = []
    for segment in props.get("segments", []):
        steps = sorted(segment.get("steps", []), key=lambda s: -s.get("distance", 0))
        for s in steps[:4]:
            n = s.get("name")
            if n and n != "-" and n not in names:
                names.append(n)
    return " · ".join(names[:3])


def _ors_route(points, load_lbs, alternatives=False) -> list[RawRoute]:
    try:
        return _ors_request(points, load_lbs, alternatives)
    except ProviderError as exc:
        # Weight restrictions can make some long requests unroutable; retry without them.
        if exc.status in (400, 404) and "alternative" not in str(exc).lower():
            log.info("ORS retry without weight restriction: %s", exc)
            return _ors_request(points, load_lbs, alternatives, use_weight=False)
        raise


# --- OSRM fallback ---------------------------------------------------------

def _osrm_route(points, load_lbs, alternatives=False) -> list[RawRoute]:
    path = ";".join(f"{p[0]:.6f},{p[1]:.6f}" for p in points)
    r = session().get(
        f"https://router.project-osrm.org/route/v1/driving/{path}",
        params={
            "alternatives": "3" if alternatives else "false",
            "overview": "full",
            "geometries": "geojson",
            "annotations": "duration",
            "steps": "false",
        },
        timeout=TIMEOUT,
    )
    data = r.json()
    if r.status_code >= 400 or data.get("code") != "Ok":
        raise ProviderError(f"OSRM: {data.get('message', r.status_code)}")
    out = []
    for route in data["routes"]:
        coords = route["geometry"]["coordinates"]
        durs = [d for leg in route["legs"] for d in leg.get("annotation", {}).get("duration", [])]
        if len(durs) != len(coords) - 1:  # leg joins can duplicate a vertex; fall back to proportional
            total = route["duration"]
            cum = geo.cumulative_miles([tuple(c) for c in coords])
            durs = [total * (cum[i + 1] - cum[i]) / (cum[-1] or 1) for i in range(len(coords) - 1)]
        out.append(_finalize(coords, durs, "osrm-car", summary=route.get("legs", [{}])[0].get("summary", "")))
    return out


# --- Orchestration ----------------------------------------------------------

def _distinct(candidate: RawRoute, chosen: list[RawRoute]) -> bool:
    return all(geo.overlap_ratio(candidate.coords, c.coords) < MAX_OVERLAP for c in chosen)


# Tried in pairs (one each side) and only until we have three routes, so a typical
# trip costs 1–3 routing calls rather than 7 (ORS's free tier allows 40/minute).
VIA_STAGES = [
    [(0.5, 0.15), (0.5, -0.15)],
    [(0.45, 0.3), (0.55, -0.3)],
    [(0.5, 0.45), (0.5, -0.45)],
]
ROUTE_CACHE_S = 30 * 60


def get_routes(origin, dest, load_lbs: float) -> list[RawRoute]:
    if settings.PROVIDER_MODE == "mock":
        from . import mock

        return mock.routes(origin, dest)

    from django.core.cache import cache

    o, d = (origin["lon"], origin["lat"]), (dest["lon"], dest["lat"])
    # Routes don't depend on departure time, so repeat plans (other times, intervals)
    # reuse them. Load is bucketed because ORS weight restrictions only bite at the top.
    key = f"routes:{o[0]:.4f},{o[1]:.4f}:{d[0]:.4f},{d[1]:.4f}:{int(load_lbs // 10_000)}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    routes = _get_routes_uncached(o, d, load_lbs)
    cache.set(key, routes, ROUTE_CACHE_S)
    return routes


def _get_routes_uncached(o, d, load_lbs: float) -> list[RawRoute]:
    if geo.haversine_mi(o, d) < 1:
        raise ProviderError("Origin and destination are the same place.", status=400)

    engines = ([_ors_route] if settings.ORS_API_KEY else []) + [_osrm_route]
    last_exc = None
    for engine in engines:
        try:
            try:
                base = engine([o, d], load_lbs, alternatives=True)
            except ProviderError as exc:
                # Alternatives exceed provider limits on long trips → single fastest route.
                log.info("alternatives unavailable (%s); requesting single route", exc)
                base = engine([o, d], load_lbs, alternatives=False)
            if not base:
                raise ProviderError("No route found between those points.", status=404)
            base.sort(key=lambda r: r.duration_s)
            chosen = [base[0]]
            for r in base[1:]:
                if len(chosen) < WANTED and _distinct(r, chosen):
                    chosen.append(r)
            if len(chosen) < WANTED:
                chosen = _add_via_alternatives(engine, o, d, load_lbs, chosen)
            return chosen
        except ProviderError as exc:
            if exc.status == 400 and "same place" in str(exc):
                raise
            log.warning("routing engine %s failed: %s", engine.__name__, exc)
            last_exc = exc
        except Exception as exc:  # network etc.
            log.warning("routing engine %s crashed: %s", engine.__name__, exc)
            last_exc = exc
    raise ProviderError(f"Routing failed: {last_exc}")


def _add_via_alternatives(engine, o, d, load_lbs, chosen: list[RawRoute]) -> list[RawRoute]:
    fastest = chosen[0].duration_s

    def run(via):
        try:
            res = engine([o, via, d], load_lbs, alternatives=False)
            if res:
                res[0].via = via
                return res[0]
        except ProviderError as exc:
            if exc.status == 429:  # rate-limited: stop asking, keep what we have
                raise
            log.info("via route failed: %s", exc)
        except Exception as exc:
            log.info("via route failed: %s", exc)
        return None

    for stage in VIA_STAGES:
        if len(chosen) >= WANTED:
            break
        vias = [geo.offset_point(o, d, along, side) for along, side in stage]
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                candidates = [c for c in pool.map(run, vias) if c]
        except ProviderError:
            log.warning("routing provider rate-limited; returning %d route(s)", len(chosen))
            break
        for c in candidates:  # gentle detours first
            if len(chosen) < WANTED and c.duration_s <= fastest * MAX_SLOWDOWN and _distinct(c, chosen):
                chosen.append(c)
    return chosen
