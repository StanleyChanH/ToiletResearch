"""Reproducible sensitivity study: the results reported in docs/results.md.

    uv run python scripts/sensitivity.py           # default profile, ~1 min; reproduces results/*.csv
    uv run python scripts/sensitivity.py --quick   # quick profile, ~40 s; for exploration, not the committed CSVs

Writes (deterministically, sorted rows):

    results/sensitivity.csv             one row per (experiment, setting)
    results/benchmark.csv               funnel sizes, timings, Spearman rho per preset
    results/exhaustive.csv              funnel vs exhaustive one-replication screening
    docs/figures/sensitivity.svg        the women's-share sweep: waiting time and fixture mix
    docs/figures/rho.svg                estimate-vs-rough Spearman rho per preset

Every number in a table is produced here; nothing is typed by hand.  A sweep
uses one seed for all its runs (common random numbers), so its variants are
compared on the same visitors.
"""

from __future__ import annotations

import csv
import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from toilet_research import (
    BUDGET_PROFILES,
    PRESETS,
    Scenario,
    SimBudget,
    solve,
)

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FIGURES = ROOT / "docs" / "figures"


def run(
    experiment: str,
    setting: str,
    value: float,
    scenario: Scenario,
    budget: SimBudget,
    saving_pct: float | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    sol = solve(scenario, budget)
    elapsed = time.perf_counter() - t0
    best = sol.best
    total_w = sum(p.hours * p.rate_per_min for p in scenario.demand.periods)
    return {
        "experiment": experiment,
        "setting": setting,
        "value": value,
        "best_layout": best.layout.code(),
        "urinals": best.layout.urinals,
        "men_stalls": best.layout.male_stalls,
        "women_stalls": best.layout.female_stalls,
        "shared_stalls": best.layout.shared_stalls,
        "tidal_stalls": best.layout.tidal_stalls,
        "wait_total_hours": round(best.wait_total_seconds / 3600.0, 4),
        "wait_mean_seconds": round(best.score, 4),
        "wait_mean_male": round(best.wait_mean_male, 4),
        "wait_mean_female": round(best.wait_mean_female, 4),
        "saving_pct": "" if saving_pct is None else round(saving_pct, 2),
        "share_women": round(
            sum(p.hours * p.rate_per_min * p.female_share for p in scenario.demand.periods) / total_w, 4
        ),
        "seed": budget.seed,
        "time_seconds": round(elapsed, 2),
    }


def with_female_share(scenario: Scenario, share: float) -> Scenario:
    """The same day, with the women's share set to ``share`` in every period."""
    periods = tuple(replace(p, female_share=share) for p in scenario.demand.periods)
    return scenario.with_(demand=replace(scenario.demand, periods=periods))


# --------------------------------------------------------------------------- #
# Sweeps
# --------------------------------------------------------------------------- #


def sweep_female_share(base: Scenario, budget: SimBudget) -> list[dict[str, Any]]:
    """Q1: who gets the floor as the crowd turns female-heavy?"""
    return [
        run("women_share_%", str(pct), pct, with_female_share(base, pct / 100.0), budget)
        for pct in (20, 30, 40, 50, 60, 70, 80)
    ]


def sweep_ratio(base: Scenario, budget: SimBudget) -> list[dict[str, Any]]:
    """Q2: how does the stall-to-urinal area ratio change the mix?"""
    return [
        run("stall_ratio", str(ratio), ratio, base.with_(space=replace(base.space, stall_per_urinal=ratio)), budget)
        for ratio in (2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0)
    ]


def sweep_flexibility(base: Scenario, budget: SimBudget) -> list[dict[str, Any]]:
    """Q3: what are shared and tidal stalls worth, in person-hours a day?"""
    rows = []
    base_hours = None
    for name, shared, tidal in (
        ("fixed", False, False), ("shared_only", True, False), ("tidal_only", False, True), ("both", True, True)
    ):
        # compare policies as such, not "whichever policies the preset happens to allow"
        S = base.with_(policies=replace(base.policies, allow_shared=shared, allow_tidal=tidal))
        b = replace(budget, screen_frac=1.0, screen_min=5000, screen_max=20000) if name == "tidal_only" else budget
        r = run("flexibility", name, int(shared) + 2 * int(tidal), S, b)
        if base_hours is None:
            base_hours = r["wait_total_hours"]
        r["saving_pct"] = round(100.0 * (base_hours - r["wait_total_hours"]) / base_hours, 2) if base_hours else 0.0
        rows.append(r)
    return rows


def sweep_scenarios(budget: SimBudget) -> list[dict[str, Any]]:
    """Q4: the recommended layout for every built-in scenario (same seed for all)."""
    return [run("scenario", name, i, scenario, budget) for i, (name, scenario) in enumerate(PRESETS.items())]


# --------------------------------------------------------------------------- #
# A very small SVG chart, no dependencies
# --------------------------------------------------------------------------- #


def svg_share_chart(rows: list[dict[str, Any]], path: Path) -> None:
    """Two stacked panels: total wait and the fixture mix across the women's-share sweep."""
    W, H = 720, 372
    left, right = 58, 24
    top, panel_h = 34, 120
    p2 = top + panel_h + 58
    xs = [r["value"] for r in rows]
    x0, x1 = min(xs), max(xs)
    hmax = max(r["wait_total_hours"] for r in rows) * 1.12 or 1.0
    cmax = max(r["urinals"] + r["men_stalls"] + r["women_stalls"] + r["shared_stalls"] + r["tidal_stalls"] for r in rows) or 1

    def x(v: float) -> float:
        return left + (W - left - right) * (v - x0) / (x1 - x0)

    def y(v: float) -> float:
        return top + panel_h * (1 - v / hmax)

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="Shopping mall, budget 30: total waiting time and fixture mix by women\'s share">']
    s.append('<text x="58" y="16" font-family="sans-serif" font-size="13" fill="#1a1c1e">Shopping mall, budget 30: the crowd turns female-heavy</text>')
    s.append(f'<text x="{left}" y="{top - 5}" font-family="sans-serif" font-size="10" fill="#555">total waiting time (person-hours / day)</text>')
    for frac in (0.0, 0.5, 1.0):
        v = hmax * frac
        yy = y(v)
        s.append(f'<line x1="{left}" x2="{W - right}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#e6e2d9"/>')
        s.append(f'<text x="{left - 6}" y="{yy + 4:.1f}" font-family="monospace" font-size="10" text-anchor="end" fill="#666">{v:.0f}</text>')
    pts = " ".join(f"{x(r['value']):.1f},{y(r['wait_total_hours']):.1f}" for r in rows)
    s.append(f'<polyline points="{pts}" fill="none" stroke="#1f5ba8" stroke-width="2"/>')
    for r in rows:
        cx, cy = x(r["value"]), y(r["wait_total_hours"])
        s.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="#1f5ba8"/>')
        s.append(f'<text x="{cx:.1f}" y="{cy - 9:.1f}" font-family="monospace" font-size="10" text-anchor="middle" fill="#1a1c1e">{r["wait_total_hours"]:.1f}</text>')
    s.append(f'<text x="{left}" y="{p2 - 6}" font-family="sans-serif" font-size="10" fill="#555">recommended layout: fixtures stacked (urinals, men, women, shared, tidal)</text>')
    barw = 30
    for r in rows:
        cx = x(r["value"])
        parts = [
            ("#1a1c1e", r["urinals"]),
            ("#1f5ba8", r["men_stalls"]),
            ("#d23b2e", r["women_stalls"]),
            ("#d99a1c", r["shared_stalls"]),
            ("#7a5606", r["tidal_stalls"]),
        ]
        yb = p2 + panel_h
        for color, n in parts:
            if not n:
                continue
            hh = panel_h * n / cmax
            s.append(f'<rect x="{cx - barw / 2:.1f}" y="{yb - hh:.1f}" width="{barw}" height="{hh:.1f}" fill="{color}"/>')
            yb -= hh
        s.append(f'<text x="{cx:.1f}" y="{p2 + panel_h + 14}" font-family="monospace" font-size="11" text-anchor="middle" fill="#1a1c1e">{r["value"]:.0f}%</text>')
        s.append(f'<text x="{cx:.1f}" y="{p2 + panel_h + 27}" font-family="monospace" font-size="9" text-anchor="middle" fill="#666">{r["best_layout"]}</text>')
    s.append(f'<text x="{W - right}" y="{H - 6}" font-family="monospace" font-size="9" text-anchor="end" fill="#888">scripts/sensitivity.py · quick profile · women\'s share of arrivals</text>')
    s.append("</svg>")
    path.write_text("\n".join(s) + "\n", encoding="utf-8")


def svg_rho_chart(rows: list[dict[str, Any]], path: Path) -> None:
    """Horizontal bars: Spearman rho of the estimate against the one-replication simulation."""
    W, H = 720, 44 + 26 * len(rows) + 8
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="Spearman rank correlation per scenario">']
    s.append('<text x="16" y="17" font-family="sans-serif" font-size="12" fill="#1a1c1e">How well the closed-form estimate ranks layouts (Spearman rho vs one-replication simulation)</text>')
    for i, r in enumerate(rows):
        y = 32 + 26 * i
        w = 440 * max(0.0, r["rho"])
        s.append(f'<text x="16" y="{y + 15}" font-family="monospace" font-size="11" fill="#333">{r["preset"]}</text>')
        s.append(f'<rect x="150" y="{y + 4}" width="{w:.1f}" height="14" fill="#1a1c1e"/>')
        s.append(f'<text x="{150 + w + 6:.1f}" y="{y + 15}" font-family="monospace" font-size="11" fill="#333">{r["rho"]:.3f}</text>')
    s.append(f'<text x="{W - 8}" y="{H - 4}" font-family="monospace" font-size="9" text-anchor="end" fill="#888">scripts/sensitivity.py · demo budget</text>')
    s.append("</svg>")
    path.write_text("\n".join(s) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def main(argv: list[str]) -> int:
    quick = "--quick" in argv
    budget = BUDGET_PROFILES["quick"] if quick else BUDGET_PROFILES["default"]
    RESULTS.mkdir(exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)

    base = PRESETS["mall"]
    rows: list[dict[str, Any]] = []
    rows += sweep_female_share(base, budget)
    rows += sweep_ratio(base, budget)
    rows += sweep_flexibility(base, budget)
    rows += sweep_scenarios(budget)

    fields = ["experiment", "setting", "value", "best_layout", "urinals", "men_stalls", "women_stalls",
              "shared_stalls", "tidal_stalls", "wait_total_hours", "wait_mean_seconds", "wait_mean_male",
              "wait_mean_female", "saving_pct", "share_women", "seed", "time_seconds"]
    with (RESULTS / "sensitivity.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in fields})

    share_rows = [r for r in rows if r["experiment"] == "women_share_%"]
    svg_share_chart(share_rows, FIGURES / "sensitivity.svg")

    sys.path.insert(0, str(ROOT / "scripts"))
    import benchmark

    # The funnel sizes and rho are quoted for the demo budget in docs/algorithm.md;
    # only the quick --quick run skips them (they do not depend on the profile otherwise).
    funnel = []
    for name, scenario in PRESETS.items():
        res = benchmark.screening(scenario, BUDGET_PROFILES["demo"])
        funnel.append({"preset": name, **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in res.items()}})
    with (RESULTS / "benchmark.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(funnel[0]), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(funnel)
    svg_rho_chart(funnel, FIGURES / "rho.svg")

    exhaust = []
    for name in ("night-market", "mall"):
        scenario = PRESETS[name]
        b = BUDGET_PROFILES["default"]  # the exhaustive baseline is always the default budget
        t0 = time.perf_counter()
        sol = solve(scenario, b)
        t_funnel = time.perf_counter() - t0
        ranked = benchmark.exhaustive(scenario, b)
        exhaust.append({
            "preset": name, "feasible": len(ranked),
            "funnel_best": sol.best.layout.code(), "funnel_hours": round(sol.best.wait_total_seconds / 3600, 3),
            "exhaustive_rough_best": ranked[0][0].code(), "exhaustive_rough_seconds": round(ranked[0][1], 3),
            "overlap_top5": len({r.layout.code() for r in sol.ranking} & {layout.code() for layout, _ in ranked[:5]}),
            "funnel_time_seconds": round(t_funnel, 2),
        })
    with (RESULTS / "exhaustive.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(exhaust[0]), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(exhaust)

    print(json.dumps({"rows": len(rows), "profile": "quick" if quick else "default", "seed": budget.seed}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
