"""End-to-end API tests against the deterministic mock providers."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from django.test import Client

CHI = {"label": "Chicago, IL", "lat": 41.8781, "lon": -87.6298}
DEN = {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903}


@pytest.fixture
def client():
    return Client()


def post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def plan(client, **over):
    body = {
        "origin": CHI,
        "destination": DEN,
        "departure": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "load_lbs": 42_000,
        "interval_mi": 25,
        **over,
    }
    return post(client, "/api/plan", body)


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"]


def test_geocode(client):
    r = client.get("/api/geocode?q=chic")
    assert r.json()["results"][0]["label"].startswith("Chicago")


def test_plan_shape_and_invariants(client):
    r = plan(client)
    assert r.status_code == 200, r.content
    data = r.json()
    assert len(data["routes"]) == 3
    ranks = sorted(rt["rank"] for rt in data["routes"])
    assert ranks == [1, 2, 3]
    best = next(rt for rt in data["routes"] if rt["id"] == data["recommended_id"])
    assert best["rank"] == 1
    for rt in data["routes"]:
        cps = rt["checkpoints"]
        # Spacing and endpoints.
        assert cps[0]["mile"] == 0
        assert abs(cps[-1]["mile"] - rt["distance_mi"]) < 0.2
        assert all(b["mile"] - a["mile"] <= 25.01 for a, b in zip(cps, cps[1:]))
        # ETAs strictly increase along the route.
        etas = [c["eta_epoch"] for c in cps]
        assert etas == sorted(etas)
        # Miles by level add up to the route length.
        assert abs(sum(rt["miles_by_level"].values()) - rt["distance_mi"]) < 0.5
        assert len(rt["segments"]) == len(cps) - 1
        for cp in cps:
            assert cp["risk"] is not None and 0 <= cp["risk"]["level"] <= 4


def test_recommendation_respects_priority(client):
    data = plan(client).json()
    rs = sorted(data["routes"], key=lambda r: r["rank"])
    keyf = lambda r: (  # noqa: E731
        r["miles_by_level"]["no_travel"] > 0,
        round(r["miles_by_level"]["no_travel"], 1),
        round(r["miles_by_level"]["severe"], 1),
        round(r["miles_by_level"]["high"], 1),
        round(r["avg_risk"], 2),
        r["duration_s"],
    )
    assert [keyf(r) for r in rs] == sorted(keyf(r) for r in rs)
    assert data["recommendation"]


def test_interval_changes_checkpoint_count(client):
    n10 = len(plan(client, interval_mi=10).json()["routes"][0]["checkpoints"])
    n50 = len(plan(client, interval_mi=50).json()["routes"][0]["checkpoints"])
    assert n10 > 4 * n50 - 5


def test_heavier_load_never_lowers_risk(client):
    light = plan(client, load_lbs=5_000).json()
    heavy = plan(client, load_lbs=45_000).json()
    for a, b in zip(light["routes"], heavy["routes"]):
        for ca, cb in zip(a["checkpoints"], b["checkpoints"]):
            assert cb["risk"]["level"] >= ca["risk"]["level"]


def test_hos_toggle_extends_trip(client):
    on = plan(client, hos_enabled=True).json()["routes"][0]
    off = plan(client, hos_enabled=False).json()["routes"][0]
    assert on["duration_s"] > off["duration_s"]  # ~15h drive → break + rest
    assert on["stops"] and not off["stops"]


@pytest.mark.parametrize("over,msg", [
    ({"interval_mi": 15}, "interval_mi"),
    ({"load_lbs": -1}, "load_lbs"),
    ({"load_lbs": 120_000}, "load_lbs"),
    ({"departure": "yesterday"}, "ISO"),
    ({"departure": "2020-01-01T00:00:00Z"}, "past"),
    ({"origin": None}, "required"),
])
def test_validation(client, over, msg):
    r = plan(client, **over)
    assert r.status_code == 400 and msg in r.json()["error"]


def test_heatmap(client):
    data = plan(client).json()
    lines = [rt["geometry"] for rt in data["routes"]]
    r = post(client, "/api/heatmap", {"lines": lines, "load_lbs": 42_000})
    assert r.status_code == 200, r.content
    hm = r.json()
    assert hm["hours"] == 48
    assert 20 < len(hm["cells"]) <= 240
    assert all(len(row) == 49 for row in hm["score"])
    flat = [v for row in hm["score"] for v in row if v is not None]
    assert min(flat) >= 0 and max(flat) <= 4 and max(flat) > 1  # storm shows up


def test_heatmap_rejects_empty(client):
    assert post(client, "/api/heatmap", {"lines": []}).status_code == 400
