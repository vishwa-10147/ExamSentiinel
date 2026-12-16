"""How sensitive are the risk tiers to the expert-set weights?

Replays dedupe_ablation.py's scenarios (with de-duplication, as deployed) while the weights change:
  - one at a time: each weight used by a scenario x0.75 and x1.25;
  - all at once: every weight drawn independently from [0.75, 1.25] x its value, 10 000 trials.
It reports how often each scenario keeps its tier, and how often the one consequential threshold
(MEDIUM, which opens a review case) gives the same answer. Auto-submission counts events, not
weights, so it cannot change here. Run from the repo root:

    .venv/Scripts/python scripts/paper/weight_sensitivity.py
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dedupe_ablation import SCENARIOS, _DEDUPE_WINDOW_SECONDS, tier  # noqa: E402
from app.services.risk_engine import DEFAULT_RISK_WEIGHTS, RISK_THRESHOLDS  # noqa: E402

REVIEW = RISK_THRESHOLDS["MEDIUM"]


def recorded(signals):
    """De-duplicated events, the same rule as dedupe_ablation.replay(dedupe=True)."""
    last, out = {}, []
    for t, event in sorted(signals):
        window = _DEDUPE_WINDOW_SECONDS.get(event)
        if window and event in last and last[event] >= t - window:
            continue
        last[event] = t
        out.append(event)
    return out


def score(events, weights):
    return sum(weights.get(e, 0.0) for e in events)


def main(trials=10_000, seed=7):
    rng = random.Random(seed)
    print(f"{'Scenario':30} {'score':>6} {'tier':8} {'1-at-a-time same tier':>22} {'random: same tier':>18} {'same review':>12}")
    for name, signals in SCENARIOS.items():
        ev = recorded(signals)
        base = score(ev, DEFAULT_RISK_WEIGHTS)
        base_tier, base_review = tier(base), base >= REVIEW
        used = sorted(set(ev) & set(DEFAULT_RISK_WEIGHTS))
        one = [tier(score(ev, {**DEFAULT_RISK_WEIGHTS, k: DEFAULT_RISK_WEIGHTS[k] * f})) == base_tier
               for k in used for f in (0.75, 1.25)]
        same_tier = same_review = 0
        for _ in range(trials):
            w = {k: v * rng.uniform(0.75, 1.25) for k, v in DEFAULT_RISK_WEIGHTS.items()}
            s = score(ev, w)
            same_tier += tier(s) == base_tier
            same_review += (s >= REVIEW) == base_review
        print(f"{name:30} {base:6.1f} {base_tier:8} {sum(one):>12}/{len(one):<9} "
              f"{same_tier / trials:>17.1%} {same_review / trials:>12.1%}")


# Self-check: unchanged weights reproduce the ablation's deployed score for S1 (10.5).
assert score(recorded(SCENARIOS["S1 Honest, restless"]), DEFAULT_RISK_WEIGHTS) == 10.5

if __name__ == "__main__":
    main()
