"""Provider adapters, exercised with canned HTTP responses (no network)."""
from datetime import datetime, timedelta, timezone

import pytest

from routing.services import directions, weather
from routing.services.http import ProviderError


class FakeResp:
    def __init__(self, payload, status=200):
        self._p, self.status_code, self.text = payload, status, str(payload)

    def json(self):
        return self._p


def ors_feature(coords, step_durations):
    steps, n = [], len(coords) - 1
    per = n // len(step_durations)
    for k, d in enumerate(step_durations):
        a, b = k * per, (n if k == len(step_durations) - 1 else (k + 1) * per)
        steps.append({"way_points": [a, b], "duration": d, "distance": 1000, "name": f"I-{80 + k}"})
    return {"geometry": {"coordinates": coords}, "properties": {"segments": [{"steps": steps}]}}


@pytest.fixture
def live(settings):
    from django.core.cache import cache

    cache.clear()  # routes/weather/geocode results are cached between calls
    settings.PROVIDER_MODE = "live"
    settings.ORS_API_KEY = "test-key"


def test_ors_parsing_and_truck_speed_cap(live, monkeypatch):
    coords = [[-90 + i * 0.1, 40.0] for i in range(11)]  # ~52 mi
    feat = ors_feature(coords, [600, 600])  # 20 min for 52 mi = way too fast → capped at 65 mph

    class S:
        def post(self, url, json, headers, timeout):
            assert "driving-hgv" in url and headers["Authorization"] == "test-key"
            assert json["options"]["vehicle_type"] == "hgv"
            return FakeResp({"features": [feat]})

    monkeypatch.setattr(directions, "session", lambda: S())
    [r] = directions._ors_route([(-90, 40), (-89, 40)], 40_000)
    assert r.provider == "openrouteservice-hgv"
    assert abs(r.duration_s - r.distance_mi / 65 * 3600) < 1
    assert r.summary.startswith("I-")


def test_via_point_alternatives_fill_to_three(live, monkeypatch):
    def fake_engine(points, load, alternatives=False):
        o, d = points[0], points[-1]
        if len(points) == 2:  # only one native route
            return [directions._finalize([o, d], [3600.0], "fake")]
        via = points[1]
        return [directions._finalize([o, via, d], [2400.0, 2400.0], "fake")]

    monkeypatch.setattr(directions, "_ors_route", fake_engine)
    routes = directions.get_routes({"lon": -90, "lat": 40}, {"lon": -88, "lat": 40}, 0)
    assert len(routes) == 3
    assert routes[1].via and routes[2].via
    # Distinct sides of the corridor.
    assert (routes[1].via[1] - 40) * (routes[2].via[1] - 40) < 0


def test_ors_failure_falls_back_to_osrm(live, monkeypatch):
    def boom(*a, **k):
        raise ProviderError("ORS 503: down", status=503)

    calls = []

    def osrm(points, load, alternatives=False):
        calls.append(len(points))
        o, d = points[0], points[-1]
        mid = points[1] if len(points) == 3 else ((o[0] + d[0]) / 2, o[1])
        return [directions._finalize([o, mid, d], [1800.0, 1800.0], "osrm-car")]

    monkeypatch.setattr(directions, "_ors_route", boom)
    monkeypatch.setattr(directions, "_osrm_route", osrm)
    routes = directions.get_routes({"lon": -90, "lat": 40}, {"lon": -88, "lat": 40}, 0)
    assert routes[0].provider == "osrm-car" and calls[0] == 2


def test_open_meteo_parsing_and_time_semantics(live, monkeypatch):
    from django.core.cache import cache

    cache.clear()
    now = datetime.now(timezone.utc)
    day0 = now.date()
    t0 = int(datetime(day0.year, day0.month, day0.day, tzinfo=timezone.utc).timestamp())
    n = 48
    payload = {"hourly": {
        "time": [t0 + 3600 * i for i in range(n)],
        "wind_speed_10m": [float(i) for i in range(n)],   # wind = hour index
        "wind_gusts_10m": [0.0] * n,
        "rain": [0.01 * i for i in range(n)],             # rain for hour ending at i
        "showers": [0.0] * n,
        "snowfall": [0.0] * n,
        "temperature_2m": [32.0] * n,
        "weather_code": [61] * n,
    }}

    class S:
        def get(self, url, params, timeout):
            assert params["wind_speed_unit"] == "mph" and params["precipitation_unit"] == "inch"
            return FakeResp(payload)

    monkeypatch.setattr(weather, "session", lambda: S())
    series = weather.get_series([(-90.04, 40.01)], now, now + timedelta(hours=20))
    s = series[(-90.0, 40.0)]
    at = s.at(t0 + 5.5 * 3600)
    assert at["wind_mph"] == 5.5             # interpolated
    assert at["rain_in_hr"] == 0.06          # hour ending 06:00
    assert s.at(t0 - 7200) is None           # outside window


