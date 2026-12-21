"""Reproducible measurements behind docs/algorithm.md.

    uv run python scripts/benchmark.py          # Markdown tables on stdout
    uv run python scripts/benchmark.py --json   # the same numbers as JSON

What is measured:

* the funnel (layouts enumerated, overloaded, rough-screened, candidates,
  finalists) and wall-clock time for every built-in preset at the demo budget;
* the rank correlation (Spearman) between the closed-form estimate and the
  one-replication rough simulation over the screened set — this is the
  quantity that justifies using the estimate to decide what to simulate;
* for the two smallest presets, how the funnel's finalists compare with
  exhaustive rough simulation of *every* feasible layout (the ideal the
  screening heuristic approximates).
"""

from __future__ import annotations

import json
import math
import sys
import time
from typing import Any

from toilet_research import (
    BUDGET_PROFILES,
    PRESETS,
    Layout,
    Scenario,
    SimBudget,
    enumerate_layouts,
    screen_set,
    solve,
)
from toilet_research.analytic import Estimator
from toilet_research.simulate import StreamCache, period_objective, simulate_period


def spearman(xs: list[float], ys: list[float]) -> float:
    """Spearman rank correlation with average ranks for ties."""

    def ranks(v: list[float]) -> list[float]:
        order = sorted(range(len(v)), key=lambda i: v[i])
        out = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                out[order[k]] = avg
            i = j + 1
        return out

    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    if vx == 0 or vy == 0:
        return float("nan")
    return cov / math.sqrt(vx * vy)


def rough_score(layout: Layout, tide: list[int], scenario: Scenario, cache: StreamCache) -> float:
    """One replication per period, weighted like the solver's rough stage."""
    weights = scenario.demand.weights()
    total = 0.0
    for p, w in enumerate(weights):
        run = simulate_period(layout, tide[p], cache.get(p, 0), scenario, detail=False)
        val = period_objective(run)
        if not math.isfinite(val):
            return float("inf")
        total += w * val
    return total


def screening(scenario: Scenario, budget: SimBudget) -> dict[str, Any]:
    """Reproduce the screening stage and measure how well the estimate ranks it."""
    layouts = enumerate_layouts(scenario.space, scenario.policies)
    est = Estimator(scenario)
    t0 = time.perf_counter()
    screened = []
    for layout in layouts:
        score, tide, _ = est.layout(layout)
        screened.append((layout, score, tide))
    t_est = time.perf_counter() - t0
    screened.sort(key=lambda it: it[1])
    stable = [it for it in screened if it[1] < math.inf]
    picks = screen_set(
        len(stable),
        [it[0].male_stalls for it in stable],
        [it[0].tidal_stalls for it in stable],
        budget.screen_frac,
        budget.screen_min,
        budget.screen_max,
    )
    cache = StreamCache(scenario, budget.seed)
    t0 = time.perf_counter()
    pool = []
    for i in picks:
        layout, analytic, tide = stable[i]
        pool.append((layout, analytic, rough_score(layout, tide, scenario, cache)))
    t_rough = time.perf_counter() - t0
    finite = [(a, r) for _, a, r in pool if math.isfinite(r)]
    rho = spearman([a for a, _ in finite], [r for _, r in finite]) if len(finite) >= 3 else float("nan")
    return {
        "layouts": len(layouts),
        "overloaded": len(layouts) - len(stable),
        "rough": len(pool),
        "t_est": t_est,
        "t_rough": t_rough,
        "rho": rho,
    }


def exhaustive(scenario: Scenario, budget: SimBudget) -> list[tuple[Layout, float]]:
    """One-replication rough score for every feasible layout, best first.

    Each layout is simulated with the tide assignment the estimator picked for
    it, exactly as the funnel's rough stage does, so the comparison is fair.
    """
    cache = StreamCache(scenario, budget.seed)
    est = Estimator(scenario)
    scored = []
    for layout in enumerate_layouts(scenario.space, scenario.policies):
        _, tide, _ = est.layout(layout)
        val = rough_score(layout, tide, scenario, cache)
        if math.isfinite(val):
            scored.append((layout, val))
    scored.sort(key=lambda it: it[1])
    return scored


