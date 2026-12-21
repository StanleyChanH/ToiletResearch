"""The discrete-event engine against exact recursions, textbook formulas and its own rules."""

import math

import pytest

from toilet_research import BUDGET_PROFILES, PRESETS, Layout, Policies, ServiceTimes
from toilet_research.analytic import erlang_c
from toilet_research.rng import Rng, make_stream
from toilet_research.simulate import (
    FEMALE,
    INF,
    MALE,
    Record,
    StreamCache,
    build_servers,
    engine_params,
    period_objective,
    simulate_day,
    simulate_period,
    simulate_run,
    tidal_schedule,
)

MEANS = (40.0, 90.0, 300.0, 300.0)


def stream(seed, rate_per_min, hours, female_share, q_m=0.12, q_f=0.10, dist="lognormal"):
    return make_stream(Rng(seed), hours * 3600.0, rate_per_min / 60.0, female_share, q_m, q_f,
                       MEANS, 0.6, dist)


def run(layout, st, service=None, q_m=0.12, policies=None, **kwargs):
    kind, acc = build_servers(layout, 0)
    par = engine_params(layout, 0, service or ServiceTimes(), q_m, policies or Policies())
    return simulate_run(st, kind, acc, par, **kwargs)


def test_single_server_matches_an_exact_recursion():
    st = stream(3, 1.0, 2.0, female_share=1.0)
    stats = run(Layout(0, 0, 1), st, detail=True)
    free = 0.0
    expected = 0.0
    for arrival, service in zip(st.t, st.svc):
        start = max(arrival, free)
        expected += start - arrival
        free = start + service
    assert stats.wait_sum_female == pytest.approx(expected, rel=1e-12)


def test_multi_server_matches_an_exact_recursion():
    st = stream(4, 3.0, 2.0, female_share=1.0)
    stats = run(Layout(0, 0, 4), st, detail=True)
    free = [0.0] * 4
    expected = 0.0
    for arrival, service in zip(st.t, st.svc):
        j = free.index(min(free))
        start = max(arrival, free[j])
        expected += start - arrival
        free[j] = start + service
    assert stats.wait_sum_female == pytest.approx(expected, rel=1e-12)


def test_mm_c_queue_agrees_with_erlang_c():
    service = ServiceTimes(female_urination=90.0, distribution="exponential")
    total = n = 0
    for seed in range(12):
        st = make_stream(Rng(100 + seed), 8 * 3600.0, 2.0 / 60.0, 1.0, 0.0, 0.0, MEANS, 0.6,
                         "exponential")
        stats = run(Layout(0, 0, 4), st, service=service, q_m=0.0)
        total += stats.wait_sum_female
        n += stats.female
    lam = n / 12 / (8 * 3600.0)
    a = lam * 90.0  # about 3 erlangs on four stalls
    assert a < 4
    theory = erlang_c(4, a) * 90.0 / (4 - a)
    assert total / n == pytest.approx(theory, rel=0.10)


def test_more_fixtures_never_mean_more_waiting():
    st = stream(9, 4.0, 3.0, female_share=0.6)
    with_many = run(Layout(4, 2, 6, 2, 1), st, detail=True)
    with_few = run(Layout(3, 1, 4), st, detail=True)
    assert with_many.mean_all < with_few.mean_all


def test_everybody_is_served_exactly_once():
    st = stream(21, 5.0, 2.0, female_share=0.55)
    rec = Record(len(st.t))
    stats = run(Layout(6, 2, 8), st, detail=True, record=rec)
    assert stats.arrivals == stats.male + stats.female == len(st.t)
    assert all(e > s >= a for a, s, e in zip(st.t, rec.start, rec.end))
    assert all(w >= 0.0 for w in stats.waits)
    used = set(rec.server)
    assert used <= set(range(16))
    assert any(j < 6 for j in used) and any(j >= 6 for j in used)  # urinals and stalls both used