def test_ors_uses_new_heigit_endpoint(live, monkeypatch):
    seen = {}

    class S:
        def post(self, url, json, headers, timeout):
            seen["url"] = url
            return FakeResp({"features": [ors_feature([[-90, 40], [-89.9, 40]], [60])]})

    monkeypatch.setattr(directions, "session", lambda: S())
    directions._ors_route([(-90, 40), (-89.9, 40)], 0)
    assert seen["url"].startswith("https://api.heigit.org/openrouteservice/v2/directions/driving-hgv")


def test_geocode_falls_back_to_open_meteo_and_keeps_key_out_of_url(live, monkeypatch):
    from django.core.cache import cache

    from routing.services import geocode

    cache.clear()
    calls = []

    class S:
        def get(self, url, params=None, headers=None, timeout=None):
            calls.append((url, params, headers))
            if "pelias" in url:
                assert "api_key" not in (params or {}) and headers["Authorization"] == "test-key"
                return FakeResp({"error": "down"}, status=503).raise_()
            return FakeResp({"results": [
                {"name": "Paris", "admin1": "Île-de-France", "country_code": "FR", "latitude": 48.85, "longitude": 2.35, "population": 2_000_000},
                {"name": "Paris", "admin1": "Texas", "admin1_code": "TX", "country_code": "US", "latitude": 33.66, "longitude": -95.55, "population": 25_000},
            ]})

    def raise_(self):
        raise RuntimeError("503")

    FakeResp.raise_ = raise_
    FakeResp.raise_for_status = lambda self: None if self.status_code < 400 else raise_(self)
    monkeypatch.setattr(geocode, "session", lambda: S())
    res = geocode.search("Paris, TX", 3)
    assert res[0]["label"] == "Paris, Texas, US"          # US + state hint ranks first
    assert calls[-1][1]["name"] == "Paris"                 # text after the comma dropped


def test_rate_limit_stops_extra_via_calls_and_routes_are_cached(live, monkeypatch):
    calls = []

    def engine(points, load, alternatives=False):
        calls.append(len(points))
        o, d = points[0], points[-1]
        if len(points) == 2:
            return [directions._finalize([o, d], [3600.0], "fake")]
        raise ProviderError("ORS 429: rate limited", status=429)

    monkeypatch.setattr(directions, "_ors_route", engine)
    a = directions.get_routes({"lon": -90, "lat": 40}, {"lon": -88, "lat": 40}, 0)
    assert len(a) == 1 and 1 <= calls.count(3) <= 2  # stopped within the first pair
    n = len(calls)
    directions.get_routes({"lon": -90, "lat": 40}, {"lon": -88, "lat": 40}, 0)
    assert len(calls) == n                          # second plan served from cache


def test_met_norway_fallback_when_open_meteo_quota_exhausted(live, monkeypatch):
    from django.core.cache import cache

    cache.clear()
    weather._open_meteo_blocked_until = 0.0
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    steps = []
    for h in range(6):
        steps.append({
            "time": (now + timedelta(hours=h)).isoformat().replace("+00:00", "Z"),
            "data": {
                "instant": {"details": {"wind_speed": 20.0, "air_temperature": -3.0}},  # 20 m/s, freezing
                "next_1_hours": {"details": {"precipitation_amount": 2.54}},            # 0.1 in liquid
            },
        })
    calls = []

    class S:
        def get(self, url, params=None, headers=None, timeout=None):
            calls.append(url)
            if "open-meteo" in url:
                return FakeResp({"reason": "Daily API request limit exceeded"}, status=429)
            assert "api.met.no" in url and "TruckWeatherRouter" in headers["User-Agent"]
            return FakeResp({"properties": {"timeseries": steps}})

    monkeypatch.setattr(weather, "session", lambda: S())
    series = weather.get_series([(-90.0, 40.0)], now, now + timedelta(hours=4))
    s = series[(-90.0, 40.0)]
    at = s.at(now.timestamp() + 2 * 3600)
    assert abs(at["wind_mph"] - 44.7) < 0.2        # m/s → mph
    assert at["rain_in_hr"] == 0 and abs(at["snow_in_hr"] - 1.0) < 0.01   # 0.1 in liquid → 1 in snow
    # Second fetch skips Open-Meteo while it is marked over quota.
    cache.clear()
    n_om = sum("open-meteo" in c for c in calls)
    weather.get_series([(-91.0, 41.0)], now, now + timedelta(hours=4))
    assert sum("open-meteo" in c for c in calls) == n_om
    weather._open_meteo_blocked_until = 0.0
