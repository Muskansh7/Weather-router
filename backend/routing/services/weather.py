"""Hourly forecasts for many points at once.

Primary: Open-Meteo (free, hourly, up to 16 days, many coordinates per call,
native mph / inches). Fallback: OpenWeatherMap 5-day/3-hour forecast when an
``OPENWEATHER_API_KEY`` is configured (3-hour buckets are spread evenly per hour).

Points are snapped to a 0.1° grid (~7 mi) — finer than the forecast models'
useful resolution — so nearby checkpoints and heatmap cells share one fetch,
and each (grid cell, UTC day) is cached for 30 minutes.

Time semantics: Open-Meteo precipitation at hour *H* is the total for the hour
*ending* at H, so for an arrival at time t we read precipitation from the hour
ending at ceil(t); wind/temperature are instantaneous, so we interpolate.
"""
from __future__ import annotations

import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.core.cache import cache

from .http import ProviderError, session

log = logging.getLogger(__name__)
GRID = 0.1
BATCH = 50
CACHE_S = 30 * 60
FORECAST_DAYS = 16
HOURLY_VARS = "temperature_2m,wind_speed_10m,wind_gusts_10m,rain,showers,snowfall,weather_code"


def snap(lon: float, lat: float) -> tuple[float, float]:
    return (round(round(lon / GRID) * GRID, 2), round(round(lat / GRID) * GRID, 2))


@dataclass
class Series:
    t0: int            # epoch seconds of first hour (UTC, on the hour)
    wind: list[float]  # mph
    gust: list[float]  # mph
    rain: list[float]  # in/hr (rain + showers)
    snow: list[float]  # in/hr (snowfall)
    temp: list[float]  # °F
    code: list[int]    # WMO weather code

    def __len__(self):
        return len(self.wind)

    def at(self, epoch_s: float) -> dict | None:
        """Conditions at an instant, or None if outside the forecast window."""
        x = (epoch_s - self.t0) / 3600.0
        if x < 0 or x > len(self) - 1:
            return None
        i0 = int(math.floor(x))
        i1 = min(i0 + 1, len(self) - 1)
        f = x - i0
        ip = min(int(math.ceil(x)), len(self) - 1)  # hour ending after arrival
        lerp = lambda arr: (arr[i0] or 0) * (1 - f) + (arr[i1] or 0) * f  # noqa: E731
        return {
            "wind_mph": round(lerp(self.wind), 1),
            "gust_mph": round(lerp(self.gust), 1),
            "rain_in_hr": round(self.rain[ip] or 0, 3),
            "snow_in_hr": round(self.snow[ip] or 0, 3),
            "temp_f": round(lerp(self.temp), 1),
            "weather_code": int(self.code[ip] or 0),
        }


def _day_key(gk, day) -> str:
    return f"wx:{gk[0]}:{gk[1]}:{day.isoformat()}"


def _open_meteo_chunk(chunk, start_day, end_day) -> dict:
    r = session().get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": ",".join(f"{c[1]:.2f}" for c in chunk),
            "longitude": ",".join(f"{c[0]:.2f}" for c in chunk),
            "hourly": HOURLY_VARS,
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "temperature_unit": "fahrenheit",
            "timezone": "GMT",
            "timeformat": "unixtime",
            "start_date": start_day.isoformat(),
            "end_date": end_day.isoformat(),
        },
        timeout=20,
    )
    if r.status_code >= 400:
        raise ProviderError(f"Open-Meteo {r.status_code}: {r.text[:160]}")
    data = r.json()
    data = data if isinstance(data, list) else [data]
    out = {}
    for cell, d in zip(chunk, data):
        h = d["hourly"]
        out[cell] = {
            "t": h["time"],
            "wind": h["wind_speed_10m"],
            "gust": h["wind_gusts_10m"],
            "rain": [(a or 0) + (b or 0) for a, b in zip(h["rain"], h["showers"])],
            "snow": h["snowfall"],
            "temp": h["temperature_2m"],
            "code": h["weather_code"],
        }
    return out


