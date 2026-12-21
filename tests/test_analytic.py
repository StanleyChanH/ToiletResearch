"""The closed-form estimates: known values, known limits, and against simulation."""

import math

import pytest

from toilet_research import PRESETS, Demand, Layout, Period, Policies, Scenario, ServiceTimes, Space
from toilet_research.analytic import (
    Estimator,
    _erfc,
    analytic_layout,
    erlang_c,
    max_stalls,
    pool_wait,
    relaxation,
)
from toilet_research.rng import Rng, make_stream
from toilet_research.simulate import INF, build_servers, engine_params, simulate_run

MEANS = (40.0, 90.0, 300.0, 300.0)


def test_erlang_c_textbook_values():
    assert erlang_c(1, 0.5) == pytest.approx(0.5)  # M/M/1: wait with probability rho
    assert erlang_c(2, 1.0) == pytest.approx(1 / 3)
    assert erlang_c(3, 2.0) == pytest.approx(4 / 9)
    assert erlang_c(5, 0.0) == 0.0
    assert erlang_c(0, 1.0) == 1.0
    assert erlang_c(3, 3.5) == 1.0  # overloaded


def test_erfc_approximation_is_within_its_documented_error():
    for i in range(400):
        x = i / 20
        assert abs(_erfc(x) - math.erfc(x)) <= 1.3e-7 * math.erfc(x)


def test_relaxation_matches_numerical_integration():
    def r(u):  # the un-averaged curve, integrated numerically
        return math.erf(math.sqrt(u)) - 2 * u * math.erfc(math.sqrt(u)) + 2 * math.sqrt(u / math.pi) * math.exp(-u)

    for u, expected in ((0.05, 0.28977), (0.5, 0.66663), (2.0, 0.87916), (10.0, 0.97500)):
        n = 20000
        numeric = sum(r((k + 0.5) * u / n) for k in range(n)) / n
        assert relaxation(u) == pytest.approx(numeric, abs=1e-4)
        assert relaxation(u) == pytest.approx(expected, abs=1e-4)
    assert relaxation(0.0) == 0.0
    assert relaxation(1000.0) == pytest.approx(1.0, abs=1e-3)
    assert [relaxation(u) for u in (0.1, 0.5, 1, 2, 5, 20)] == sorted(
        relaxation(u) for u in (0.1, 0.5, 1, 2, 5, 20))


def test_pool_wait_limits():
    assert pool_wait(0.0, 3, 90.0, 1.0, 3600.0) == 0.0
    assert pool_wait(0.1, 0, 90.0, 1.0, 3600.0) == INF
    waits = [pool_wait(0.05, c, 90.0, 1.0, 7200.0) for c in range(1, 6)]
    assert waits == sorted(waits, reverse=True)  # more fixtures, less waiting


def simulated_mean_wait(c, rate_per_min, mean, hours, reps=24):
    """Women-only, single pool, exponential service: a plain M/M/c queue."""
    service = ServiceTimes(female_urination=mean, distribution="exponential")
    layout = Layout(0, 0, c)
    par = engine_params(layout, 0, service, 0.0, Policies())
    kind, acc = build_servers(layout, 0)
    total = n = 0
    for r in range(reps):
        st = make_stream(Rng(1000 + r), hours * 3600, rate_per_min / 60, 1.0, 0.0, 0.0,
                         (mean, mean, mean, mean), 0.6, "exponential")
        stats = simulate_run(st, kind, acc, par, detail=False)
        total += stats.wait_sum_female
        n += stats.female
    return total / n, n / reps / (hours * 3600)


@pytest.mark.parametrize("c, rate, mean, hours", [
    (2, 0.27, 300.0, 3.0),   # moderate load, long service
    (3, 0.27, 300.0, 3.0),
    (6, 2.75, 111.0, 3.0),   # 85% utilised
    (5, 2.75, 111.0, 3.0),   # overloaded for the whole period
    (8, 4.8, 90.0, 3.0),     # 90% utilised
    (20, 25.0, 40.0, 0.25),  # a 15-minute burst
])
def test_pool_wait_agrees_with_simulation(c, rate, mean, hours):
    sim, lam = simulated_mean_wait(c, rate, mean, hours)
    est = pool_wait(lam, c, mean, 1.0, hours * 3600)
    assert est == pytest.approx(sim, rel=0.3)


def test_short_horizon_waits_less_than_steady_state():
    long = pool_wait(0.045, 5, 90.0, 1.0, 6 * 3600.0)
    short = pool_wait(0.045, 5, 90.0, 1.0, 600.0)
    assert short < long


def test_fractional_capacity_is_between_its_neighbours():
    lo = pool_wait(0.03, 4, 90.0, 1.0, 3600.0)
    hi = pool_wait(0.03, 5, 90.0, 1.0, 3600.0)
    mid = pool_wait(0.03, 4.5, 90.0, 1.0, 3600.0)
    assert hi <= mid <= lo


def test_estimator_scores_layouts_and_picks_the_tide():
    sc = PRESETS["arena"]  # male-heavy afternoon, female-heavy evening
    est = Estimator(sc)
    good, tide, periods = est.layout(Layout(3, 1, 5, 0, 6))
    assert math.isfinite(good)
    assert len(tide) == len(sc.demand.periods) == len(periods)
    assert tide[2] > tide[1]  # the concert evening opens more tidal stalls to women
    hopeless, _, _ = est.layout(Layout(30, 5, 0))  # women have no stall at all
    assert hopeless == INF
    # more urinals never hurt the estimate
    few, _, _ = est.layout(Layout(1, 2, 4, 2, 2))
    more, _, _ = est.layout(Layout(3, 2, 4, 2, 2))
    assert more <= few


def test_uncached_and_cached_estimator_agree():
    sc = PRESETS["mall"]
    layout = Layout(3, 1, 4, 2, 1)
    assert Estimator(sc).layout(layout)[0] == pytest.approx(analytic_layout(layout, sc)[0], rel=1e-2)


def test_max_stalls():
    assert max_stalls(Space(budget=30.0, stall_per_urinal=3.0), Policies()) == 10
    assert max_stalls(Space(budget=30.0, stall_per_urinal=3.0), Policies(allow_shared=False, allow_tidal=False)) == 10


def test_estimator_handles_one_sex_only():
    women = Scenario("w", "women", "women only", "", "", ServiceTimes(),
                     Demand((Period(name="all day", name_en="all day", hours=2.0, rate_per_min=3.0, female_share=1.0),)), Space(budget=12.0))
    score, _, periods = Estimator(women).layout(Layout(4, 3, 2))
    assert math.isfinite(score)
    assert periods[0].wait_male == 0.0
