"""The solver: enumerate floor plans, screen them, simulate the survivors.

Four stages, cheapest first:

1. **Enumerate** every *maximal* layout: one that uses the area budget so
   tightly that no further fixture fits.  A layout with room to spare is always
   beaten by the one with that extra fixture, so non-maximal layouts are skipped.
2. **Estimate** all of them with the closed-form formulas.  The estimates have
   systematic blind spots, so they are only used to drop layouts that cannot
   serve everybody at all and to pick the set that goes on to stage 3.
3. **Rough simulation**: one replication per period, on common random numbers,
   for the estimated best third of the layouts plus the best layout of every
   men's-stall and tidal-stall family.  This ranking is trustworthy.
4. **Simulate** the ``candidates`` best of those with a few replications, keep
   the ``finalists`` best and simulate them again with many replications.  Tidal
   stalls are re-assigned per period at both simulation stages.

The objective throughout is the total waiting time of all visitors.
"""

from __future__ import annotations

import math
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from .analytic import Estimator
from .config import Layout, Period, Policies, Scenario, SimBudget, Space, floor_eps
from .simulate import INF, RunStats, StreamCache, period_objective, simulate_period

# --------------------------------------------------------------------------- #
# Enumeration
# --------------------------------------------------------------------------- #


def enumerate_layouts(space: Space, policies: Policies) -> list[Layout]:
    """All maximal layouts within the budget, in a fixed deterministic order.

    Order: total stalls, then tidal, shared and men's stalls ascending.  Ties
    later in the pipeline are broken by this order, so the browser demo
    enumerates the same way.
    """
    k = space.stall_per_urinal
    allowed = [1.0]
    if policies.allow_shared:
        allowed.append(space.shared_cost)
    if policies.allow_tidal:
        allowed.append(space.tidal_cost)
    cheapest = k * min(allowed)
    s_max = floor_eps(space.budget / cheapest)
    room = min(1.0, cheapest)  # leftover area below this cannot hold anything
    out: list[Layout] = []
    for s_total in range(s_max + 1):
        for n_t in range(s_total + 1) if policies.allow_tidal else (0,):
            for n_s in range(s_total - n_t + 1) if policies.allow_shared else (0,):
                rest = s_total - n_t - n_s
                for n_m in range(rest + 1):
                    n_w = rest - n_m
                    base = k * (
                        n_m + n_w + space.shared_cost * n_s + space.tidal_cost * n_t
                    )
                    if base > space.budget + 1e-9:
                        continue
                    leftover = space.budget - base
                    n_u = floor_eps(leftover)
                    if leftover - n_u + 1e-9 >= room:
                        continue
                    out.append(Layout(n_u, n_m, n_w, n_s, n_t))
    return out


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #


@dataclass
class PeriodStats:
    name: str
    name_en: str
    tidal_to_female: int = 0
    arrivals: int = 0  # visitors simulated in this period, summed over replications
    wait_mean_male: float = 0.0
    wait_mean_female: float = 0.0
    wait_mean: float = 0.0  # mean wait per visitor, averaged over replications (the objective)
    wait_p95: float = 0.0
    wait_max: float = 0.0
    tail_prob: float = 0.0
    queue_mean: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    queue_max: list[int] = field(default_factory=lambda: [0, 0, 0])
    util: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0, 0.0])
    score_se: float = 0.0  # standard error of the period's mean wait

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "name_en": self.name_en,
            "tidal_to_female": self.tidal_to_female,
            "arrivals": self.arrivals,
            "wait_mean_male": self.wait_mean_male,
            "wait_mean_female": self.wait_mean_female,
            "wait_mean": self.wait_mean,
            "wait_p95": self.wait_p95,
            "wait_max": self.wait_max,
            "tail_prob": self.tail_prob,
            "queue_mean": list(self.queue_mean),
            "queue_max": list(self.queue_max),
            "util": list(self.util),
            "score_se": self.score_se,
        }


