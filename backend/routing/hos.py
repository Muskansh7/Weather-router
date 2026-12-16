"""Hours-of-Service timing (simplified FMCSA property-carrying rules).

Weather is sampled at the truck's *arrival time* at each checkpoint, so on long
routes the mandatory stops materially shift those times:

* 30-minute break after 8 hours of driving
* 10-hour off-duty rest after 11 hours of driving (resets both clocks)

``elapsed_seconds(drive_s)`` converts accumulated driving time into wall-clock
time since departure. It can be disabled (``enabled=False``) from the UI.
"""
from __future__ import annotations

BREAK_AFTER_S = 8 * 3600
BREAK_S = 30 * 60
SHIFT_DRIVE_S = 11 * 3600
REST_S = 10 * 3600


def elapsed_seconds(drive_s: float, enabled: bool = True) -> float:
    if not enabled or drive_s <= 0:
        return max(0.0, drive_s)
    full_shifts, rem = divmod(drive_s, SHIFT_DRIVE_S)
    # A shift ending exactly at the destination doesn't need the rest afterwards.
    if rem == 0 and full_shifts > 0:
        full_shifts -= 1
        rem = SHIFT_DRIVE_S
    per_shift = SHIFT_DRIVE_S + BREAK_S + REST_S
    t = full_shifts * per_shift
    t += rem + (BREAK_S if rem > BREAK_AFTER_S else 0)
    return t


def stops(total_drive_s: float, enabled: bool = True) -> list[dict]:
    """Where the mandatory stops fall, as offsets of driving time."""
    if not enabled:
        return []
    out = []
    shift_start = 0.0
    while True:
        brk = shift_start + BREAK_AFTER_S
        if brk >= total_drive_s:
            break
        out.append({"type": "break", "drive_s": brk, "duration_s": BREAK_S})
        rest = shift_start + SHIFT_DRIVE_S
        if rest >= total_drive_s:
            break
        out.append({"type": "rest", "drive_s": rest, "duration_s": REST_S})
        shift_start = rest
    return out
