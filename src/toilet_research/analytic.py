"""Closed-form estimates used to decide which layouts are worth simulating.

Every period is scored as an episode that starts from an empty floor, so the
plain steady-state formulas are wrong near saturation: a pool running at 99%
utilisation never reaches its (astronomical) steady-state queue within a few
hours.  For a stable pool the estimate is therefore Erlang-C (with Page's
correction for non-exponential service) damped by the exact transient of a
reflected Brownian motion started empty; an overloaded pool uses the same
Brownian picture with positive drift.

Two "equilibria" describe how people spread over fixtures:

* urinating men split between the urinal queue and the stall queue until the
  stall queue and the urinal queue have the same wait, and
* shared stalls are divided between the women's and the men's side until the
  *stall queues* on both sides have the same wait (a shared stall always takes
  whoever has waited longest; men who walk up to a urinal never compete for it).

The estimates are heuristics with known blind spots — they underrate layouts
with dedicated men's stalls, for instance — so the solver only uses them to
drop layouts that cannot serve everybody and to pre-rank the rest before a
rough simulation.  Every reported number comes from the simulation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .config import Layout, Policies, Scenario, ServiceTimes, Space, floor_eps
from .simulate import INF

_BISECT_STEPS = 12
_SQRT_PI = math.sqrt(math.pi)
_CURVE_STEP = 0.25  # stalls between two points of the cached men's-wait curve


def _erfc(x: float) -> float:
    """Complementary error function for ``x >= 0`` (A&S 7.1.26, 1.2e-7).

    Implemented explicitly, rather than via ``math.erfc``, because the browser
    demo evaluates the same polynomial so both front-ends rank identically.
    """
    t = 1.0 / (1.0 + 0.5 * x)
    poly = 1.00002368 + t * (
        0.37409196 + t * (0.09678418 + t * (-0.18628806 + t * (0.27886807 + t * (
            -1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))
    return t * math.exp(-x * x - 1.26551223 + t * poly)


def relaxation(u: float) -> float:
    """Mean of a reflected Brownian motion started at zero, averaged over a
    horizon of ``u`` relaxation times, as a fraction of its stationary mean.

    ``u = 0`` is the critical case (the mean grows like ``sqrt(t)``) and
    ``u -> inf`` is steady state.  Exact for Brownian motion, a good
    approximation for a queue that starts empty.
    """
    if u < 1e-6:
        return 8.0 / (3.0 * _SQRT_PI) * math.sqrt(u) - u
    r = math.sqrt(u)
    return (u - 0.25 - (u * u + u - 0.25) * _erfc(r) + (u * r + 0.5 * r) / _SQRT_PI * math.exp(-u)) / u


def erlang_c(c: int, a: float) -> float:
    """Probability that an arrival to an M/M/c queue has to wait (``a`` erlangs)."""
    if a <= 0.0:
        return 0.0
    if c <= 0 or a >= c:
        return 1.0
    term = 1.0
    total = 1.0
    for k in range(1, c):
        term *= a / k
        total += term
    last = term * a / c  # a**c / c!
    return last / (last + (1.0 - a / c) * total)


def mixture_scv(share: float, s1: float, s2: float, cv: float, distribution: str) -> float:
    """Squared coefficient of variation of a two-point mixture of service times."""
    cv1 = 1.0 if distribution == "exponential" else cv * cv
    mean = (1.0 - share) * s1 + share * s2
    second = (1.0 - share) * s1 * s1 * (1.0 + cv1) + share * s2 * s2 * (1.0 + cv1)
    return second / (mean * mean) - 1.0


def _pool_wait_int(rate: float, c: int, mean: float, scv: float, duration: float) -> float:
    if rate <= 0.0 or mean <= 0.0:
        return 0.0
    if c <= 0:
        return INF
    a = rate * mean  # offered load in erlangs
    if a < c:
        steady = erlang_c(c, a) * mean / (c - a) * (1.0 + scv) / 2.0
        # relaxation times in the horizon: heavy traffic (a ~ c) fills up very slowly
        u = (c - a) * (c - a) * duration / (2.0 * (a + c * scv) * mean)
        return steady * relaxation(u)
    # overloaded: the backlog grows at ``drift`` visitors per second, plus fluctuation
    drift = (a - c) / mean
    var = (a + c * scv) / mean

    def backlog(t: float) -> float:
        return math.sqrt((drift * t) ** 2 + 2.0 * var * t / math.pi)

    quarter = 0.25 * duration
    average = (
        4.0 * backlog(quarter) + 2.0 * backlog(2.0 * quarter) + 4.0 * backlog(3.0 * quarter)
        + backlog(duration)
    ) / 12.0  # Simpson's rule over the growing queue
    return mean / c * average


def pool_wait(rate: float, c: float, mean: float, scv: float, duration: float) -> float:
    """Mean wait of a pool with ``c`` (possibly fractional) fixtures.

    ``rate`` is visitors per second, ``mean`` the average service time and
    ``scv`` its squared coefficient of variation.  A fractional fixture is one
    that is only available part of the time, so its wait is interpolated.
    """
    lo = math.floor(c)
    if lo == c:
        return _pool_wait_int(rate, lo, mean, scv, duration)
    if lo == 0:
        # less than one fixture: a single server working at speed ``c``, which is the
        # same queue on a time axis stretched by 1 / c
        return _pool_wait_int(rate, 1, mean / c, scv, duration * c)
    hi = lo + 1
    w_lo = _pool_wait_int(rate, lo, mean, scv, duration)
    w_hi = _pool_wait_int(rate, hi, mean, scv, duration)
    return (hi - c) * w_lo + (c - lo) * w_hi


@dataclass(frozen=True)
class AnalyticPeriod:
    wait_male: float
    wait_female: float
    men_to_stalls: float  # share of urinating men who end up in the stall queue
    shared_to_women: float  # share of shared stalls effectively serving the women's side
    score: float  # mean wait per visitor: the same quantity the simulation reports


@dataclass(frozen=True)
class _Flow:
    """Everything about one period that does not depend on the layout."""

    lam_m: float  # men per second
    lam_f: float  # women per second
    duration: float
    service: ServiceTimes
    q_m: float
    q_f: float
    mean_f: float
    scv_u: float
    scv_f: float
    spread: float  # 1 + cv^2 of a single visit: second moment / squared mean


def _flow(rate_per_s: float, female_share: float, duration: float, service: ServiceTimes,
          q_m: float, q_f: float) -> _Flow:
    s_mu = service.male_urination
    return _Flow(
        lam_m=rate_per_s * (1.0 - female_share),
        lam_f=rate_per_s * female_share,
        duration=duration,
        service=service,
        q_m=q_m,
        q_f=q_f,
        mean_f=(1.0 - q_f) * service.female_urination + q_f * service.female_defecation,
        scv_u=mixture_scv(0.0, s_mu, s_mu, service.cv, service.distribution),
        scv_f=mixture_scv(q_f, service.female_urination, service.female_defecation, service.cv,
                          service.distribution),
        spread=1.0 + (1.0 if service.distribution == "exponential" else service.cv * service.cv),
    )


def _gap(pair: tuple[float, float]) -> float:
    """``second - first`` without the ``inf - inf`` trap."""
    lo, hi = pair
    if lo == INF and hi == INF:
        return 0.0
    return hi - lo


def _bisect(increasing) -> float:
    """Root on [0, 1] of an *increasing* function, pinned to an end when there is none.

    Both equilibria ask the same question — "how much demand shifts before the
    two waits are equal?" — so both reduce to this.
    """
    g_lo = increasing(0.0)
    if math.isnan(g_lo) or g_lo >= 0.0:
        return 0.0  # already overloaded on the second side at zero
    g_hi = increasing(1.0)
    if math.isnan(g_hi) or g_hi <= 0.0:
        return 1.0  # still cheaper on the second side even at full shift
    lo, hi = 0.0, 1.0
    for _ in range(_BISECT_STEPS):
        mid = 0.5 * (lo + hi)
        if increasing(mid) >= 0.0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def _men_waits(flow: _Flow, c_u: float, c_ms: float) -> tuple[float, float, float]:
    """Split urinating men between urinals and stalls until both waits match.

    Returns ``(mean wait of all men, wait in the stall queue, share of
    urinating men sent to stalls)``.
    """
    if flow.lam_m <= 0.0:
        return 0.0, 0.0, 0.0
    lam1 = flow.lam_m * (1.0 - flow.q_m)  # urinating men
    lam2 = flow.lam_m * flow.q_m  # men who need a stall anyway
    s_mu = flow.service.male_urination
    s_md = flow.service.male_defecation

    def waits(p: float) -> tuple[float, float]:
        w_u = pool_wait(lam1 * (1.0 - p), c_u, s_mu, flow.scv_u, flow.duration)
        # who is in the stall queue decides how long a turn takes there
        load = lam2 + lam1 * p
        share2 = lam2 / load if load > 0.0 else 0.0
        mean = share2 * s_md + (1.0 - share2) * s_mu
        second = flow.spread * (share2 * s_md * s_md + (1.0 - share2) * s_mu * s_mu)
        w_s = pool_wait(load, c_ms, mean, second / (mean * mean) - 1.0, flow.duration)
        return w_u, w_s

    if c_u <= 0.0:  # no urinals: everybody who can use a stall does
        phi = 1.0
    elif c_ms <= 0.0:  # no stall for urinating men
        phi = 0.0
    else:
        phi = _bisect(lambda p: _gap(waits(p)))
    w_u, w_s = waits(phi)
    if (w_s == INF and (flow.q_m > 0.0 or phi > 0.0)) or (w_u == INF and phi < 1.0):
        return INF, w_s, phi  # somebody has nowhere to go
    wait_male = (1.0 - flow.q_m) * ((1.0 - phi) * w_u + phi * w_s) + flow.q_m * w_s
    return wait_male, w_s, phi


def max_stalls(space: Space, policies: Policies) -> int:
    """How many stalls fit if the whole budget is spent on the cheapest kind."""
    allowed = [1.0]
    if policies.allow_shared:
        allowed.append(space.shared_cost)
    if policies.allow_tidal:
        allowed.append(space.tidal_cost)
    return floor_eps(space.budget / (space.stall_per_urinal * min(allowed)))


class Estimator:
    """Closed-form estimates for one scenario, with the expensive parts cached.

    The men's waits only depend on the period, the number of urinals and the
    number of stalls men may use, so for every ``(period, urinals)`` pair they
    are computed once on a grid of stall counts and interpolated in between.
    """

    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self.flows = _flows(scenario)
        self.weights = scenario.demand.weights()
        self.top = max_stalls(scenario.space, scenario.policies)
        self._curves: dict[tuple[int, float], list[tuple[float, float, float]]] = {}

    def men(self, p: int, c_u: float, c_ms: float) -> tuple[float, float, float]:
        """``_men_waits`` at a possibly fractional number of men's stalls."""
        curve = self._curves.get((p, c_u))
        if curve is None:
            curve = self._curves[(p, c_u)] = [_men_waits(self.flows[p], c_u, 0.0)]
        j = int(c_ms / _CURVE_STEP)
        while j >= len(curve):  # extend the grid lazily, a quarter stall at a time
            curve.append(_men_waits(self.flows[p], c_u, len(curve) * _CURVE_STEP))
        if j == len(curve) - 1:
            return curve[j]
        f = c_ms / _CURVE_STEP - j
        a, b = curve[j], curve[j + 1]
        return tuple(INF if (a[i] == INF or b[i] == INF) else a[i] + (b[i] - a[i]) * f for i in range(3))  # type: ignore[return-value]

    def period(self, layout: Layout, tidal_to_female: int, p: int) -> AnalyticPeriod:
        """Estimate one period for one tide setting."""
        flow = self.flows[p]
        shared = float(layout.shared_stalls)
        c_u = float(layout.urinals)
        c_m = float(layout.men_stalls(tidal_to_female))
        c_f = float(layout.women_stalls(tidal_to_female))

        def women(sigma: float) -> float:
            return pool_wait(flow.lam_f, c_f - (1.0 - sigma) * shared, flow.mean_f, flow.scv_f,
                             flow.duration)

        if shared <= 0.0 or flow.lam_f <= 0.0:
            sigma = 0.0
        elif flow.lam_m <= 0.0:
            sigma = 1.0
        else:
            sigma = _bisect(lambda s: _gap((self.men(p, c_u, c_m - s * shared)[1], women(s))))
        wait_m, _, phi = self.men(p, c_u, c_m - sigma * shared)
        wait_f = women(sigma) if flow.lam_f > 0.0 else 0.0
        overall = (
            (flow.lam_m * wait_m + flow.lam_f * wait_f) / (flow.lam_m + flow.lam_f)
            if (wait_m < INF and wait_f < INF)
            else INF
        )
        return AnalyticPeriod(wait_m, wait_f, phi, sigma, overall)

    def layout(self, layout: Layout) -> tuple[float, list[int], list[AnalyticPeriod]]:
        """Score a layout and pick the tide per period.

        Returns ``(score, tidal stalls opened to women per period, per-period estimates)``.
        """
        score = 0.0
        tide: list[int] = []
        periods: list[AnalyticPeriod] = []
        for p in range(len(self.flows)):
            best: AnalyticPeriod | None = None
            best_x = 0
            for x in range(layout.tidal_stalls + 1):
                est = self.period(layout, x, p)
                if best is None or est.score < best.score:
                    best, best_x = est, x
            assert best is not None
            tide.append(best_x)
            periods.append(best)
            score += self.weights[p] * best.score
        return score, tide, periods


