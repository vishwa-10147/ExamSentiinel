"""Replay scripted exam sessions through ExamSentinel's real de-duplication and risk rules.

Shows how many raw client signals become recorded events, and what the risk score, tier
and auto-submit violation count would be with and without the de-duplication windows.
Uses the backend's own constants, so the numbers follow the code. Run from the repo root:

    .venv/Scripts/python scripts/paper/dedupe_ablation.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.api.proctoring import (  # noqa: E402
    AUTO_SUBMIT_VIOLATIONS, _DEDUPE_WINDOW_SECONDS, _SECURITY_EVENT_TYPES,
)
from app.services.risk_engine import DEFAULT_RISK_WEIGHTS, RISK_THRESHOLDS  # noqa: E402

FRAME_S = 10      # webcam frame to the server (FaceTracker)
REPEAT_S = 30     # in-browser face check re-reports a persisting problem at most this often


def every(event, start, end, step):
    """One signal every `step` seconds over [start, end)."""
    t, out = start, []
    while t < end:
        out.append((round(t, 3), event))
        t += step
    return out


def burst(event, start, n, gap):
    return [(round(start + i * gap, 3), event) for i in range(n)]


def tab_switch(t):
    # A tab switch fires blur and visibilitychange together.
    return [(t, "TAB_BLUR"), (t, "VISIBILITY_HIDDEN")]


# Each scenario is a list of (seconds, event_type) the client would send in a 60-minute exam.
SCENARIOS = {
    "S1 Honest, restless": (
        tab_switch(600) + tab_switch(2400)                       # two accidental switches
        + burst("RESIZE", 120, 40, 0.05)                         # one window drag (resize is not debounced)
        + every("FACE_NOT_DETECTED", 1500, 1520, FRAME_S)        # leans out of view for 20 s
        + burst("RIGHT_CLICK", 900, 3, 0.4)
    ),
    "S2 Phone held up 60 s": (
        every("PHONE_DETECTED", 1200, 1260, FRAME_S) + tab_switch(300)
    ),
    "S3 Second person for 3 min": (
        every("MULTIPLE_FACES", 1800, 1980, FRAME_S)             # server frames
        + every("MULTIPLE_FACES", 1801, 1980, REPEAT_S)          # in-browser re-reports
    ),
    "S4 Repeated paste attempts": (
        burst("PASTE_ATTEMPT", 700, 6, 0.5) + burst("PASTE_ATTEMPT", 1400, 6, 0.5)
    ),
    "S5 Leaves full screen 4 times": (
        [(t, "FULLSCREEN_EXIT") for t in (400, 1300, 2200, 3100)]
        + tab_switch(400) + tab_switch(1300) + tab_switch(2200) + tab_switch(3100)
    ),
}


def tier(score):
    level = "LOW"
    for name, threshold in RISK_THRESHOLDS.items():
        if score >= threshold:
            level = name
    return level


def replay(signals, dedupe):
    """Same rule as proctoring._is_duplicate: drop a signal if one of its type was recorded within the window."""
    last_recorded, recorded = {}, []
    for t, event in sorted(signals):
        window = _DEDUPE_WINDOW_SECONDS.get(event) if dedupe else None
        if window and event in last_recorded and last_recorded[event] >= t - window:
            continue
        last_recorded[event] = t
        recorded.append(event)
    score = sum(DEFAULT_RISK_WEIGHTS.get(e, 0.0) for e in recorded)
    violations = sum(1 for e in recorded if e in _SECURITY_EVENT_TYPES)
    return len(recorded), score, tier(score), violations


def main():
    rows = []
    print(f"{'Scenario':32} {'raw':>4} | {'rec':>4} {'score':>6} {'tier':9} {'viol':>4} {'auto':>4} | "
          f"{'rec':>4} {'score':>6} {'tier':9} {'viol':>4} {'auto':>4}")
    print(f"{'':32} {'':>4} | {'without de-duplication':^37} | {'with de-duplication':^37}")
    for name, signals in SCENARIOS.items():
        off, on = replay(signals, False), replay(signals, True)
        rows.append((name, len(signals), off, on))
        fmt = lambda r: f"{r[0]:>4} {r[1]:>6.1f} {r[2]:9} {r[3]:>4} {'yes' if r[3] >= AUTO_SUBMIT_VIOLATIONS else 'no':>4}"
        print(f"{name:32} {len(signals):>4} | {fmt(off)} | {fmt(on)}")
    return rows


# Self-check: one phone held for 60 s with a frame every 10 s is two recorded events
# (t=0 and t=40), because the 30 s window counts from the last recorded event.
assert replay(every("PHONE_DETECTED", 0, 60, FRAME_S), True)[0] == 2

if __name__ == "__main__":
    main()