def _open_meteo(cells: list[tuple[float, float]], start_day, end_day) -> dict:
    chunks = [cells[i : i + BATCH] for i in range(0, len(cells), BATCH)]
    out = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for part in pool.map(lambda c: _open_meteo_chunk(c, start_day, end_day), chunks):
            out.update(part)
    return out


def _openweather(cells, start_day, end_day) -> dict:
    """Fallback: 5-day/3-hour forecast, one call per cell (keep cell count modest)."""
    if not settings.OPENWEATHER_API_KEY:
        raise ProviderError("No fallback weather provider configured.")
    out = {}
    for cell in cells[:80]:
        r = session().get(
            "https://api.openweathermap.org/data/2.5/forecast",
            params={"lat": cell[1], "lon": cell[0], "units": "imperial", "appid": settings.OPENWEATHER_API_KEY},
            timeout=15,
        )
        if r.status_code >= 400:
            raise ProviderError(f"OpenWeather {r.status_code}")
        t, wind, gust, rain, snow, temp, code = [], [], [], [], [], [], []
        for item in r.json().get("list", []):
            for k in range(3):  # spread each 3h bucket over its hours
                t.append(item["dt"] + k * 3600)
                wind.append(item["wind"].get("speed", 0))
                gust.append(item["wind"].get("gust", item["wind"].get("speed", 0)))
                rain.append(item.get("rain", {}).get("3h", 0) / 25.4 / 3)
                snow.append(item.get("snow", {}).get("3h", 0) / 25.4 / 3)
                temp.append(item["main"].get("temp", 0))
                code.append(0)
        out[cell] = {"t": t, "wind": wind, "gust": gust, "rain": rain, "snow": snow, "temp": temp, "code": code}
    return out


# --- MET Norway (api.met.no) ------------------------------------------------
# Free, keyless, global hourly forecast (~2.5 days hourly, then 6-hourly to ~9 days).
# Terms: identify the app in the User-Agent and keep request rates modest.
MET_URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
MET_UA = "TruckWeatherRouter/1.0 https://github.com/Muskansh7/Weather-router"
MS_TO_MPH = 2.23694
MM_TO_IN = 1 / 25.4
SNOW_RATIO = 10  # inches of snow per inch of liquid water (standard 10:1)


def _met_cell(cell) -> dict:
    r = session().get(
        MET_URL,
        params={"lat": f"{cell[1]:.4f}", "lon": f"{cell[0]:.4f}"},
        headers={"User-Agent": MET_UA},
        timeout=15,
    )
    if r.status_code >= 400:
        raise ProviderError(f"MET Norway {r.status_code}")
    hours: dict[int, dict] = {}
    for step in r.json()["properties"]["timeseries"]:
        t = int(datetime.fromisoformat(step["time"].replace("Z", "+00:00")).timestamp())
        d = step["data"]
        inst = d.get("instant", {}).get("details", {})
        if "next_1_hours" in d:
            span, block = 1, d["next_1_hours"]
        elif "next_6_hours" in d:
            span, block = 6, d["next_6_hours"]
        else:
            span, block = 1, {}
        precip_mm_hr = (block.get("details", {}).get("precipitation_amount") or 0) / span
        temp_c = inst.get("air_temperature", 5.0)
        liquid_in = precip_mm_hr * MM_TO_IN
        snowing = temp_c <= 0.5
        row = {
            "wind": (inst.get("wind_speed") or 0) * MS_TO_MPH,
            "gust": (inst.get("wind_speed_of_gust") or inst.get("wind_speed") or 0) * MS_TO_MPH,
            # MET gives liquid-equivalent precipitation; split by temperature.
            "rain": 0.0 if snowing else liquid_in,
            "snow": liquid_in * SNOW_RATIO if snowing else 0.0,
            "temp": temp_c * 9 / 5 + 32,
            "code": 0,
        }
        # MET precipitation covers the period *after* t; our series stores the hour
        # ending at each timestamp, so it lands on t+1h … t+span h.
        for k in range(span):
            hours.setdefault(t + 3600 * k, dict(row))
            hours[t + 3600 * k]["rain"], hours[t + 3600 * k]["snow"] = row["rain"], row["snow"]
    ts = sorted(hours)
    return {
        "t": ts,
        **{k: [hours[x][k] for x in ts] for k in ("wind", "gust", "rain", "snow", "temp", "code")},
    }


