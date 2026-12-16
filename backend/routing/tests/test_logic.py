from routing import geo, hos
from routing.planner import checkpoint_miles
from routing.recommend import RouteScore, explain, rank


def S(i, nt=0, sev=0, high=0, avg=0.0, dur=3600):
    return RouteScore(i, nt, sev, high, avg, dur)


class TestRanking:
    def test_fewest_severe_wins_even_if_slower(self):
        assert rank([S(0, sev=10, dur=100), S(1, sev=0, dur=999)])[0].index == 1

    def test_high_miles_break_severe_tie(self):
        assert rank([S(0, sev=5, high=30), S(1, sev=5, high=10)])[0].index == 1

    def test_avg_risk_breaks_high_tie(self):
        assert rank([S(0, avg=1.2), S(1, avg=0.8)])[0].index == 1

    def test_time_breaks_full_tie(self):
        assert rank([S(0, dur=5000), S(1, dur=4000)])[0].index == 1

    def test_no_travel_ranks_below_severe(self):
        assert rank([S(0, nt=1, sev=0), S(1, sev=200)])[0].index == 1

    def test_float_noise_does_not_decide(self):
        # 0.04 mi of difference rounds away; falls through to time.
        assert rank([S(0, sev=10.01, dur=100), S(1, sev=10.04, dur=50)])[0].index == 1

    def test_explanations(self):
        names = {0: "Route A", 1: "Route B"}
        assert "fewer Severe miles" in explain(S(0, sev=0), S(1, sev=12), names)
        assert "faster" in explain(S(0, dur=3600), S(1, dur=7200), names)
        assert "No-Travel" in explain(S(0), S(1, nt=5), names)
        assert "delaying" in explain(S(0, nt=3), S(1, nt=9), names)


class TestHOS:
    H = 3600

    def test_short_trip_unchanged(self):
        assert hos.elapsed_seconds(5 * self.H) == 5 * self.H

    def test_break_after_eight_hours(self):
        assert hos.elapsed_seconds(9 * self.H) == 9 * self.H + 1800

    def test_rest_after_eleven_hours(self):
        # 11h drive + 30m break + 10h rest + 1h drive
        assert hos.elapsed_seconds(12 * self.H) == 12 * self.H + 1800 + 10 * self.H

    def test_exactly_eleven_hours_needs_no_rest(self):
        assert hos.elapsed_seconds(11 * self.H) == 11 * self.H + 1800

    def test_disabled(self):
        assert hos.elapsed_seconds(20 * self.H, enabled=False) == 20 * self.H

    def test_monotonic(self):
        vals = [hos.elapsed_seconds(m * 60) for m in range(0, 40 * 60, 7)]
        assert vals == sorted(vals)

    def test_stops_listed(self):
        kinds = [s["type"] for s in hos.stops(23 * self.H)]
        assert kinds == ["break", "rest", "break", "rest"]


class TestCheckpoints:
    def test_includes_start_and_destination(self):
        assert checkpoint_miles(60.0, 25) == [0, 25, 50, 60.0]

    def test_exact_multiple_has_no_duplicate(self):
        assert checkpoint_miles(50.0, 25) == [0, 25, 50]

    def test_ten_mile_spacing(self):
        assert len(checkpoint_miles(101, 10)) == 12


class TestGeo:
    def test_haversine_chicago_denver(self):
        d = geo.haversine_mi((-87.6298, 41.8781), (-104.9903, 39.7392))
        assert 910 < d < 925

    def test_interpolate_midpoint(self):
        line = [(0.0, 0.0), (0.0, 1.0)]
        cum = geo.cumulative_miles(line)
        x, y = geo.interpolate(line, cum, cum[-1] / 2)
        assert abs(y - 0.5) < 1e-9

    def test_simplify_keeps_ends_and_drops_collinear(self):
        line = [(0.0, i / 100) for i in range(101)]
        out = geo.simplify(line)
        assert out[0] == line[0] and out[-1] == line[-1] and len(out) == 2

    def test_overlap(self):
        a = [(0.0, i / 10) for i in range(11)]
        b = [(0.0001, i / 10) for i in range(11)]
        c = [(1.0, i / 10) for i in range(11)]
        assert geo.overlap_ratio(a, b) > 0.95
        assert geo.overlap_ratio(a, c) == 0
