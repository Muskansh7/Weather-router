"""Geometry helpers. Coordinates are always ``(lon, lat)`` like GeoJSON."""
from __future__ import annotations

import bisect
import math
from typing import Iterable, Sequence

EARTH_RADIUS_MI = 3958.8
METERS_PER_MILE = 1609.344

Coord = tuple[float, float]


def haversine_mi(a: Coord, b: Coord) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(h)))


def cumulative_miles(coords: Sequence[Coord]) -> list[float]:
    out = [0.0]
    for i in range(1, len(coords)):
        out.append(out[-1] + haversine_mi(coords[i - 1], coords[i]))
    return out


def interpolate(coords: Sequence[Coord], cum: Sequence[float], mile: float) -> Coord:
    """Point at ``mile`` along the line (clamped to its ends)."""
    if mile <= 0:
        return tuple(coords[0])
    if mile >= cum[-1]:
        return tuple(coords[-1])
    i = bisect.bisect_right(cum, mile)
    seg = cum[i] - cum[i - 1]
    t = 0.0 if seg == 0 else (mile - cum[i - 1]) / seg
    (x1, y1), (x2, y2) = coords[i - 1], coords[i]
    return (x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)


def slice_line(coords: Sequence[Coord], cum: Sequence[float], start: float, end: float) -> list[Coord]:
    """Sub-polyline between two mileposts, including interpolated end points."""
    if end <= start:
        return [interpolate(coords, cum, start)] * 2
    i0 = bisect.bisect_right(cum, start)
    i1 = bisect.bisect_left(cum, end)
    pts = [interpolate(coords, cum, start)]
    pts.extend(tuple(c) for c in coords[i0:i1])
    pts.append(interpolate(coords, cum, end))
    return pts


def simplify(coords: Sequence[Coord], tolerance_deg: float = 0.0008) -> list[Coord]:
    """Iterative Ramer–Douglas–Peucker (planar, fine for display at these scales)."""
    n = len(coords)
    if n < 3:
        return [tuple(c) for c in coords]
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    tol2 = tolerance_deg * tolerance_deg
    while stack:
        s, e = stack.pop()
        (x1, y1), (x2, y2) = coords[s], coords[e]
        dx, dy = x2 - x1, y2 - y1
        norm = dx * dx + dy * dy
        best, idx = -1.0, -1
        for i in range(s + 1, e):
            px, py = coords[i]
            if norm == 0:
                d2 = (px - x1) ** 2 + (py - y1) ** 2
            else:
                t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / norm))
                d2 = (px - x1 - t * dx) ** 2 + (py - y1 - t * dy) ** 2
            if d2 > best:
                best, idx = d2, i
        if best > tol2 and idx != -1:
            keep[idx] = True
            stack.append((s, idx))
            stack.append((idx, e))
    return [tuple(coords[i]) for i in range(n) if keep[i]]


def resample(coords: Sequence[Coord], n: int) -> list[Coord]:
    cum = cumulative_miles(coords)
    total = cum[-1]
    if n <= 1 or total == 0:
        return [tuple(coords[0])]
    return [interpolate(coords, cum, total * i / (n - 1)) for i in range(n)]


def overlap_ratio(a: Sequence[Coord], b: Sequence[Coord], threshold_mi: float = 0.6) -> float:
    """Share of route ``a`` lying within ``threshold_mi`` of route ``b`` (sampled)."""
    pa = resample(a, 60)
    pb = resample(b, 400)
    close = 0
    for p in pa:
        if min(haversine_mi(p, q) for q in pb) <= threshold_mi:
            close += 1
    return close / len(pa)


def bbox(points: Iterable[Coord]) -> tuple[float, float, float, float]:
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def offset_point(origin: Coord, dest: Coord, along: float, side: float) -> Coord:
    """Point at fraction ``along`` of the O→D chord, pushed sideways by ``side`` × chord length.

    Uses a local equirectangular projection; plenty accurate for picking a via-point.
    """
    lat0 = math.radians((origin[1] + dest[1]) / 2)
    kx = math.cos(lat0)
    ox, oy = origin[0] * kx, origin[1]
    dx, dy = dest[0] * kx - ox, dest[1] - oy
    mx, my = ox + dx * along, oy + dy * along
    # Perpendicular (left-hand normal) scaled by chord length.
    px, py = -dy * side, dx * side
    return ((mx + px) / kx, my + py)