def _met_norway(cells, start_day, end_day) -> dict:
    out = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for cell, data in zip(cells, pool.map(_met_cell, cells)):
            out[cell] = data
    return out


# When Open-Meteo reports its (per-IP) quota exhausted, skip it for a while.
_open_meteo_blocked_until = 0.0


def _fetch(cells, start_day, end_day) -> dict:
    global _open_meteo_blocked_until
    if settings.PROVIDER_MODE == "mock":
        from . import mock

        return mock.weather(cells, start_day, end_day)
    errors = []
    if time.time() >= _open_meteo_blocked_until:
        try:
            return _open_meteo(cells, start_day, end_day)
        except Exception as exc:
            if "429" in str(exc):
                _open_meteo_blocked_until = time.time() + 3600
            log.warning("Open-Meteo failed (%s); trying MET Norway", exc)
            errors.append(f"Open-Meteo: {exc}")
    try:
        return _met_norway(cells, start_day, end_day)
    except Exception as exc:
        log.warning("MET Norway failed (%s); trying OpenWeather", exc)
        errors.append(f"MET Norway: {exc}")
    try:
        return _openweather(cells, start_day, end_day)
    except Exception as exc:
        errors.append(f"OpenWeather: {exc}")
    log.error("all weather providers failed: %s", " | ".join(errors))
    raise ProviderError("Weather data is unavailable right now. Please try again in a minute.")


def get_series(points, start: datetime, end: datetime) -> dict[tuple[float, float], Series]:
    """Hourly series covering [start, end] for each snapped grid cell of ``points``."""
    now = datetime.now(timezone.utc)
    last_day = (now + timedelta(days=FORECAST_DAYS - 1)).date()
    start_day = max(start.astimezone(timezone.utc).date(), (now - timedelta(days=1)).date())
    end_day = min(end.astimezone(timezone.utc).date(), last_day)
    cells = sorted({snap(lon, lat) for lon, lat in points})
    if end_day < start_day:
        return {}
    days = [start_day + timedelta(days=i) for i in range((end_day - start_day).days + 1)]

    hourly: dict = {c: {} for c in cells}
    missing = []
    for c in cells:
        parts = cache.get_many([_day_key(c, d) for d in days])
        if len(parts) == len(days):
            for d in days:
                hourly[c][d] = parts[_day_key(c, d)]
        else:
            missing.append(c)
    if missing:
        fetched = _fetch(missing, start_day, end_day)
        to_cache = {}
        for c, h in fetched.items():
            for d in days:
                day_start = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())
                idx = [i for i, t in enumerate(h["t"]) if day_start <= t < day_start + 86400]
                part = {k: [h[k][i] for i in idx] for k in h}
                hourly[c][d] = part
                to_cache[_day_key(c, d)] = part
        cache.set_many(to_cache, CACHE_S)

    out = {}
    for c in cells:
        merged = {k: [] for k in ("t", "wind", "gust", "rain", "snow", "temp", "code")}
        for d in days:
            part = hourly[c].get(d)
            if part:
                for k in merged:
                    merged[k].extend(part[k])
        if merged["t"]:
            out[c] = Series(merged["t"][0], merged["wind"], merged["gust"], merged["rain"], merged["snow"], merged["temp"], merged["code"])
    return out