@dataclass
class LayoutResult:
    layout: Layout
    cost: float = 0.0  # area used, in urinal footprints
    score: float = INF  # simulated mean wait per visitor, seconds (= total / head-count)
    se: float = 0.0  # standard error of the score
    visitors_per_day: float = 0.0  # expected visitors over all periods
    wait_total_seconds: float = 0.0  # the objective: everybody's wait summed over a day
    analytic_score: float = INF
    tide: list[int] = field(default_factory=list)  # tidal stalls opened to women, per period
    periods: list[PeriodStats] = field(default_factory=list)
    wait_mean_male: float = 0.0
    wait_mean_female: float = 0.0
    wait_mean: float = 0.0
    tail_prob: float = 0.0
    util: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0, 0.0])

    def to_dict(self) -> dict[str, Any]:
        return {
            "layout": self.layout.to_dict(),
            "code": self.layout.code(),
            "cost": self.cost,
            "score": self.score,
            "se": self.se,
            "visitors_per_day": self.visitors_per_day,
            "wait_total_seconds": self.wait_total_seconds,
            "analytic_score": self.analytic_score,
            "tide": list(self.tide),
            "periods": [p.to_dict() for p in self.periods],
            "wait_mean_male": self.wait_mean_male,
            "wait_mean_female": self.wait_mean_female,
            "wait_mean": self.wait_mean,
            "tail_prob": self.tail_prob,
            "util": list(self.util),
        }


@dataclass
class TradeoffPoint:
    stalls: int
    urinals: int
    layout: Layout
    analytic_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "stalls": self.stalls,
            "urinals": self.urinals,
            "layout": self.layout.to_dict(),
            "analytic_score": self.analytic_score,
        }


@dataclass
class Solution:
    scenario: Scenario
    budget: SimBudget
    best: LayoutResult
    ranking: list[LayoutResult]  # finalists, simulated with many replications
    candidates: list[LayoutResult]  # simulated with a few replications
    tradeoff: list[TradeoffPoint]
    n_layouts: int
    n_overloaded: int
    n_rough: int
    elapsed: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "objective": "total-waiting-time",
            "preset": self.scenario.id,
            "best": self.best.to_dict(),
            "ranking": [r.to_dict() for r in self.ranking],
            "tradeoff": [p.to_dict() for p in self.tradeoff],
            "counts": {
                "layouts": self.n_layouts,
                "overloaded": self.n_overloaded,
                "rough": self.n_rough,
                "candidates": len(self.candidates),
            },
            "seed": self.budget.seed,
        }


# --------------------------------------------------------------------------- #
# Which layouts get simulated
# --------------------------------------------------------------------------- #


def screen_set(
    n: int, male_stalls: list[int], tidal_stalls: list[int], frac: float, at_least: int, at_most: int
) -> list[int]:
    """Which of ``n`` layouts (ranked best first by the estimate) get a rough simulation.

    The estimate has systematic blind spots (it underrates layouts with
    dedicated men's stalls, for instance), so its top ``frac`` is widened by the
    best layout of every men's-stall family and every tidal-stall family.  Pure
    integer arithmetic, so the browser demo builds the same set.
    """
    if n <= 0:
        return []
    want = min(max(math.ceil(frac * n), min(n, at_least)), min(n, at_most))
    chosen = list(range(want))
    taken = set(chosen)
    for keys in (male_stalls, tidal_stalls):
        seen: set[int] = set()
        for i in range(n):
            if keys[i] not in seen:
                seen.add(keys[i])
                if i not in taken:
                    taken.add(i)
                    chosen.append(i)
    return chosen


