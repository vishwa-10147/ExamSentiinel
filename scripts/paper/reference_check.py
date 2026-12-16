"""Judge every practice-bank reference solution on the real engine and summarise the verdicts.

Same path as backend/tests/test_sandbox_engine.py::test_reference_solution_passes_on_the_engine,
plus timings. Needs the Piston container (docker compose -f docker-compose.piston.yml up -d).
Run from the repo root:  .venv/Scripts/python scripts/paper/reference_check.py
"""
import asyncio
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.models.practice import JudgeMode, Verdict  # noqa: E402
from app.services import practice_judge  # noqa: E402
from app.services.practice_judge import JudgeCase  # noqa: E402
from practice_bank import PROBLEMS  # noqa: E402
from seed_practice import build_cases  # noqa: E402


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q / 100 * (len(xs) - 1))))]


async def main():
    rows = []
    for p in PROBLEMS:
        mode = p.get("judge_mode", JudgeMode.FUNCTION)
        problem = SimpleNamespace(
            slug=p["slug"], judge_mode=mode, function_spec=p.get("spec"), sql_schema=p.get("sql_schema"),
            compare_mode=p.get("compare", "exact"), checker=p.get("checker"),
            time_limit_ms=p.get("time_limit_ms", 2000), memory_limit_mb=256,
        )
        cases = [JudgeCase(c.input_data, c.expected_output, c.is_sample) for c in build_cases(p)]
        language = "sql" if mode == JudgeMode.SQL else "python"
        t0 = time.perf_counter()
        out = await practice_judge.judge(problem, language, p["reference"].strip() + "\n", cases)
        wall = (time.perf_counter() - t0) * 1000
        rows.append((p["slug"], language, out.verdict, len(cases), out.passed_count, wall))
        if out.verdict != Verdict.ACCEPTED:
            print("NOT ACCEPTED:", p["slug"], out.verdict, out.error or out.compile_output)

    print(f"\nproblems {len(rows)}  verdicts {dict(Counter(r[2].value for r in rows))}")
    for lang in ("python", "sql"):
        sub = [r for r in rows if r[1] == lang]
        if not sub:
            continue
        walls, cases = [r[5] for r in sub], [r[3] for r in sub]
        print(f"{lang:7} problems {len(sub):4}  accepted {sum(r[2] == Verdict.ACCEPTED for r in sub):4}  "
              f"test cases {sum(cases):5} (median {statistics.median(cases):.0f}/problem, passed {sum(r[4] for r in sub)})  "
              f"judge wall time median {statistics.median(walls):.0f} ms  p95 {pct(walls, 95):.0f} ms  max {max(walls):.0f} ms")


if __name__ == "__main__":
    asyncio.run(main())