def test_detail_and_plain_runs_agree_on_the_waits():
    st = stream(2, 4.0, 2.0, female_share=0.5)
    plain = run(Layout(3, 1, 5, 1), st)
    detail = run(Layout(3, 1, 5, 1), st, detail=True)
    assert (plain.wait_sum_male, plain.wait_sum_female) == (detail.wait_sum_male, detail.wait_sum_female)


def test_shared_stalls_serve_both_queues():
    st = stream(5, 6.0, 2.0, female_share=0.5)
    layout = Layout(1, 0, 1, 2)
    rec = Record(len(st.t))
    run(layout, st, detail=True, record=rec)
    shared = [j for j in range(len(build_servers(layout, 0)[1])) if build_servers(layout, 0)[1][j] == 2]
    sexes = {st.female[i] for i, j in enumerate(rec.server) if j in shared}
    assert sexes == {0, 1}


def test_men_only_urinate_in_stalls_when_allowed_to():
    st = stream(8, 3.0, 1.0, female_share=0.5)  # no urinals in the layout
    layout = Layout(0, 2, 2)
    allowed = run(layout, st)
    forbidden = run(layout, st, policies=Policies(men_pee_in_stalls=False))
    assert allowed.mean_male < INF
    assert forbidden.mean_male == INF
    assert forbidden.stranded[MALE] > 0


def test_urinating_men_jockey_for_the_shorter_queue():
    st = stream(13, 20.0, 1.0, female_share=0.3)
    crowded = Record(len(st.t))
    run(Layout(1, 3, 3), st, record=crowded)  # one urinal, three stalls: stalls look shorter
    roomy = Record(len(st.t))
    run(Layout(12, 3, 3), st, record=roomy)  # plenty of urinals: nobody bothers with a stall
    def stall_peers(rec):
        return sum(1 for i, q in enumerate(rec.queue) if q == 1 and not st.poop[i] and not st.female[i])
    assert stall_peers(crowded) > 0
    assert stall_peers(roomy) == 0


def test_stranded_visitors_are_counted_not_dropped():
    st = stream(31, 3.0, 1.0, female_share=0.5)
    stats = run(Layout(2, 3, 0), st)  # no stall a woman may use
    assert stats.mean_female == INF
    assert stats.mean_all == INF
    assert period_objective(stats) == INF
    assert stats.stranded[FEMALE] == sum(st.female)
    assert stats.arrivals == stats.male + stats.female + sum(stats.stranded)


def test_period_objective_is_the_mean_wait_per_visitor():
    st = stream(1, 2.0, 1.0, female_share=0.4)
    stats = run(Layout(2, 1, 3, 1), st)
    assert period_objective(stats) == pytest.approx(stats.mean_all)


def test_queue_and_utilisation_statistics_are_sane():
    st = stream(77, 3.0, 2.0, female_share=0.6)
    stats = run(Layout(2, 1, 3, 1), st, detail=True)
    assert stats.window == pytest.approx(st.duration)
    assert stats.servers == [2, 1, 3, 1]
    assert all(q >= 0.0 for q in stats.queue_mean)
    assert all(stats.queue_max[q] >= stats.queue_mean[q] for q in range(3))
    for used, servers in zip(stats.utilisation(), stats.servers):
        assert 0.0 < used <= 1.35  # above 1 only because the drain runs past the period
        assert servers >= 0