def _rough_chunk(args: tuple[Scenario, list[Layout], list[list[int]], int]) -> list[float]:
    """One replication per period for a batch of layouts (runs in a worker process)."""
    scenario, layouts, tides, seed = args
    cache = StreamCache(scenario, seed)
    weights = scenario.demand.weights()
    out: list[float] = []
    for layout, tide in zip(layouts, tides):
        score = 0.0
        for p, w in enumerate(weights):
            run = simulate_period(layout, tide[p], cache.get(p, 0), scenario, detail=False)
            score += w * period_objective(run)
        out.append(score)
    return out


def rough_scores(
    scenario: Scenario,
    layouts: list[Layout],
    tides: list[list[int]],
    budget: SimBudget,
    jobs: int = 1,
) -> Iterator[dict[str, Any]]:
    """Generator: yields progress after every batch, returns the rough score of each layout.

    Every layout is replayed on the very same visitors (replication 0), with the
    tide the estimate chose, so the scores are directly comparable.
    """
    n = len(layouts)
    if n == 0:
        return []
    batches = max(1, min(n, 3 * max(1, jobs)))
    size = math.ceil(n / batches)
    args = [
        (scenario, layouts[i : i + size], tides[i : i + size], budget.seed)
        for i in range(0, n, size)
    ]
    if jobs > 1 and len(args) > 1:
        from concurrent.futures import ProcessPoolExecutor  # local import: optional
        from concurrent.futures.process import BrokenProcessPool

        try:
            with ProcessPoolExecutor(max_workers=jobs) as pool:
                out: list[float] = []
                for part in pool.map(_rough_chunk, args):
                    out.extend(part)
                    yield {"stage": "rough", "done": len(out), "total": n}
            return out
        except BrokenProcessPool:
            # some sandboxes cannot keep worker processes alive: redo it here
            pass
    out = []
    for arg in args:
        out.extend(_rough_chunk(arg))
        yield {"stage": "rough", "done": len(out), "total": n}
    return out


# --------------------------------------------------------------------------- #
# Simulation of one layout
# --------------------------------------------------------------------------- #


def _quantile(sorted_waits: list[float], q: float) -> float:
    if not sorted_waits:
        return 0.0
    pos = q * (len(sorted_waits) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_waits) - 1)
    frac = pos - lo
    return sorted_waits[lo] * (1.0 - frac) + sorted_waits[hi] * frac


def simulate_layout(
    layout: Layout,
    scenario: Scenario,
    cache: StreamCache,
    budget: SimBudget,
    *,
    final: bool,
) -> LayoutResult:
    """Simulate every period; for each period pick the tide that minimises the total wait."""
    tail = scenario.objective.tail_minutes * 60.0
    weights = scenario.demand.weights()
    score = 0.0
    variance = 0.0
    periods: list[PeriodStats] = []
    tide: list[int] = []
    for p, period in enumerate(scenario.demand.periods):
        reps = budget.reps_for(len(cache.get(p, 0)), final)
        options = range(layout.tidal_stalls + 1) if layout.tidal_stalls else (0,)
        best_x, best_total, best_runs = 0, INF, []
        for x in options:
            total = 0.0
            runs: list[RunStats] = []
            for r in range(reps):
                run = simulate_period(layout, x, cache.get(p, r), scenario, detail=final)
                total += period_objective(run)
                runs.append(run)
            if total < best_total:
                best_x, best_total, best_runs = x, total, runs
        mean_j = best_total / reps
        se_j = 0.0
        if reps > 1:
            ss = 0.0
            for run in best_runs:
                d = period_objective(run) - mean_j
                ss += d * d
            se_j = math.sqrt(ss / (reps - 1) / reps)
        score += weights[p] * mean_j
        variance += (weights[p] * se_j) ** 2
        tide.append(best_x)
        periods.append(_period_stats(period, best_x, best_runs, mean_j, se_j, tail))
    return _aggregate(
        layout, periods, tide, score, math.sqrt(variance), weights,
        scenario.demand.visitors(), layout.cost(scenario.space),
    )


