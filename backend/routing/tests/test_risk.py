import pytest

from routing.risk import Risk, assess, rain_risk, risk_score, snow_risk, wind_risk, wind_risk_for_load


@pytest.mark.parametrize("mph,expected", [
    (0, Risk.LOW), (24.9, Risk.LOW),
    (25, Risk.MODERATE), (34.9, Risk.MODERATE),
    (35, Risk.HIGH), (44.9, Risk.HIGH),
    (45, Risk.SEVERE), (54.9, Risk.SEVERE),
    (55, Risk.NO_TRAVEL), (80, Risk.NO_TRAVEL),
])
def test_wind_bands(mph, expected):
    assert wind_risk(mph) == expected


@pytest.mark.parametrize("inch,expected", [
    (0, Risk.LOW), (0.099, Risk.LOW),
    (0.10, Risk.MODERATE), (0.249, Risk.MODERATE),
    (0.25, Risk.HIGH), (0.49, Risk.HIGH),
    (0.50, Risk.SEVERE), (1.00, Risk.SEVERE),   # table: Severe 0.50–1.00
    (1.01, Risk.NO_TRAVEL),                     # table: No Travel >1.00
])
def test_rain_bands(inch, expected):
    assert rain_risk(inch) == expected


@pytest.mark.parametrize("inch,expected", [
    (0.49, Risk.LOW), (0.5, Risk.MODERATE), (1.0, Risk.HIGH),
    (2.0, Risk.SEVERE), (3.0, Risk.SEVERE), (3.01, Risk.NO_TRAVEL),
])
def test_snow_bands(inch, expected):
    assert snow_risk(inch) == expected


class TestLoadRules:
    def test_55_is_no_travel_for_empty_truck(self):
        assert wind_risk_for_load(55, 0) == Risk.NO_TRAVEL

    def test_45_to_54_heavy_is_no_travel(self):
        assert wind_risk_for_load(45, 30_001) == Risk.NO_TRAVEL
        assert wind_risk_for_load(54.9, 45_000) == Risk.NO_TRAVEL

    def test_45_to_54_at_exactly_30k_stays_severe(self):
        # Rule says "> 30,000 lb".
        assert wind_risk_for_load(50, 30_000) == Risk.SEVERE

    def test_35_to_44_over_40k_is_severe(self):
        assert wind_risk_for_load(35, 40_001) == Risk.SEVERE
        assert wind_risk_for_load(44.9, 44_000) == Risk.SEVERE

    def test_35_to_44_at_40k_stays_high(self):
        assert wind_risk_for_load(40, 40_000) == Risk.HIGH

    def test_light_wind_never_escalates(self):
        assert wind_risk_for_load(30, 80_000) == Risk.MODERATE


def test_assess_takes_worst_condition_and_names_drivers():
    a = assess(wind_mph=20, rain_in_hr=0.3, snow_in_hr=0.6, load_lbs=10_000)
    assert a.level == Risk.HIGH
    assert a.drivers == ["rain"]


def test_assess_flags_load_escalation():
    a = assess(wind_mph=40, rain_in_hr=0, snow_in_hr=0, load_lbs=42_000)
    assert a.level == Risk.SEVERE and a.load_escalated and a.drivers == ["wind"]


def test_assess_low_has_no_drivers():
    assert assess(5, 0, 0, 0).drivers == []


@pytest.mark.parametrize("w,r,s,load", [
    (10, 0, 0, 0), (30, 0.05, 0, 0), (40, 0.3, 0, 45_000), (50, 0, 0, 35_000),
    (20, 0.25, 0, 0), (20, 1.0, 0, 0), (20, 0, 3.0, 0), (60, 0, 0, 0),
])
def test_continuous_score_agrees_with_level(w, r, s, load):
    level = assess(w, r, s, load).level
    score = risk_score(w, r, s, load)
    assert int(score) == int(level) or (level == Risk.NO_TRAVEL and score == 4.0)
