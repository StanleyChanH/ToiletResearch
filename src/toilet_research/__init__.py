"""Toilet Research — how many stalls and urinals should a restroom have?

A queueing-theory and discrete-event simulation sandbox for splitting a floor
area between women's stalls, men's stalls, shared stalls, tidal (switchable)
stalls and urinals.  Start with :func:`solve` and a preset scenario::

    from toilet_research import solve, get_preset

    solution = solve(get_preset("mall"))
    print(solution.best.layout.code(), round(solution.best.score, 1))
"""

from .analytic import Estimator, analytic_layout, erlang_c, pool_wait
from .config import (
    BUDGET_PROFILES,
    Demand,
    Layout,
    Objective,
    Period,
    Policies,
    Scenario,
    ServiceTimes,
    SimBudget,
    Space,
)
from .optimize import (
    LayoutResult,
    PeriodStats,
    Solution,
    TradeoffPoint,
    auto_jobs,
    compare_policies,
    enumerate_layouts,
    rough_scores,
    screen_set,
    simulate_layout,
    solve,
    solve_steps,
)
from .presets import DEFAULT_PRESET, PRESETS, get_preset, presets_json
from .rng import Rng, Stream, make_stream, stream_seed
from .simulate import (
    Record,
    RunStats,
    StreamCache,
    simulate_day,
    simulate_period,
    simulate_run,
)

__version__ = "0.1.0"

__all__ = [
    "BUDGET_PROFILES",
    "DEFAULT_PRESET",
    "PRESETS",
    "Demand",
    "Estimator",
    "Layout",
    "LayoutResult",
    "Objective",
    "Period",
    "PeriodStats",
    "Policies",
    "Record",
    "Rng",
    "RunStats",
    "Scenario",
    "ServiceTimes",
    "SimBudget",
    "Solution",
    "Space",
    "Stream",
    "StreamCache",
    "TradeoffPoint",
    "__version__",
    "analytic_layout",
    "auto_jobs",
    "compare_policies",
    "enumerate_layouts",
    "erlang_c",
    "get_preset",
    "make_stream",
    "pool_wait",
    "presets_json",
    "rough_scores",
    "screen_set",
    "simulate_day",
    "simulate_layout",
    "simulate_period",
    "simulate_run",
    "solve",
    "solve_steps",
    "stream_seed",
]