def _period_stats(
    period: Period,
    x: int,
    runs: list[RunStats],
    score: float,
    se: float,
    tail: float,
) -> PeriodStats:
    if not runs:  # nobody arrives in this period
        return PeriodStats(period.name, period.name_en, x, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                           [0.0, 0.0, 0.0], [0, 0, 0], [0.0, 0.0, 0.0, 0.0], se)
    n_m = sum(r.male for r in runs)
    n_f = sum(r.female for r in runs)
    sum_m = sum(r.wait_sum_male for r in runs)
    sum_f = sum(r.wait_sum_female for r in runs)
    waits = sorted(w for r in runs for w in r.waits)
    n_tail = 0
    hi = 0.0
    for w in waits:
        if w > tail:
            n_tail += 1
        hi = max(hi, w)
    k = len(runs)
    return PeriodStats(
        name=period.name,
        name_en=period.name_en,
        tidal_to_female=x,
        arrivals=sum(r.arrivals for r in runs),
        wait_mean_male=sum_m / n_m if n_m else 0.0,
        wait_mean_female=sum_f / n_f if n_f else 0.0,
        wait_mean=score,  # the same number the solver ranked on, so totals add up exactly
        wait_p95=_quantile(waits, 0.95),
        wait_max=hi,
        tail_prob=n_tail / len(waits) if waits else 0.0,
        queue_mean=[sum(r.queue_mean[q] for r in runs) / k for q in range(3)],
        queue_max=[max(r.queue_max[q] for r in runs) for q in range(3)],
        util=[sum(r.utilisation()[c] for r in runs) / k for c in range(4)],
        score_se=se,
    )


def _aggregate(
    layout: Layout,
    periods: list[PeriodStats],
    tide: list[int],
    score: float,
    se: float,
    weights: list[float],
    visitors: list[float],
    cost: float,
) -> LayoutResult:
    def mix(field_name: str) -> float:
        return sum(w * getattr(p, field_name) for w, p in zip(weights, periods))

    util = [0.0, 0.0, 0.0, 0.0]
    for w, p in zip(weights, periods):
        for c in range(4):
            util[c] += w * p.util[c]
    # the objective itself: every expected visitor's wait, summed over the day
    wait_total = sum(n * p.wait_mean for n, p in zip(visitors, periods))
    return LayoutResult(
        layout=layout,
        cost=cost,
        score=score,
        se=se,
        visitors_per_day=sum(visitors),
        wait_total_seconds=wait_total,
        tide=tide,
        periods=periods,
        wait_mean_male=mix("wait_mean_male"),
        wait_mean_female=mix("wait_mean_female"),
        wait_mean=mix("wait_mean"),
        tail_prob=mix("tail_prob"),
        util=util,
    )


# --------------------------------------------------------------------------- #
# The solver
# --------------------------------------------------------------------------- #


