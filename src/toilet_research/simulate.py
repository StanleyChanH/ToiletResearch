"""Discrete-event engine for one restroom floor.

The model in one paragraph
--------------------------
Visitors arrive as a Poisson process.  Women always join the women's queue and
take the first free stall they may use (women's, shared, or a tidal stall that
is currently opened to women).  Men who need to defecate join the men's queue.
Men who need to urinate walk to a free urinal if there is one, otherwise to a
free stall they may use (if ``men_pee_in_stalls``), otherwise they join the
queue with the shorter *predicted* wait.  Every queue is FCFS and a shared
stall always takes the visitor of either queue who has waited longest.

Each period is simulated as an *episode*: the floor starts empty, visitors
arrive for the period's duration and everybody is eventually served (including
the drain after the last arrival).  That makes short bursts such as a
half-time rush well defined even when the floor is overloaded for a while, and
for long periods it converges to the steady-state mean wait.

The browser demo re-implements the same event order; keep both in sync.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from heapq import heappop, heappush

from .config import Layout, Policies, Scenario, ServiceTimes, SimBudget
from .rng import Rng, Stream, make_stream, stream_seed

INF = float("inf")
URINAL, STALL = 0, 1
MALE, FEMALE, SHARED = 0, 1, 2  # who may use a server
_END, _UNBLOCK = 0, 1  # event types
Q_URINAL, Q_MEN, Q_WOMEN = 0, 1, 2  # queues


@dataclass(frozen=True)
class EngineParams:
    s_mu: float  # mean male urination time
    s_mix: float  # mean service time of a random man in the men's queue
    men_pee_in_stalls: bool
    n_urinals: int


def engine_params(
    layout: Layout,
    tidal_to_female: int,
    service: ServiceTimes,
    male_poop_share: float,
    policies: Policies,
) -> EngineParams:
    s_mu = service.male_urination
    s_mix = (1.0 - male_poop_share) * s_mu + male_poop_share * service.male_defecation
    return EngineParams(
        s_mu=s_mu,
        s_mix=s_mix,
        men_pee_in_stalls=policies.men_pee_in_stalls,
        n_urinals=layout.urinals,
    )


def build_servers(layout: Layout, tidal_to_female: int) -> tuple[list[int], list[int]]:
    """Fixture list: urinals first, then men's, women's, shared and tidal stalls.

    Tidal stalls are ordered so that the first ``tidal_to_female`` of them are
    opened to women — which physical stall flips is therefore predictable.
    """
    x = min(max(tidal_to_female, 0), layout.tidal_stalls)
    n_u, n_m, n_w, n_s, n_t = (
        layout.urinals,
        layout.male_stalls,
        layout.female_stalls,
        layout.shared_stalls,
        layout.tidal_stalls,
    )
    kind = [URINAL] * n_u + [STALL] * (n_m + n_w + n_s + n_t)
    acc = (
        [MALE] * (n_u + n_m)
        + [FEMALE] * n_w
        + [SHARED] * n_s
        + [FEMALE] * x
        + [MALE] * (n_t - x)
    )
    return kind, acc


@dataclass
class RunStats:
    """What one episode produced."""

    arrivals: int = 0
    male: int = 0
    female: int = 0
    wait_sum_male: float = 0.0
    wait_sum_female: float = 0.0
    wait_max_male: float = 0.0
    wait_max_female: float = 0.0
    waits: list[float] = field(default_factory=list)  # every wait (detail mode)
    window: float = 0.0  # length of the observation window
    busy: list[float] = field(default_factory=lambda: [0.0] * 4)  # urinal, men's, women's, shared
    queue_mean: list[float] = field(default_factory=lambda: [0.0] * 3)
    queue_max: list[int] = field(default_factory=lambda: [0, 0, 0])
    servers: list[int] = field(default_factory=lambda: [0, 0, 0, 0])  # count per class
    stranded: list[int] = field(default_factory=lambda: [0, 0])  # never reached a fixture

    @property
    def mean_male(self) -> float:
        if self.stranded[0]:
            return INF
        return self.wait_sum_male / self.male if self.male else 0.0

    @property
    def mean_female(self) -> float:
        if self.stranded[1]:
            return INF
        return self.wait_sum_female / self.female if self.female else 0.0

    @property
    def mean_all(self) -> float:
        if self.stranded[0] or self.stranded[1]:
            return INF
        n = self.male + self.female
        return (self.wait_sum_male + self.wait_sum_female) / n if n else 0.0

    def utilisation(self) -> list[float]:
        out = [0.0, 0.0, 0.0, 0.0]
        for k in range(4):
            if self.servers[k] and self.window > 0.0:
                out[k] = self.busy[k] / (self.servers[k] * self.window)
        return out


@dataclass(init=False)
class Record:
    """Per-visitor trajectory, used for replays and exports."""

    start: list[float]
    end: list[float]
    server: list[int]
    queue: list[int]  # Q_URINAL / Q_MEN / Q_WOMEN, or -1 when walking straight in
    switches: list[tuple[float, int, int]]  # (time, server, access)
    queue_log: list[tuple[float, int, int, int]]  # (time, urinal queue, men's, women's)

    def __init__(self, n: int) -> None:
        self.start = [0.0] * n
        self.end = [0.0] * n
        self.server = [-1] * n
        self.queue = [-2] * n
        self.switches = []
        self.queue_log = []


def simulate_run(
    stream: Stream,
    kind: Sequence[int],
    acc: Sequence[int],
    par: EngineParams,
    *,
    detail: bool = False,
    changes: Sequence[tuple[float, int, int]] = (),
    downtime: float = 0.0,
    record: Record | None = None,
    t0: float = 0.0,
    unfinished: str = "stranded",
) -> RunStats:
    """Run one episode.

    ``changes`` is a time-ordered list of ``(time, server, new_access)`` for
    tidal stalls; a switch is applied at the given time if the stall is free,
    otherwise as soon as its occupant leaves.  With ``downtime`` > 0 a stall is
    cleaned (unavailable) for that many seconds after switching.

    Visitors still queued when the simulation stops had no fixture they could
    ever use.  With ``unfinished="stranded"`` (the solver's view) they poison
    the mean wait to infinity; with ``unfinished="censored"`` (a day replay,
    which simply ran out of day) they count as having waited until the end.
    """
    t = stream.t
    female = stream.female
    poop = stream.poop
    svc = stream.svc
    n = len(t)
    ns = len(kind)
    s_mu = par.s_mu
    s_mix = par.s_mix
    pee_stall = par.men_pee_in_stalls
    n_u = par.n_urinals

    stats = RunStats()
    stats.servers = [0, 0, 0, 0]
    slot = [0 if kind[j] == URINAL else acc[j] + 1 for j in range(ns)]
    for s in slot:
        stats.servers[s] += 1
    if n == 0:
        return stats

    heap: list[tuple[float, int, int, int]] = []
    push = heappush
    pop = heappop
    ctr = [0]
    busy = [False] * ns
    pend = [-1] * ns
    cur = [-1] * ns
    idle = (
        [j for j in range(ns) if slot[j] == 0],
        [j for j in range(ns) if slot[j] == 1],
        [j for j in range(ns) if slot[j] == 2],
        [j for j in range(ns) if slot[j] == 3],
    )
    qu: deque[int] = deque()
    qm: deque[int] = deque()
    qw: deque[int] = deque()

    cnt = [0, 0]
    wsum = [0.0, 0.0]
    wmax = [0.0, 0.0]
    waits = stats.waits
    busy_t = stats.busy
    qlen = [0, 0, 0]
    qarea = [0.0, 0.0, 0.0]
    qmax = stats.queue_max
    last = [0.0]
    track = detail or record is not None
    # stalls men may use right now; tidal stalls move between pools during a replay
    live = [sum(1 for s in slot if s == 1 or s == 3)]

    def start(i: int, j: int, now: float) -> None:
        busy[j] = True
        cur[j] = i
        w = now - t[i] - t0
        s = female[i]
        cnt[s] += 1
        wsum[s] += w
        wmax[s] = max(wmax[s], w)
        if detail:
            waits.append(w)
            busy_t[slot[j]] += svc[i]
        if record is not None:
            record.start[i] = now
            record.server[i] = j
            if record.queue[i] == -2:
                record.queue[i] = -1
        ctr[0] += 1
        push(heap, (now + svc[i], ctr[0], _END, j))

    def q_touch(now: float) -> None:
        dt = now - last[0]
        if dt > 0.0:
            qarea[0] += qlen[0] * dt
            qarea[1] += qlen[1] * dt
            qarea[2] += qlen[2] * dt
            last[0] = now

    def leave(q: int, now: float) -> None:
        if track:
            q_touch(now)
            qlen[q] -= 1
            if record is not None:
                record.queue_log.append((now, qlen[0], qlen[1], qlen[2]))

    def join(q: int, i: int, now: float) -> None:
        if q == 0:
            qu.append(i)
        elif q == 1:
            qm.append(i)
        else:
            qw.append(i)
        if track:
            q_touch(now)
            qlen[q] += 1
            qmax[q] = max(qmax[q], qlen[q])
            if record is not None:
                record.queue[i] = q
                record.queue_log.append((now, qlen[0], qlen[1], qlen[2]))

    def pull(j: int, now: float) -> None:
        i = -1
        s = slot[j]
        if s == 0:
            if qu:
                i = qu[0]
                qu.popleft()
                leave(0, now)
        elif s == 1:
            if qm:
                i = qm[0]
                qm.popleft()
                leave(1, now)
        elif s == 2:
            if qw:
                i = qw[0]
                qw.popleft()
                leave(2, now)
        elif qm and qw:
            if t[qm[0]] <= t[qw[0]]:
                i = qm[0]
                qm.popleft()
                leave(1, now)
            else:
                i = qw[0]
                qw.popleft()
                leave(2, now)
        elif qm:
            i = qm[0]
            qm.popleft()
            leave(1, now)
        elif qw:
            i = qw[0]
            qw.popleft()
            leave(2, now)
        if i < 0:
            busy[j] = False
            idle[s].append(j)
        else:
            start(i, j, now)

    def switch(j: int, now: float, a: int) -> None:
        if (slot[j] == 1 or slot[j] == 3) != (a == MALE or a == SHARED):
            live[0] += 1 if a == MALE or a == SHARED else -1
        acc[j] = a
        slot[j] = a + 1
        if record is not None:
            record.switches.append((now, j, a))
        if downtime > 0.0:
            busy[j] = True  # being cleaned: unavailable until the UNBLOCK event
            ctr[0] += 1
            push(heap, (now + downtime, ctr[0], _UNBLOCK, j))
        else:
            busy[j] = False
            pull(j, now)  # serve whoever is already waiting, or just go idle

    def apply_change(tc: float, j: int, a: int) -> None:
        if busy[j]:
            pend[j] = a  # flips as soon as the occupant leaves
            return
        idle[slot[j]].remove(j)
        switch(j, tc, a)

    ci = 0
    nch = len(changes)
    i = 0
    while True:
        now = t[i] + t0 if i < n else INF
        while True:
            if ci < nch and (not heap or changes[ci][0] <= heap[0][0]):
                if changes[ci][0] > now:
                    break
                tc, cj, ca = changes[ci]
                ci += 1
                apply_change(tc, cj, ca)
                continue
            if heap and heap[0][0] <= now:
                time_, _, typ, j = pop(heap)
                if typ == _UNBLOCK:
                    pull(j, time_)
                    continue
                if record is not None:
                    record.end[cur[j]] = time_
                    cur[j] = -1
                if pend[j] >= 0:
                    a = pend[j]
                    pend[j] = -1
                    switch(j, time_, a)
                else:
                    pull(j, time_)
                continue
            break
        if i >= n:
            break

        if female[i]:
            if idle[2]:
                start(i, idle[2].pop(), now)
            elif idle[3]:
                start(i, idle[3].pop(), now)
            else:
                join(2, i, now)
        elif poop[i]:
            if idle[1]:
                start(i, idle[1].pop(), now)
            elif idle[3]:
                start(i, idle[3].pop(), now)
            else:
                join(1, i, now)
        elif idle[0]:
            start(i, idle[0].pop(), now)
        elif pee_stall and (idle[1] or idle[3]):
            start(i, idle[1].pop() if idle[1] else idle[3].pop(), now)
        elif not pee_stall:
            join(0, i, now)
        else:
            # both queues: predict the wait from the people already waiting
            pred_u = (len(qu) + 1) * s_mu / n_u if n_u else INF
            pred_m = (len(qm) + 1) * s_mix / live[0] if live[0] else INF
            join(1 if pred_m < pred_u else 0, i, now)
        i += 1

    end = stream.duration + t0
    if track:
        q_touch(end)
        stats.queue_mean = [a / stream.duration for a in qarea]
    stats.arrivals = n
    stats.male = cnt[0]
    stats.female = cnt[1]
    stats.wait_sum_male = wsum[0]
    stats.wait_sum_female = wsum[1]
    stats.wait_max_male = wmax[0]
    stats.wait_max_female = wmax[1]
    stats.window = stream.duration
    for queue in (qu, qm, qw):
        for i in queue:
            s = female[i]
            if unfinished == "censored":
                w = end - t[i] - t0
                if s == 0:
                    stats.male += 1
                    stats.wait_sum_male += w
                    stats.wait_max_male = max(stats.wait_max_male, w)
                else:
                    stats.female += 1
                    stats.wait_sum_female += w
                    stats.wait_max_female = max(stats.wait_max_female, w)
            else:
                stats.stranded[s] += 1
    return stats


# --------------------------------------------------------------------------- #
# Streams shared by all layouts
# --------------------------------------------------------------------------- #


class StreamCache:
    """Lazily draws the arrival stream of every ``(period, replication)``."""

    def __init__(self, scenario: Scenario, seed: int) -> None:
        self.scenario = scenario
        self.seed = seed
        self._cache: dict[tuple[int, int], Stream] = {}

    def get(self, period_index: int, rep: int) -> Stream:
        key = (period_index, rep)
        stream = self._cache.get(key)
        if stream is None:
            sc = self.scenario
            p = sc.demand.periods[period_index]
            n = len(sc.demand.periods)
            rng = Rng(stream_seed(self.seed, rep * n + period_index))
            stream = make_stream(
                rng,
                p.hours * 3600.0,
                p.rate_per_min / 60.0,
                p.female_share,
                sc.demand.male_defecation_share,
                sc.demand.female_defecation_share,
                sc.service.means(),
                sc.service.cv,
                sc.service.distribution,
            )
            self._cache[key] = stream
        return stream


def simulate_period(
    layout: Layout,
    tidal_to_female: int,
    stream: Stream,
    scenario: Scenario,
    *,
    detail: bool = False,
) -> RunStats:
    kind, acc = build_servers(layout, tidal_to_female)
    par = engine_params(
        layout, tidal_to_female, scenario.service, scenario.demand.male_defecation_share,
        scenario.policies,
    )
    return simulate_run(stream, kind, acc, par, detail=detail)


def tidal_schedule(
    layout: Layout, tidal_to_female: Sequence[int], boundaries: Sequence[float]
) -> list[tuple[float, int, int]]:
    """Access changes for a day replay.

    ``tidal_to_female[p]`` is how many tidal stalls are open to women in period
    ``p``; ``boundaries[p]`` is the wall-clock start of period ``p``.
    """
    first = (
        layout.urinals + layout.male_stalls + layout.female_stalls + layout.shared_stalls
    )
    current = tidal_to_female[0] if tidal_to_female else 0
    changes: list[tuple[float, int, int]] = []
    for p in range(1, len(tidal_to_female)):
        target = tidal_to_female[p]
        for idx in range(layout.tidal_stalls):
            want = FEMALE if idx < target else MALE
            has = FEMALE if idx < current else MALE
            if want != has:
                changes.append((boundaries[p], first + idx, want))
        current = target
    changes.sort(key=lambda c: (c[0], c[1]))
    return changes


@dataclass
class DayReplay:
    """A continuous day: per-visitor records, overall statistics and period starts."""

    record: Record
    stats: RunStats
    starts: list[float]  # wall-clock start of every period, seconds
    stream: Stream
    layout: Layout
    tide: list[int]


def simulate_day(
    layout: Layout,
    tidal_to_female: Sequence[int],
    scenario: Scenario,
    budget: SimBudget,
    *,
    downtime: float = 0.0,
) -> DayReplay:
    """Replay a whole day with the periods back to back and queues carried over.

    Unlike the solver, which scores every period as a standalone episode, the
    replay hands the queue over from one period to the next.
    """
    periods = scenario.demand.periods
    if len(tidal_to_female) != len(periods):
        raise ValueError("need one tidal assignment per period")
    cache = StreamCache(scenario, budget.seed)
    t: list[float] = []
    female = bytearray()
    poop = bytearray()
    svc: list[float] = []
    starts: list[float] = []
    clock = 0.0
    for p in range(len(periods)):
        s = cache.get(p, 0)
        starts.append(clock)
        t.extend(ti + clock for ti in s.t)
        female.extend(s.female)
        poop.extend(s.poop)
        svc.extend(s.svc)
        clock += periods[p].hours * 3600.0
    day = Stream(t, female, poop, svc, clock)
    kind, acc = build_servers(layout, tidal_to_female[0])
    par = engine_params(
        layout, tidal_to_female[0], scenario.service, scenario.demand.male_defecation_share,
        scenario.policies,
    )
    record = Record(len(t))
    stats = simulate_run(
        day,
        kind,
        acc,
        par,
        detail=True,
        record=record,
        changes=tidal_schedule(layout, tidal_to_female, starts),
        downtime=downtime,
        unfinished="censored",
    )
    return DayReplay(record, stats, starts, day, layout, list(tidal_to_female))


def period_objective(stats: RunStats) -> float:
    """Objective of one episode: the mean wait per visitor.

    Every layout sees the same visitors, so the sum of all waits — the project's
    objective — and the mean rank layouts identically.  Infinite as soon as
    anyone is stranded.
    """
    return stats.mean_all


__all__ = [
    "DayReplay",
    "EngineParams",
    "Record",
    "RunStats",
    "StreamCache",
    "build_servers",
    "engine_params",
    "period_objective",
    "simulate_day",
    "simulate_period",
    "simulate_run",
    "tidal_schedule",
]