def test_access_change_flips_a_stall_once_its_occupant_leaves():
    st = stream(6, 6.0, 1.0, female_share=0.5)
    layout = Layout(2, 0, 0, 0, 1)
    flip_at = 900.0
    rec = Record(len(st.t))
    run(layout, st, detail=True, record=rec, changes=[(flip_at, 2, FEMALE)])
    kind, _acc = build_servers(layout, 0)
    tidal = len(kind) - 1
    occupants = [(rec.start[i], rec.end[i], st.female[i]) for i in range(len(st.t)) if rec.server[i] == tidal]
    switch_time = rec.switches[0][0]
    assert rec.switches[0][1:] == (tidal, FEMALE)
    assert switch_time >= flip_at
    assert all(end <= switch_time for _, end, sex in occupants if sex == 0)
    assert all(start >= switch_time for start, _, sex in occupants if sex == 1)
    for start, end, _ in occupants:
        if start < flip_at < end:
            assert switch_time == pytest.approx(end)  # waited for the occupant
    assert any(sex == 1 for _, _, sex in occupants)  # women really use it afterwards


def test_downtime_keeps_a_switched_stall_out_of_service():
    st = stream(6, 6.0, 1.0, female_share=0.5)
    rec = Record(len(st.t))
    run(Layout(2, 0, 0, 0, 1), st, record=rec, changes=[(600.0, 2, FEMALE)], downtime=120.0)
    switch_time = rec.switches[0][0]
    later = [rec.start[i] for i in range(len(st.t)) if rec.server[i] == 2 and st.female[i] == 1]
    assert later and min(later) >= switch_time + 120.0


def test_tidal_schedule_only_lists_stalls_that_flip():
    layout = Layout(1, 1, 1, 1, 3)
    changes = tidal_schedule(layout, [0, 2, 1, 3], [0.0, 100.0, 200.0, 300.0])
    first = layout.urinals + layout.male_stalls + layout.female_stalls + layout.shared_stalls
    assert changes == [
        (100.0, first, FEMALE), (100.0, first + 1, FEMALE),   # 0 -> 2 stalls for women
        (200.0, first + 1, MALE),                             # 2 -> 1
        (300.0, first + 1, FEMALE), (300.0, first + 2, FEMALE),  # 1 -> 3
    ]


def test_censored_replay_counts_people_still_queued_at_the_end():
    st = stream(6, 6.0, 1.0, female_share=0.5)
    censored = run(Layout(2, 3, 0), st, unfinished="censored")
    assert censored.stranded == [0, 0]
    assert censored.female == sum(st.female)
    assert math.isfinite(censored.mean_female)


def test_day_replay_chains_the_periods():
    sc = PRESETS["mall"]
    layout = Layout(2, 2, 5, 1, 1)
    replay = simulate_day(layout, [1, 1, 1, 0], sc, BUDGET_PROFILES["default"])
    periods = sc.demand.periods
    assert replay.starts[0] == 0.0
    assert replay.starts[1] == pytest.approx(periods[0].hours * 3600.0)
    assert replay.stream.duration == pytest.approx(sum(p.hours for p in periods) * 3600.0)
    assert len(replay.record.start) == replay.stats.arrivals
    assert [s[2] for s in replay.record.switches] == [MALE]  # the one tidal stall flips at night
    assert replay.stats.mean_all < INF


def test_same_inputs_give_the_same_episode():
    st = stream(55, 5.0, 1.0, female_share=0.5)
    a = run(Layout(3, 1, 4, 2), st, detail=True)
    b = run(Layout(3, 1, 4, 2), st, detail=True)
    assert (a.wait_sum_male, a.wait_sum_female, a.waits) == (b.wait_sum_male, b.wait_sum_female, b.waits)


def test_simulate_period_and_stream_cache_are_deterministic():
    sc = PRESETS["mall"]
    cache = StreamCache(sc, 7)
    x = simulate_period(Layout(4, 1, 3, 1), 0, cache.get(2, 1), sc, detail=True)
    y = simulate_period(Layout(4, 1, 3, 1), 0, StreamCache(sc, 7).get(2, 1), sc, detail=True)
    assert x.waits == y.waits


def test_empty_stream_is_harmless():
    stats = run(Layout(1, 1, 1), stream(1, 0.0, 1.0, female_share=0.5), detail=True)
    assert stats.arrivals == 0 and stats.mean_all == 0.0