def solve_steps(
    scenario: Scenario, budget: SimBudget, jobs: int = 1
) -> Iterator[dict[str, Any]]:
    """Generator that yields progress dictionaries and returns a :class:`Solution`.

    ``jobs > 1`` runs the rough-simulation stage in worker processes; the result
    is identical either way.
    """
    scenario.validate()
    started = time.perf_counter()
    cache = StreamCache(scenario, budget.seed)
    estimator = Estimator(scenario)

    # 1 + 2: enumerate and estimate
    layouts = enumerate_layouts(scenario.space, scenario.policies)
    screened: list[tuple[Layout, float, list[int]]] = []
    for i, layout in enumerate(layouts):
        score, tide, _ = estimator.layout(layout)
        screened.append((layout, score, tide))
        if (i + 1) % 64 == 0 and i + 1 < len(layouts):
            yield {"stage": "screen", "done": i + 1, "total": len(layouts)}
    screened.sort(key=lambda item: item[1])  # stable: ties keep enumeration order
    stable = [item for item in screened if item[1] < INF]
    n_overloaded = len(screened) - len(stable)
    tradeoff = _tradeoff(screened)

    # 3: rough simulation of the estimated survivors
    picks = screen_set(
        len(stable),
        [item[0].male_stalls for item in stable],
        [item[0].tidal_stalls for item in stable],
        budget.screen_frac,
        budget.screen_min,
        budget.screen_max,
    )
    pool = [stable[i] for i in picks]
    rough = yield from rough_scores(
        scenario, [item[0] for item in pool], [item[2] for item in pool], budget, jobs
    )
    order = sorted(range(len(pool)), key=lambda i: rough[i])  # stable

    # 4a: a few replications for the best of them
    total = min(budget.candidates, len(order)) + min(budget.finalists, len(order))
    candidates: list[LayoutResult] = []
    for i, idx in enumerate(order[: budget.candidates]):
        layout, analytic, _ = pool[idx]
        result = simulate_layout(layout, scenario, cache, budget, final=False)
        result.analytic_score = analytic
        candidates.append(result)
        yield {"stage": "simulate", "done": i + 1, "total": total}
    candidates.sort(key=lambda r: r.score)  # stable

    # 4b: many replications for the finalists
    ranking: list[LayoutResult] = []
    for i, cand in enumerate(candidates[: budget.finalists]):
        result = simulate_layout(cand.layout, scenario, cache, budget, final=True)
        result.analytic_score = cand.analytic_score
        ranking.append(result)
        yield {"stage": "simulate", "done": min(budget.candidates, len(order)) + i + 1, "total": total}
    ranking.sort(key=lambda r: r.score)  # stable

    yield {"stage": "done", "done": total, "total": total}
    return Solution(
        scenario=scenario,
        budget=budget,
        best=ranking[0],
        ranking=ranking,
        candidates=candidates,
        tradeoff=tradeoff,
        n_layouts=len(layouts),
        n_overloaded=n_overloaded,
        n_rough=len(pool),
        elapsed=time.perf_counter() - started,
    )


def _tradeoff(screened: list[tuple[Layout, float, list[int]]]) -> list[TradeoffPoint]:
    """Per stall count, the best-estimated layout (the stall-versus-urinal curve)."""
    best: dict[int, tuple[Layout, float]] = {}
    for layout, score, _ in screened:  # ascending score, so the first hit wins
        s = layout.stalls
        if s not in best:
            best[s] = (layout, score)
    return [
        TradeoffPoint(s, layout.urinals, layout, score) for s, (layout, score) in sorted(best.items())
    ]


def solve(
    scenario: Scenario,
    budget: SimBudget | None = None,
    progress: Any = None,
    jobs: int = 1,
) -> Solution:
    """Run :func:`solve_steps` to completion."""
    budget = budget or SimBudget()
    steps = solve_steps(scenario, budget, jobs)
    while True:
        try:
            step = next(steps)
        except StopIteration as stop:
            return stop.value
        if progress is not None:
            progress(step)


def auto_jobs() -> int:
    """A sane number of worker processes for ``--jobs 0``: never more than four."""
    return max(1, min(4, (os.cpu_count() or 2) // 2))


def compare_policies(
    scenario: Scenario, budget: SimBudget | None = None, jobs: int = 1
) -> list[tuple[Policies, Solution]]:
    """Solve the same building with none / shared / tidal / both kinds of flexibility."""
    budget = budget or SimBudget()
    out = []
    for shared, tidal in ((False, False), (True, False), (False, True), (True, True)):
        policies = Policies(allow_shared=shared, allow_tidal=tidal,
                            men_pee_in_stalls=scenario.policies.men_pee_in_stalls)
        out.append((policies, solve(scenario.with_(policies=policies), budget, jobs=jobs)))
    return out


__all__ = [
    "LayoutResult",
    "PeriodStats",
    "Solution",
    "TradeoffPoint",
    "auto_jobs",
    "compare_policies",
    "enumerate_layouts",
    "rough_scores",
    "screen_set",
    "simulate_layout",
    "solve",
    "solve_steps",
]
