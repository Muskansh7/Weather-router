"""Route ranking per the assessment's priority list.

1. Fewest Severe miles
2. Fewest High miles
3. Lowest average risk
4. Shortest travel time

No Travel is worse than Severe, so any route with No-Travel miles ranks below
every route without them (fewest No-Travel miles first among those). Miles are
compared at 0.1-mile resolution and average risk at 0.01 so floating-point
noise can't decide a tie.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RouteScore:
    index: int
    no_travel_miles: float
    severe_miles: float
    high_miles: float
    avg_risk: float
    duration_s: float

    def key(self) -> tuple:
        return (
            self.no_travel_miles > 0,
            round(self.no_travel_miles, 1),
            round(self.severe_miles, 1),
            round(self.high_miles, 1),
            round(self.avg_risk, 2),
            self.duration_s,
        )


def rank(scores: list[RouteScore]) -> list[RouteScore]:
    return sorted(scores, key=RouteScore.key)


def _hours(seconds: float) -> str:
    h, m = divmod(round(seconds / 60), 60)
    return f"{h}h {m:02d}m"


def explain(best: RouteScore, runner_up: RouteScore | None, names: dict[int, str]) -> str:
    """One human-readable sentence on *why* the winner beat the runner-up."""
    name = names[best.index]
    if runner_up is None:
        return f"{name} is the only route available."
    other = names[runner_up.index]
    if best.no_travel_miles > 0:
        return (
            f"Every route crosses No-Travel conditions at this departure time. {name} has the least "
            f"({best.no_travel_miles:.0f} mi). Consider delaying departure."
        )
    if runner_up.no_travel_miles > 0:
        return f"{name} avoids the No-Travel conditions on {other} ({runner_up.no_travel_miles:.0f} mi)."
    steps = [
        ("Severe", best.severe_miles, runner_up.severe_miles, "mi"),
        ("High", best.high_miles, runner_up.high_miles, "mi"),
    ]
    tied = []
    for label, a, b, unit in steps:
        if round(a, 1) < round(b, 1):
            prefix = f"Ties {other} on {', '.join(tied)}; " if tied else ""
            return f"{prefix}{name} has fewer {label} miles ({a:.0f} vs {b:.0f} {unit} on {other})."
        tied.append(f"{label.lower()} miles")
    if round(best.avg_risk, 2) < round(runner_up.avg_risk, 2):
        return (
            f"Ties {other} on severe and high miles; {name} has lower average risk "
            f"({best.avg_risk:.2f} vs {runner_up.avg_risk:.2f})."
        )
    return (
        f"Same weather risk as {other}; {name} is faster "
        f"({_hours(best.duration_s)} vs {_hours(runner_up.duration_s)})."
    )
