"""Trip planning: routes → checkpoints with ETAs → weather → risk → ranking."""
from __future__ import annotations

import bisect
import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import geo, hos
from .recommend import RouteScore, explain, rank
from .risk import Risk, assess
from .services import directions, geocode, weather

log = logging.getLogger(__name__)
ALLOWED_INTERVALS = (10, 25, 50)
LEVEL_KEYS = ["low", "moderate", "high", "severe", "no_travel"]
ROUTE_NAMES = "ABC"


@dataclass
class PlanRequest:
    origin: dict
    destination: dict
    departure: datetime
    load_lbs: float
    interval_mi: int = 25
    hos_enabled: bool = True


def _drive_s_at(route: directions.RawRoute, mile: float) -> float:
    cum, ts = route.cum_mi, route.cum_drive_s
    if mile <= 0:
        return 0.0
    if mile >= cum[-1]:
        return ts[-1]
    i = bisect.bisect_right(cum, mile)
    seg = cum[i] - cum[i - 1]
    f = 0.0 if seg == 0 else (mile - cum[i - 1]) / seg
    return ts[i - 1] + (ts[i] - ts[i - 1]) * f


def checkpoint_miles(total_mi: float, interval: int) -> list[float]:
    """0, interval, 2·interval, … and always the destination itself."""
    miles = [float(m) for m in range(0, int(total_mi) + 1, interval)]
    if total_mi - miles[-1] > 0.05:
        miles.append(round(total_mi, 2))
    return miles


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def plan(req: PlanRequest) -> dict:
    t_start = time.perf_counter()
    if req.interval_mi not in ALLOWED_INTERVALS:
        raise ValueError(f"interval_mi must be one of {ALLOWED_INTERVALS}")
    origin = geocode.resolve(req.origin)
    dest = geocode.resolve(req.destination)
    raw_routes = directions.get_routes(origin, dest, req.load_lbs)
    raw_routes.sort(key=lambda r: hos.elapsed_seconds(r.duration_s, req.hos_enabled))
    dep_epoch = req.departure.timestamp()

    # 1) Checkpoints with ETAs.
    drafts = []
    all_points = []
    latest_eta = dep_epoch
    for r in raw_routes:
        cps = []
        for mile in checkpoint_miles(r.distance_mi, req.interval_mi):
            lon, lat = geo.interpolate(r.coords, r.cum_mi, mile)
            drive_s = _drive_s_at(r, mile)
            eta = dep_epoch + hos.elapsed_seconds(drive_s, req.hos_enabled)
            cps.append({"mile": round(mile, 1), "lon": round(lon, 5), "lat": round(lat, 5), "drive_s": drive_s, "eta_epoch": eta})
            all_points.append((lon, lat))
            latest_eta = max(latest_eta, eta)
        drafts.append(cps)

    # 2) One batched weather fetch for every checkpoint on every route.
    t_wx = time.perf_counter()
    series = weather.get_series(
        all_points,
        datetime.fromtimestamp(dep_epoch, timezone.utc) - timedelta(hours=1),
        datetime.fromtimestamp(latest_eta, timezone.utc) + timedelta(hours=1),
    )
    wx_ms = (time.perf_counter() - t_wx) * 1000

    # 3) Risk per checkpoint, miles per level per route.
    routes_out, scores, warnings = [], [], []
    unknown_any = False
    for idx, (r, cps) in enumerate(zip(raw_routes, drafts)):
        for cp in cps:
            s = series.get(weather.snap(cp["lon"], cp["lat"]))
            cond = s.at(cp["eta_epoch"]) if s else None
            cp["eta"] = _iso(cp["eta_epoch"])
            cp["weather"] = cond
            if cond is None:
                cp["risk"] = None
                unknown_any = True
            else:
                cp["risk"] = assess(cond["wind_mph"], cond["rain_in_hr"], cond["snow_in_hr"], req.load_lbs).as_dict()

        miles = dict.fromkeys(LEVEL_KEYS + ["unknown"], 0.0)
        line = geo.simplify(r.coords)
        line_cum = geo.cumulative_miles(line)
        scale = (r.distance_mi / line_cum[-1]) if line_cum[-1] else 1.0  # keep milepost scale consistent
        segments = []
        weighted, known = 0.0, 0.0
        for a, b in zip(cps, cps[1:]):
            levels = [c["risk"]["level"] for c in (a, b) if c["risk"]]
            seg_mi = b["mile"] - a["mile"]
            # Conservative: a stretch is as risky as the worse checkpoint at its ends.
            level = max(levels) if levels else None
            if level is None:
                miles["unknown"] += seg_mi
            else:
                miles[LEVEL_KEYS[level]] += seg_mi
                weighted += level * seg_mi
                known += seg_mi
            segments.append({
                "from_mi": a["mile"],
                "to_mi": b["mile"],
                "level": level,
                "coords": [[round(x, 5), round(y, 5)] for x, y in geo.slice_line(line, line_cum, a["mile"] / scale, b["mile"] / scale)],
            })
        avg = weighted / known if known else 0.0
        total_s = hos.elapsed_seconds(r.duration_s, req.hos_enabled)
        stop_list = []
        for st in hos.stops(r.duration_s, req.hos_enabled):
            # Mile where the stop happens (invert drive-time → mile).
            j = bisect.bisect_left(r.cum_drive_s, st["drive_s"])
            mile = r.cum_mi[min(j, len(r.cum_mi) - 1)]
            lon, lat = geo.interpolate(r.coords, r.cum_mi, mile)
            stop_list.append({**st, "mile": round(mile, 1), "lon": round(lon, 5), "lat": round(lat, 5),
                              "eta": _iso(dep_epoch + hos.elapsed_seconds(st["drive_s"], req.hos_enabled))})
        for cp in cps:
            cp.pop("drive_s", None)
        name = f"Route {ROUTE_NAMES[idx]}"
        max_level = max((c["risk"]["level"] for c in cps if c["risk"]), default=None)
        routes_out.append({
            "id": idx,
            "name": name,
            "summary": r.summary,
            "provider": r.provider,
            "distance_mi": round(r.distance_mi, 1),
            "drive_s": round(r.duration_s),
            "duration_s": round(total_s),
            "arrival": _iso(dep_epoch + total_s),
            "miles_by_level": {k: round(v, 1) for k, v in miles.items()},
            "avg_risk": round(avg, 3),
            "max_level": max_level,
            "geometry": [[round(x, 5), round(y, 5)] for x, y in line],
            "segments": segments,
            "checkpoints": cps,
            "stops": stop_list,
        })
        scores.append(RouteScore(idx, miles["no_travel"], miles["severe"], miles["high"], avg, total_s))

    ranked = rank(scores)
    for pos, sc in enumerate(ranked):
        routes_out[sc.index]["rank"] = pos + 1
    names = {r["id"]: r["name"] for r in routes_out}
    best = ranked[0]
    reason = explain(best, ranked[1] if len(ranked) > 1 else None, names)

    if len(routes_out) < 3:
        warnings.append(f"Only {len(routes_out)} distinct route(s) exist between these points.")
    if unknown_any:
        warnings.append("Some checkpoints fall beyond the 16-day forecast window; their risk is unknown.")
    if any(r["provider"].startswith("osrm") for r in routes_out):
        warnings.append("Truck routing service unavailable — using car routing with truck speed caps.")
    if best.no_travel_miles > 0:
        warnings.append("No route is free of No-Travel conditions at this departure time.")

    all_coords = [tuple(c) for r in routes_out for c in r["geometry"]]
    return {
        "origin": origin,
        "destination": dest,
        "departure": _iso(dep_epoch),
        "load_lbs": req.load_lbs,
        "interval_mi": req.interval_mi,
        "hos_enabled": req.hos_enabled,
        "routes": routes_out,
        "recommended_id": best.index,
        "recommendation": reason,
        "warnings": warnings,
        "bbox": geo.bbox(all_coords),
        "timing_ms": {"total": round((time.perf_counter() - t_start) * 1000), "weather": round(wx_ms)},
    }


