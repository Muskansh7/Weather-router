"""Deterministic offline providers (``PROVIDER_MODE=mock``).

Used by the test-suite and for working on the UI without network access.
Routes are three bowed curves between the endpoints; weather is a storm cell
that drifts east over time, so risk varies across routes, checkpoints and hours.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from .. import geo

PLACES = {
    "chicago": ("Chicago, IL, USA", -87.6298, 41.8781),
    "denver": ("Denver, CO, USA", -104.9903, 39.7392),
    "dallas": ("Dallas, TX, USA", -96.7970, 32.7767),
    "atlanta": ("Atlanta, GA, USA", -84.3880, 33.7490),
    "kansas city": ("Kansas City, MO, USA", -94.5786, 39.0997),
}


def geocode(q: str, limit: int):
    ql = q.lower()
    hits = [{"label": v[0], "lon": v[1], "lat": v[2]} for k, v in PLACES.items() if k.startswith(ql[:3]) or ql in k]
    return hits[:limit] or [{"label": f"{q} (mock)", "lon": -95.0, "lat": 38.0}]


def routes(origin, dest):
    from .directions import _finalize

    o, d = (origin["lon"], origin["lat"]), (dest["lon"], dest["lat"])
    out = []
    for bow, speed_mph, name in ((0.0, 62, "I-80 W"), (0.12, 60, "US-36 W"), (-0.15, 63, "I-70 W")):
        n = 200
        coords = [geo.offset_point(o, d, i / (n - 1), bow * math.sin(math.pi * i / (n - 1))) for i in range(n)]
        cum = geo.cumulative_miles(coords)
        durs = [(cum[i + 1] - cum[i]) / speed_mph * 3600 for i in range(n - 1)]
        out.append(_finalize(coords, durs, "mock", summary=name))
    return out


def _storm(lon, lat, t):
    """Storm centre starts near (-98, 40.5) and moves ~0.25°/h east."""
    hours = (t - _EPOCH) / 3600
    cx, cy = -98.0 + 0.25 * hours, 40.5
    dist = math.hypot((lon - cx) * 0.8, lat - cy)
    return math.exp(-(dist / 1.6) ** 2)


_EPOCH = int(datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0).timestamp())


def weather(cells, start_day, end_day):
    out = {}
    t0 = int(datetime(start_day.year, start_day.month, start_day.day, tzinfo=timezone.utc).timestamp())
    n = ((end_day - start_day).days + 1) * 24
    for lon, lat in cells:
        t = [t0 + 3600 * i for i in range(n)]
        s = [_storm(lon, lat, ti) for ti in t]
        wind = [round(10 + 50 * v, 1) for v in s]
        cold = lat > 40.0
        out[(lon, lat)] = {
            "t": t,
            "wind": wind,
            "gust": [round(w * 1.4, 1) for w in wind],
            "rain": [0.0 if cold else round(0.9 * v, 3) for v in s],
            "snow": [round(2.4 * v, 3) if cold else 0.0 for v in s],
            "temp": [25.0 if cold else 45.0] * n,
            "code": [75 if cold and v > 0.4 else (65 if v > 0.4 else 3) for v in s],
        }
    return out
