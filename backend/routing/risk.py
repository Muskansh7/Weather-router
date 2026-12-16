"""Weather risk classification — a direct encoding of the assessment's rule tables.

Boundary convention (the PDF's ranges overlap at 0.25 / 0.50 / 1.00 etc.):
every band is **lower-bound inclusive**, and *No Travel* for rain/snow is
**strictly greater than** the top value, as the table writes ">1.00" / ">3.0".
So rain 0.25 → High, rain 1.00 → Severe, rain 1.01 → No Travel; wind 55 → No Travel.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()


# Lower edges of Moderate, High, Severe, and the No-Travel edge.
WIND_EDGES_MPH = (25.0, 35.0, 45.0, 55.0)      # ≥55 → No Travel
RAIN_EDGES_IN_HR = (0.10, 0.25, 0.50, 1.00)    # >1.00 → No Travel
SNOW_EDGES_IN_HR = (0.5, 1.0, 2.0, 3.0)        # >3.0 → No Travel

LOAD_NO_TRAVEL_WIND_MPH = 45.0   # 45–54 mph ...
LOAD_NO_TRAVEL_LBS = 30_000      # ... with > 30,000 lb → No Travel
LOAD_SEVERE_WIND_MPH = 35.0      # 35–44 mph ...
LOAD_SEVERE_LBS = 40_000         # ... with > 40,000 lb → Severe


def _band(value: float, edges: tuple[float, float, float, float], no_travel_inclusive: bool) -> Risk:
    m, h, s, nt = edges
    if (value >= nt) if no_travel_inclusive else (value > nt):
        return Risk.NO_TRAVEL
    if value >= s:
        return Risk.SEVERE
    if value >= h:
        return Risk.HIGH
    if value >= m:
        return Risk.MODERATE
    return Risk.LOW


def wind_risk(mph: float) -> Risk:
    return _band(mph, WIND_EDGES_MPH, no_travel_inclusive=True)


def rain_risk(in_hr: float) -> Risk:
    return _band(in_hr, RAIN_EDGES_IN_HR, no_travel_inclusive=False)


def snow_risk(in_hr: float) -> Risk:
    return _band(in_hr, SNOW_EDGES_IN_HR, no_travel_inclusive=False)


def wind_risk_for_load(mph: float, load_lbs: float) -> Risk:
    """Wind band escalated by the load rules (they only ever raise risk)."""
    base = wind_risk(mph)
    if base == Risk.NO_TRAVEL:  # ≥55 mph → No Travel for any load
        return base
    if mph >= LOAD_NO_TRAVEL_WIND_MPH and load_lbs > LOAD_NO_TRAVEL_LBS:
        return Risk.NO_TRAVEL
    if mph >= LOAD_SEVERE_WIND_MPH and load_lbs > LOAD_SEVERE_LBS:
        return max(base, Risk.SEVERE)
    return base


@dataclass
class Assessment:
    level: Risk
    wind: Risk
    rain: Risk
    snow: Risk
    load_escalated: bool
    drivers: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "level": int(self.level),
            "label": self.level.label,
            "wind": int(self.wind),
            "rain": int(self.rain),
            "snow": int(self.snow),
            "load_escalated": self.load_escalated,
            "drivers": self.drivers,
        }


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lbs: float) -> Assessment:
    """Overall checkpoint risk = worst of the three conditions, after load rules."""
    w_base = wind_risk(wind_mph)
    w = wind_risk_for_load(wind_mph, load_lbs)
    r = rain_risk(rain_in_hr)
    s = snow_risk(snow_in_hr)
    level = max(w, r, s)
    drivers = []
    if level > Risk.LOW:
        for name, lvl in (("wind", w), ("rain", r), ("snow", s)):
            if lvl == level:
                drivers.append(name)
    return Assessment(level, w, r, s, load_escalated=w > w_base, drivers=drivers)


def _continuous(value: float, edges: tuple[float, float, float, float]) -> float:
    """Map a reading onto 0–4 with linear interpolation inside each band.

    Used only for the heatmap's smooth colouring; integer parts agree with the bands.
    """
    lo = 0.0
    for i, edge in enumerate(edges):
        if value < edge:
            return i + (value - lo) / (edge - lo) if edge > lo else float(i)
        lo = edge
    return 4.0


def risk_score(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lbs: float) -> float:
    """Continuous 0–4 score whose floor never disagrees with ``assess().level``."""
    level = assess(wind_mph, rain_in_hr, snow_in_hr, load_lbs).level
    raw = max(
        _continuous(wind_mph, WIND_EDGES_MPH),
        _continuous(rain_in_hr, RAIN_EDGES_IN_HR),
        _continuous(snow_in_hr, SNOW_EDGES_IN_HR),
    )
    if level == Risk.NO_TRAVEL:
        return 4.0
    # Keep the score inside its band: load escalation can lift the level above the raw
    # reading, and inclusive top edges (rain 1.00, snow 3.0) can push raw onto the next band.
    return round(min(max(raw, float(level)), level + 0.99), 2)