def _flows(scenario: Scenario) -> list[_Flow]:
    d = scenario.demand
    return [
        _flow(p.rate_per_min / 60.0, p.female_share, p.hours * 3600.0, scenario.service,
              d.male_defecation_share, d.female_defecation_share)
        for p in d.periods
    ]


def analytic_period(layout: Layout, tidal_to_female: int, flow: _Flow) -> AnalyticPeriod:
    """One-period estimate without the cache (the solver uses :class:`Estimator`)."""
    shared = float(layout.shared_stalls)
    c_u = float(layout.urinals)
    c_m = float(layout.men_stalls(tidal_to_female))
    c_f = float(layout.women_stalls(tidal_to_female))

    def women(sigma: float) -> float:
        return pool_wait(flow.lam_f, c_f - (1.0 - sigma) * shared, flow.mean_f, flow.scv_f,
                         flow.duration)

    if shared <= 0.0 or flow.lam_f <= 0.0:
        sigma = 0.0
    elif flow.lam_m <= 0.0:
        sigma = 1.0
    else:
        sigma = _bisect(
            lambda s: _gap((_men_waits(flow, c_u, c_m - s * shared)[1], women(s)))
        )
    wait_m, _, phi = _men_waits(flow, c_u, c_m - sigma * shared)
    wait_f = women(sigma) if flow.lam_f > 0.0 else 0.0
    overall = (
        (flow.lam_m * wait_m + flow.lam_f * wait_f) / (flow.lam_m + flow.lam_f)
        if (wait_m < INF and wait_f < INF)
        else INF
    )
    return AnalyticPeriod(wait_m, wait_f, phi, sigma, overall)


def analytic_layout(
    layout: Layout, scenario: Scenario
) -> tuple[float, list[int], list[AnalyticPeriod]]:
    """Convenience wrapper: estimate one layout of a scenario (uncached)."""
    weights = scenario.demand.weights()
    score = 0.0
    tide: list[int] = []
    periods: list[AnalyticPeriod] = []
    for p, flow in enumerate(_flows(scenario)):
        best: AnalyticPeriod | None = None
        best_x = 0
        for x in range(layout.tidal_stalls + 1):
            est = analytic_period(layout, x, flow)
            if best is None or est.score < best.score:
                best, best_x = est, x
        assert best is not None
        tide.append(best_x)
        periods.append(best)
        score += weights[p] * best.score
    return score, tide, periods


__all__ = [
    "AnalyticPeriod",
    "Estimator",
    "analytic_layout",
    "analytic_period",
    "erlang_c",
    "max_stalls",
    "mixture_scv",
    "pool_wait",
    "relaxation",
]