# --- Corridor heatmap -------------------------------------------------------

MAX_CELLS = 420
HEATMAP_HOURS = 48


def heatmap(lines: list[list[list[float]]], load_lbs: float, hours: int = HEATMAP_HOURS) -> dict:
    """Risk/wind/precip grid along the trip corridor for each hour 0…``hours`` from now.

    The whole 49-hour cube ships in one response so the UI slider never waits on
    the network — scrubbing just swaps which pre-loaded column is drawn.
    """
    if not lines or not any(len(l) >= 2 for l in lines):
        raise ValueError("lines must contain at least one polyline")
    routes = [[(float(x), float(y)) for x, y in l] for l in lines if len(l) >= 2]
    length = max(geo.cumulative_miles(r)[-1] for r in routes)
    samples = [p for r in routes for p in geo.resample(r, 80)]
    radius_mi = max(30.0, min(90.0, length * 0.12))
    minx, miny, maxx, maxy = geo.bbox(samples)
    pad_lat = radius_mi / 69.0
    kx = max(0.2, math.cos(math.radians((miny + maxy) / 2)))
    pad_lon = pad_lat / kx
    minx, maxx, miny, maxy = minx - pad_lon, maxx + pad_lon, miny - pad_lat, maxy + pad_lat

    # Choose a cell size so the corridor holds at most MAX_CELLS cells. Start from an
    # area estimate (corridor ≈ length × 2·radius) so we rarely need a second pass.
    corridor_deg2 = (length / 69.0) * (2 * radius_mi / 69.0) / kx
    step = round(max(0.1, math.sqrt(corridor_deg2 / MAX_CELLS)), 3)
    probe = samples[:: max(1, len(samples) // 120)]
    while True:
        cells = []
        y = miny
        while y <= maxy:
            x = minx
            while x <= maxx:
                if min(geo.haversine_mi((x, y), s) for s in probe) <= radius_mi:
                    cells.append((round(x, 3), round(y, 3)))
                x += step
            y += step
        if len(cells) <= MAX_CELLS:
            break
        step = round(step * 1.25, 3)

    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    t0 = now.timestamp()
    series = weather.get_series(cells, now, now + timedelta(hours=hours))
    from .risk import risk_score

    score, wind, rain, snow = [], [], [], []
    for c in cells:
        s = series.get(weather.snap(*c))
        rs, rw, rr, rn = [], [], [], []
        for h in range(hours + 1):
            cond = s.at(t0 + h * 3600) if s else None
            if cond is None:
                rs.append(None); rw.append(None); rr.append(None); rn.append(None)  # noqa: E702
                continue
            rs.append(risk_score(cond["wind_mph"], cond["rain_in_hr"], cond["snow_in_hr"], load_lbs))
            rw.append(cond["wind_mph"])
            rr.append(cond["rain_in_hr"])
            rn.append(cond["snow_in_hr"])
        score.append(rs); wind.append(rw); rain.append(rr); snow.append(rn)  # noqa: E702
    return {
        "t0": _iso(t0),
        "hours": hours,
        "step_deg": step,
        "cells": cells,
        "score": score,
        "wind": wind,
        "rain": rain,
        "snow": snow,
    }