def measurements() -> dict[str, Any]:
    out: dict[str, Any] = {"funnel": [], "timings": [], "exhaustive": []}
    for name, scenario in PRESETS.items():
        budget = BUDGET_PROFILES["demo"]
        s = screening(scenario, budget)
        t0 = time.perf_counter()
        sol = solve(scenario, budget)
        t_solve = time.perf_counter() - t0
        out["funnel"].append({
            "preset": name, "layouts": s["layouts"], "overloaded": s["overloaded"],
            "rough": s["rough"], "candidates": len(sol.candidates),
            "finalists": len(sol.ranking), "rho": s["rho"],
        })
        out["timings"].append({
            "preset": name, "t_est": s["t_est"], "t_rough": s["t_rough"], "t_solve": t_solve,
            "best": sol.best.layout.code(), "best_score": sol.best.score,
            "total_hours": sol.best.wait_total_seconds / 3600.0,
        })

    # Exhaustive check on the two smallest presets (default budget).
    for name in ("night-market", "mall"):
        scenario = PRESETS[name]
        budget = SimBudget()
        t0 = time.perf_counter()
        sol = solve(scenario, budget)
        t_funnel = time.perf_counter() - t0
        t0 = time.perf_counter()
        ranked = exhaustive(scenario, budget)
        t_all = time.perf_counter() - t0
        top = [l.code() for l, _ in ranked[: len(sol.ranking)]]
        finalists = [r.layout.code() for r in sol.ranking]
        overlap = len(set(top) & set(finalists))
        best_rough_code = ranked[0][0].code()
        funnel_best_rough_rank = next(
            (i + 1 for i, (l, _) in enumerate(ranked) if l.code() == sol.best.layout.code()), None
        )
        out["exhaustive"].append({
            "preset": name, "feasible": len(ranked), "t_funnel": t_funnel, "t_exhaustive": t_all,
            "top": top, "finalists": finalists, "overlap": overlap,
            "exhaustive_best": best_rough_code, "funnel_best": sol.best.layout.code(),
            "funnel_best_rough_rank": funnel_best_rough_rank,
            "funnel_best_score": sol.best.score, "exhaustive_best_rough_score": ranked[0][1],
        })
    return out


def main(argv: list[str]) -> int:
    data = measurements()
    if "--json" in argv:
        print(json.dumps(data, indent=2))
        return 0

    print("## Funnel (demo budget)\n")
    print("| preset | layouts | overloaded | rough | candidates | finalists | Spearman rho (estimate vs rough) |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for f in data["funnel"]:
        rho = "—" if not math.isfinite(f["rho"]) else f"{f['rho']:.3f}"
        print(f"| {f['preset']} | {f['layouts']} | {f['overloaded']} | {f['rough']} | {f['candidates']} | {f['finalists']} | {rho} |")

    print("\n## Timings (demo budget, sequential)\n")
    print("| preset | analytic screening (s) | rough screening (s) | full solve (s) | best layout | best mean wait | total wait (person-h/day) |")
    print("|---|---:|---:|---:|---|---:|---:|")
    for p in data["timings"]:
        print(f"| {p['preset']} | {p['t_est']:.2f} | {p['t_rough']:.2f} | {p['t_solve']:.2f} | `{p['best']}` | {p['best_score']:.1f} s | {p['total_hours']:.2f} |")

    print("\n## Funnel vs exhaustive rough screening (default budget)\n")
    for e in data["exhaustive"]:
        print(f"### {e['preset']}\n")
        print(f"- feasible layouts: {e['feasible']} (funnel solve {e['t_funnel']:.2f} s, exhaustive rough {e['t_exhaustive']:.2f} s)")
        print(f"- exhaustive-rough top-{len(e['top'])}: {' '.join('`' + c + '`' for c in e['top'])}")
        print(f"- funnel finalists: {' '.join('`' + c + '`' for c in e['finalists'])}")
        print(f"- overlap: {e['overlap']} of {len(e['top'])}")
        print(f"- exhaustive-rough best `{e['exhaustive_best']}` (rough {e['exhaustive_best_rough_score']:.2f} s); funnel best `{e['funnel_best']}` (rough rank {e['funnel_best_rough_rank']}, final mean wait {e['funnel_best_score']:.2f} s)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
