"""Enumeration, the shortlist logic and the end-to-end solver."""

import json
import math
from dataclasses import replace

import pytest

from toilet_research import (
    BUDGET_PROFILES,
    PRESETS,
    Layout,
    Period,
    Policies,
    SimBudget,
    Space,
    compare_policies,
    enumerate_layouts,
    solve,
    solve_steps,
)
from toilet_research.optimize import screen_set


def test_enumeration_counts_and_maximality():
    plain = Space(budget=6.0, stall_per_urinal=3.0, shared_cost=1.0, tidal_cost=1.0)
    everything = enumerate_layouts(plain, Policies())
    fixed = enumerate_layouts(plain, Policies(allow_shared=False, allow_tidal=False))
    assert len(everything) == 15  # 6 urinals; 3 urinals + 1 stall (4 ways); 2 stalls (10 ways)
    assert len(fixed) == 6
    assert len(set(everything)) == 15
    for layout in everything:
        cost = layout.cost(plain)
        assert cost <= 6.0 + 1e-9
        assert 6.0 - cost < 1.0  # no urinal fits any more
        assert layout.urinals >= 0 and layout.male_stalls >= 0
    for layout in fixed:
        assert layout.shared_stalls == 0 and layout.tidal_stalls == 0


def test_enumeration_respects_a_premium_on_flexible_stalls():
    space = Space(budget=6.0, stall_per_urinal=3.0, shared_cost=1.5, tidal_cost=1.0)
    layouts = enumerate_layouts(space, Policies())
    assert all(l.cost(space) <= 6.0 + 1e-9 for l in layouts)
    assert Layout(0, 0, 0, 2) not in layouts  # two premium stalls cost 9
    assert Layout(0, 0, 0, 0, 2) in layouts  # two tidal stalls are affordable


def test_enumeration_order_is_deterministic():
    a = enumerate_layouts(Space(budget=9.0), Policies())
    b = enumerate_layouts(Space(budget=9.0), Policies())
    assert a == b


def test_screen_set_widens_the_top_and_adds_family_best():
    male = [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]
    tidal = [0] * 10
    assert screen_set(10, male, tidal, 0.2, 2, 10) == [0, 1, 2, 4, 6, 8]
    assert screen_set(10, male, tidal, 1.0, 2, 10) == list(range(10))
    assert screen_set(10, male, tidal, 0.5, 2, 4) == [0, 1, 2, 3, 4, 6, 8]
    assert screen_set(0, [], [], 0.3, 120, 2500) == []


@pytest.fixture(scope="module")
def tiny():
    period = Period(name="day", name_en="day", hours=1.0, rate_per_min=4.0, female_share=0.55)
    return PRESETS["mall"].with_(
        demand=replace(PRESETS["mall"].demand, periods=(period,)),
        space__budget=12.0,
    )


def test_solve_returns_a_consistent_solution(tiny):
    budget = BUDGET_PROFILES["quick"]
    sol = solve(tiny, budget)
    best = sol.best
    assert math.isfinite(best.score)
    assert best.cost <= tiny.space.budget + 1e-9
    assert len(best.periods) == 1 and len(best.tide) == 1
    assert [r.score for r in sol.ranking] == sorted(r.score for r in sol.ranking)
    assert sol.ranking[0] is best
    assert best.score == min(r.score for r in sol.ranking)
    # the objective is the sum of everybody's wait: total = visitors x mean
    expected_total = sum(n * p.wait_mean for n, p in zip(tiny.demand.visitors(), best.periods))
    assert best.wait_total_seconds == pytest.approx(expected_total)
    assert best.wait_total_seconds == pytest.approx(best.visitors_per_day * best.score)
    assert sol.n_rough >= len(sol.candidates) >= len(sol.ranking) >= 1
    assert sol.n_layouts == len(enumerate_layouts(tiny.space, tiny.policies))
    json.dumps(sol.to_dict())  # JSON-clean


def test_tradeoff_curve_covers_every_stall_count(tiny):
    sol = solve(tiny, BUDGET_PROFILES["quick"])
    stalls = [p.stalls for p in sol.tradeoff]
    assert stalls == sorted(stalls) == list(range(len(stalls)))
    for point in sol.tradeoff:
        assert point.layout.stalls == point.stalls


def test_overloaded_layouts_are_detected(tiny):
    sol = solve(tiny, BUDGET_PROFILES["quick"])
    # the urinals-only layout strands every woman
    assert sol.n_overloaded >= 1
    assert sol.n_overloaded < sol.n_layouts


def test_solve_is_reproducible(tiny):
    a = solve(tiny, BUDGET_PROFILES["quick"]).to_dict()
    b = solve(tiny, BUDGET_PROFILES["quick"]).to_dict()
    assert a == b
    c = solve(tiny, replace(BUDGET_PROFILES["quick"], seed=8)).to_dict()
    assert c["best"]["score"] != a["best"]["score"] or c["best"]["layout"] != a["best"]["layout"]


def test_workers_do_not_change_the_answer(tiny):
    budget = BUDGET_PROFILES["quick"]
    try:
        with_workers = solve(tiny, budget, jobs=2)
    except Exception:  # noqa: BLE001 - sandboxes that cannot spawn workers
        pytest.skip("worker processes are not available here")
    assert with_workers.to_dict() == solve(tiny, budget).to_dict()


def test_progress_is_reported(tiny):
    seen = []
    steps = solve_steps(tiny, BUDGET_PROFILES["quick"])
    while True:
        try:
            seen.append(next(steps))
        except StopIteration:
            break
    stages = [s["stage"] for s in seen]
    assert stages[0] in ("screen", "rough", "simulate") and stages[-1] == "done"
    assert all(s["done"] <= s["total"] for s in seen)


def test_bigger_budget_never_hurts(tiny):
    small = solve(tiny.with_(space__budget=9.0), BUDGET_PROFILES["quick"]).best
    large = solve(tiny.with_(space__budget=15.0), BUDGET_PROFILES["quick"]).best
    assert large.score <= small.score * 1.05


def test_compare_policies_runs_all_four_variants(tiny):
    results = compare_policies(tiny, BUDGET_PROFILES["quick"])
    assert [(p.allow_shared, p.allow_tidal) for p, _ in results] == [
        (False, False), (True, False), (False, True), (True, True)]
    for policies, sol in results:
        best = sol.best.layout
        assert best.shared_stalls == 0 or policies.allow_shared
        assert best.tidal_stalls == 0 or policies.allow_tidal


def test_invalid_scenario_is_rejected():
    with pytest.raises(ValueError):  # ``with_`` and ``solve`` both validate
        solve(PRESETS["mall"].with_(demand=replace(PRESETS["mall"].demand, periods=())))
    with pytest.raises(ValueError):
        PRESETS["mall"].with_(space__budget=-1.0)
    with pytest.raises(ValueError):
        replace(PRESETS["mall"], space=Space(budget=-1.0)).validate()


def test_reps_capped_by_arrivals():
    budget = SimBudget(reps=10, final_reps=40, arrivals_per_period=1000, final_arrivals_per_period=5000)
    assert budget.reps_for(100) == 10
    assert budget.reps_for(900) == 1
    assert budget.reps_for(900, final=True) == 5
    assert budget.reps_for(0) == 10


def test_demo_profile_matches_the_browser_demo():
    demo = BUDGET_PROFILES["demo"]
    assert (demo.candidates, demo.finalists, demo.reps, demo.final_reps) == (40, 8, 4, 24)
    assert demo.seed == 7
