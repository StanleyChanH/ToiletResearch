# The optimisation method

**How the solver decides how many stalls, shared stalls, tidal stalls and urinals to build, and why it can be trusted.**

This document is the reference for the model, the algorithmic pipeline, its complexity and its validation. It describes the code in `src/toilet_research/`; every number in the tables was produced by `scripts/benchmark.py` (`uv run python scripts/benchmark.py`) on the committed version of this repository and can be reproduced with that command.

---

## 1. Problem statement

### 1.1 Decision variables

A restroom is described by five non-negative integers

$$
L = (n_U,\; n_M,\; n_W,\; n_S,\; n_T)
$$

the numbers of **urinals**, **men's stalls**, **women's stalls**, **shared (all-gender) stalls** and **tidal (switchable) stalls**. The short code is `U<n_U> M<n_M> W<n_W> S<n_S> T<n_T>`.

A **period** $p \in \{1,\dots,P\}$ is a stretch of the day with a constant arrival rate $\lambda_p$ (visitors per second), a women's share $f_p$ and a duration $D_p$ (seconds), so the expected number of arrivals is $N_p = \lambda_p D_p$. The arrival-weighted period weights are

$$
w_p = \frac{\lambda_p D_p}{\sum_q \lambda_q D_q}, \qquad \sum_p w_p = 1,
$$

and the visitor mix in period $p$ is $\lambda_{m,p} = (1-f_p)\lambda_p$ men and $\lambda_{f,p} = f_p \lambda_p$ women.

### 1.2 Feasibility

Let $k$ be the area of one stall in urinal footprints (`stall_per_urinal`), and let $c_S, c_T \ge 1$ be the area premiums of a shared or tidal stall (`shared_cost`, `tidal_cost`, because both need a door on each side). A layout fits the area budget $B$ when

$$
\mathrm{cost}(L) \;=\; n_U + k\,\bigl(n_M + n_W + c_S n_S + c_T n_T\bigr) \;\le\; B .
$$

A layout is **infeasible in a period** if some visitor class has no fixture it may use at all, or if the offered load exceeds capacity for the whole horizon: for example a women's queue with $c_F = n_W + n_S + x$ stalls and no women's fixture at all when $c_F = 0$, or an overloaded pool whose backlog never clears. Such a layout gets objective $+\infty$ and is reported as *overloaded*.

### 1.3 Objective

The decision criterion is the **sum of everybody's waiting time over a day** — the total time visitors spend queueing, in seconds:

$$
J(L, \mathbf{x}) \;=\; \sum_{p=1}^{P} N_p \,\bar W_p(L, x_p),
$$

where $x_p \in \{0,\dots,n_T\}$ is the number of tidal stalls opened to women in period $p$ and $\bar W_p$ is the expected wait per visitor in period $p$ (men and women pooled). There is **no fairness weighting**; the per-sex averages and the share waiting longer than a threshold are reported for diagnosis only.

Because $N_p$ is a constant, minimising $J$ is equivalent to minimising the visitor-weighted mean wait $\bar W = \sum_p w_p \bar W_p$, which is the quantity the solver actually ranks on (`score`).

The **tidal assignment** $\mathbf{x} = (x_1,\dots,x_P)$ is a second-stage decision: for each period the solver picks the $x_p$ that minimises $\bar W_p(L, x_p)$. In a replay tidal stalls flip at period boundaries once their occupant leaves; during the solve the periods are scored from an empty floor (Section 2.1).

### 1.4 Black-box structure

$\bar W_p(L,x)$ has no closed form for this model: the routing of men between urinals and stalls is state-dependent ("join whichever queue looks shorter"), shared stalls take the longest-waiting visitor from either queue, and service times are lognormal. The solver therefore treats $\bar W$ as a **black-box, noisy, expensive** function evaluated by discrete-event simulation, and uses a cheap **surrogate** (the closed-form estimator, Section 3) to decide where to spend simulation effort.

---

## 2. The model and its evaluator

### 2.1 The discrete-event engine (`simulate.py`)

Each period is simulated as an **episode** with arrivals from a Poisson process and service times drawn independently for every visitor (lognormal with coefficient of variation $\mathrm{cv}$, or exponential). A binary heap orders events by (time, insertion sequence); service completions are the only service events.

Arrival rules, in order of priority:

| Visitor | Fixtures tried in order |
|---|---|
| Woman | women's stalls $\to$ shared stalls $\to$ tidal stalls signed for women $\to$ join the women's stall queue |
| Man needing a stall (defecating) | men's stalls $\to$ shared stalls $\to$ tidal stalls signed for men $\to$ join the men's stall queue |
| Man urinating (when `men_pee_in_stalls` is on) | urinal if idle $\to$ men's/shared/tidal stall if idle $\to$ else join the shorter *predicted* queue |

The predicted wait for the urinal queue is $(\lvert Q_U\rvert+1)\,s_\mu / n_U$ and for the stall queue $(\lvert Q_M\rvert+1)\,s_{\mathrm{mix}} / n_{\mathrm{live}}$, where $n_{\mathrm{live}}$ is the number of stalls men may currently enter.

Service discipline:
* **FIFO** in each queue; a shared stall takes the head of whichever queue has the **longer-waiting** visitor (smallest arrival time);
* **tidal stalls** flip at period boundaries via a precomputed change list. If the stall is occupied, the flip is deferred until its occupant leaves (`pend`); an optional downtime can keep it out of service after switching;
* a visitor still queued at the end of the episode is **stranded** and makes the episode's mean infinite; in replay mode (`unfinished="censored"`) it is counted as waiting until the horizon instead.

Common random numbers: arrival streams are generated once per `(period, replication)` from a 32-bit seed by `stream_seed(seed, stream)`, so every layout evaluated in the same stage sees the **same visitors**. Differences between layouts are therefore not sampling noise (Section 6).

### 2.2 Statistics and uncertainty

For a period with $R$ replications the mean wait is $\bar W_p = \frac1R\sum_r \bar W_p^{(r)}$ and its standard error is $s_p = \sqrt{\frac{1}{R(R-1)}\sum_r(\bar W_p^{(r)}-\bar W_p)^2}$. The day-level score is the weighted average, with variance $\sum_p (w_p s_p)^2$ (the periods are independent streams). The total waiting time reported to the user is $J = \sum_p N_p \bar W_p$; since the solver is deterministic given a seed, the "95 % CI" printed next to the score is $\pm 1.96\,\mathrm{SE}$.

### 2.3 Replay mode

`simulate_day` concatenates the $P$ period streams with monotonically increasing clock offsets and runs one episode over the whole day, carrying queues across period boundaries and reporting censored waits at the end. It is used by the `day` command and by the browser replay. The optimisation scores periods independently (Section 2.1) with all arrivals served within the episode; the only difference between solve and replay is whether queues carry across period boundaries.

### 2.4 Objective and uncertainty in the solver

The solver minimises the visitor-weighted mean wait $\bar W$; multiplying by the fixed daily head-count $N = \sum_p N_p$ gives the reported total waiting time $J = N\bar W$ (seconds), shown in person-hours. The "95 % CI" printed next to the score is $\pm 1.96\,\mathrm{SE}$ of the weighted mean, with the standard error combined from the per-period replications.

---

## 3. The closed-form estimator (`analytic.py`)

The estimator is a fast surrogate whose only job is to rank and prune layouts. It models each pool of fixtures as an $M/G/c$-like queue with a **finite horizon**.

### 3.1 Pool wait

For a pool of $c$ fixtures with arrival rate $\lambda$, mean service time $m$ and squared coefficient of variation $C_s^2$ (equivalently $\mathrm{SCV}=C_s^2$), the offered load is $a = \lambda m$ erlangs. Let $u$ be the number of **relaxation times** in the horizon $D$:

$$
u = \frac{(c-a)^2 D}{2\,(a + c\,\mathrm{SCV})\,m}.
$$

* **Under-loaded** ($a<c$): the steady-state expected wait is

$$
W_\infty = E_c(c,a)\,\frac{m}{c-a}\,\frac{1+\mathrm{SCV}}{2},
$$

where $E_c(c,a)$ is the Erlang-C probability,
$$
E_c(c,a) = \frac{\dfrac{a^c}{c!}\,\dfrac{1}{1-a/c}}{\displaystyle\sum_{k=0}^{c-1}\frac{a^k}{k!} + \dfrac{a^c}{c!}\,\dfrac{1}{1-a/c}},
$$
and a period starts empty, so the steady-state value is damped by the exact transient of a **reflected Brownian motion** started at zero and averaged over the horizon:

$$
R(u) = \frac{1}{u}\int_0^u \Bigl[\operatorname{erf}\sqrt{t} - 2t\,\operatorname{erfc}\sqrt{t} + 2\sqrt{t/\pi}\,e^{-t}\Bigr]\,dt
\;\xrightarrow[\text{evaluate}]{}\; \frac{u-\tfrac14-(u^2+u-\tfrac14)\operatorname{erfc}\sqrt{u} + (u^{3/2}+\tfrac12\sqrt{u})\,\pi^{-1/2}e^{-u}}{u},
\qquad W = W_\infty R(u).
$$

$R(0)=0$ and $R(\infty)=1$; near the load limit $u\to 0$, $R(u)\sim \frac{8}{3\sqrt\pi}\sqrt{u}$, which is the critical $O(\sqrt t)$ behaviour of a reflected Brownian motion.

* **Over-loaded** ($a\ge c$): the backlog grows at drift $d=(a-c)/m$ with variance $v=(a+c\,\mathrm{SCV})/m$ per unit time, and the expected queue is approximated by the Brownian envelope $\sqrt{(dt)^2 + 2vt/\pi}$, averaged over the horizon with Simpson's rule on four points.

Fractional $c$ is interpolated linearly between $\lfloor c\rfloor$ and $\lceil c\rceil$ — this is how the estimator represents a non-integer split of shared capacity (a women's pool of $n_W+n_S+x-\sigma n_S$ stalls); for $c<1$ the queue is a single server working at speed $c$, i.e. $W(\lambda,c,m,\mathrm{SCV},D) = W(\lambda,1,m/c,\mathrm{SCV},Dc)$.

### 3.2 Two routing equilibria

Given a layout and a period, the estimator has to split flow between overlapping pools. Both splits are **one-dimensional root-findings** on $[0,1]$, solved by 12-step bisection of a monotone "gap" function:

1. **Men's split** $\phi\in[0,1]$ — the share of urinating men who end up in the stall queue. At $\phi$, $\lambda_1(1-\phi)$ urinals-bound men and $\lambda_2+\lambda_1\phi$ stall-bound men (where $\lambda_1=\lambda_m(1-q_m)$ are urinating men and $\lambda_2=\lambda_m q_m$ defecating men) give waits $W_U(\phi)$ and $W_S(\phi)$; $\phi$ is chosen so that $W_S(\phi)-W_U(\phi)$ changes sign.
2. **Shared-stall split** $\sigma\in[0,1]$ — the share of shared capacity used by women. Women see $c_F - (1-\sigma)n_S$ stalls and men see $c_M - \sigma n_S$; $\sigma$ equalises the two **stall-queue** waits (urinals are not shared). The resulting allocation is an equilibrium of the "whoever waited longest" rule: a shared stall goes to the side whose stall queue has the longer wait.

The resulting per-period score is $\bar W_p = (\lambda_m \bar W_m + \lambda_f \bar W_f)/(\lambda_m+\lambda_f)$, and a period is infeasible if either side's wait is infinite.

### 3.3 Cache and per-layout estimate

The men's waits depend on the layout only through $(n_U, c_M, \text{period})$, so the estimator caches a curve of $(W_m, W_S, \phi)$ on a $0.25$-stall grid for each `(period, urinals)` pair and interpolates in between. For a layout with tidal stalls, the estimator evaluates every $x\in\{0,\dots,n_T\}$ per period and keeps the best, exactly like the simulation.

### 3.4 What the estimator is and is not

It is a **surrogate used for pruning**, not the objective: it ignores correlation between queues, approximates lognormal service by $M/G/c$ moments, and treats the routing equilibrium as static. Its rank correlation with one-replication simulation is measured in Section 6 (Spearman $\rho \approx 0.5$–$0.66$ across the presets), which is why the solver never reports an estimate and why the screening set is *widened* (Section 4.3). The reported score is always a simulation score.

---

## 4. The algorithm: a four-stage screening funnel

The number of feasible layouts grows very quickly with the budget: for the presets it ranges from 216 (`night-market`, budget 21) to 7 628 (`stadium`, budget 60), and the count is $O(B^4)$ in the worst case. Scoring every layout with enough replications would take hours. The solver therefore uses **optimistic screening followed by progressively more accurate simulation**.

```
Stage 0  enumerate maximal layouts           O(#layouts)            cheap
Stage 1  closed-form estimate                ~0.1–1 s               surrogate
Stage 2  rough simulation (1 replication)    ~0.5–4 s               screens
Stage 3  candidates (few replications)       ~1–5 s                 ranking
Stage 4  finalists (many replications)       ~1–10 s                answer
```

### 4.1 Enumeration of maximal layouts

`enumerate_layouts(space, policies)` lists every **maximal** layout that fits the budget: one where the leftover area cannot hold any further fixture. Any non-maximal layout is dominated by a layout that adds a fixture of the cheapest kind, so it can be skipped; this reduces the candidate set by a constant factor without losing an optimum.

The enumeration loops in a fixed order — total stalls $s=0,1,\dots$, then tidal $n_T$, shared $n_S$, and men's stalls $n_M$ ascending — and appends the layout when

$$
\mathrm{leftover} = B - k\bigl(n_M+n_W+c_S n_S+c_T n_T\bigr) \ge 0,
\quad n_U = \lfloor \mathrm{leftover}\rfloor,\quad
\mathrm{leftover}-n_U+1e-9 < \rho,
$$

where $\rho = \min(1, k\min\{1,c_S,c_T\})$ is the smallest possible area of any fixture. Ties are broken by this enumeration order, in both Python and the JavaScript engine, so the two front-ends are deterministic and identical.

### 4.2 Stage 1 — analytic estimate

For every layout the estimator computes the weighted estimate $\hat J(L)=\sum_p w_p \hat W_p(L)$ and the tidal assignment $\hat{\mathbf{x}}$. Layouts with $\hat J=\infty$ (some visitor class cannot be served) are removed as **overloaded**. The rest are sorted by $\hat J$; the sorted list is kept for the trade-off curve (best layout for each stall count, `_tradeoff`).

### 4.3 Stage 2 — rough simulation with a widened screening set

The estimator has known blind spots, so the set that goes on to simulation is not simply its top $\alpha$:

* the **top** $\max(\lceil \alpha n\rceil, m_{\min})$ layouts (clamped to $m_{\max}$), where $n$ is the number of feasible layouts ($\alpha = 0.30$, $m_{\min}=120$, $m_{\max}=2500$ in the default budget; in the demo budget $\alpha=0.35$, $m_{\min}=150$, $m_{\max}=3000$);
* **plus the best-estimated layout of every men's-stall family** $\{L : n_M = j\}$ and **every tidal-stall family** $\{L : n_T = j\}$, because the estimator tends to underrate dedicated men's stalls.

(`screen_set` in `optimize.py` computes this set deterministically, with integer arithmetic, so the browser builds the same set.)

Each screened layout is simulated with **one replication per period** on the common streams, using the estimated tidal assignment, giving the rough score $\tilde J(L)$.

### 4.4 Stage 3 — candidates

The best $K$ layouts of the rough ranking are simulated with $r$ replications (default $K=16$, $r=3$; demo $K=40$, $r=4$). The replication count is capped so that one period never simulates more than `arrivals_per_period` visitors: $r = \min\bigl(r_{\max}, \max(1, \lfloor A / n_p\rfloor)\bigr)$, where $n_p$ is the number of visitors the period's first stream actually contains. For each period the best tidal $x$ is chosen by total score, and the candidate score is $\bar W = \sum_p w_p \bar W_p$.

### 4.5 Stage 4 — finalists and the answer

The best $F$ candidates ($F=5$ default, $F=8$ demo) are re-simulated with many more replications ($R=10$ default, $R=24$ demo, capped the same way at `final_arrivals_per_period`), with detailed per-visitor statistics. The finalists are sorted by their simulated score; the first is returned as `best`, and the whole list is the `ranking`. The rough and candidate stages are **only filters**: a layout that is not in the finalists cannot win, and the finalists' scores are unbiased estimates of $\bar W$ on the same streams.

### 4.6 Pseudocode

```
function SOLVE(scenario, budget):
    layouts ← ENUMERATE_MAXIMAL(scenario.space, scenario.policies)
    for L in layouts:
        (est, tide[L]) ← ESTIMATOR(scenario, L)            # O(P · n_T) pool_wait calls
    feasible ← {L : est[L] < ∞};  overloaded ← layouts \ feasible
    sort feasible by est
    screen ← top α·|feasible| ∪ best of each (n_M) family ∪ best of each (n_T) family
    for L in screen:
        rough[L] ← SIMULATE_EPISODE(L, tide[L], rep = 0)   # one replication per period
    candidates ← K best of screen by rough
    for L in candidates:
        score[L] ← SIMULATE_PERIODS(L, reps = r)           # best tide per period
    finalists ← F best of candidates by score
    for L in finalists:
        score[L] ← SIMULATE_PERIODS(L, reps = R)           # detailed statistics
    return ranking = sort(finalists by score)
```

`SIMULATE_PERIODS` evaluates, for each period $p$, every tide $x\in\{0,\dots,n_T\}$ on the same $r$ (or $R$) replications and keeps the $x$ with the smallest total score; this is valid because the tide is a per-period decision and the periods are independent in the objective.

### 4.7 Complexity

Let $n$ be the number of enumerated layouts, $S$ the screened set, $P$ the number of periods and $T$ the tidal options $n_T+1$.

| Stage | Work | Mall at the demo budget |
|---|---|---|
| Enumerate | $O(n)$ | 686 layouts |
| Estimate | $O(n\,P\,T)$ pool-wait evaluations, each $O(\max c)$ for Erlang-C | 0.08 s |
| Rough | $\lvert S\rvert \cdot P \cdot n_p$ simulated visitors | 0.55 s |
| Candidates + finalists | $K \cdot r \cdot P \cdot n_p + F \cdot R \cdot P \cdot n_p$ | 2.44 s (whole solve 3.07 s) |

The estimator's cache makes the men's curve cost independent of $n_T$ and $n_M$; the dominant cost of a solve is the finalist simulation.

### 4.8 Budgets

`SimBudget` controls the accuracy/time trade-off; `BUDGET_PROFILES`:

| profile | candidates | finalists | reps | final reps | arrivals / period | final arrivals / period | screen frac / min / max |
|---|---:|---:|---:|---:|---:|---:|---|
| `quick` | 10 | 3 | 2 | 5 | 2 000 | 8 000 | 0.15 / 60 / 600 |
| `default` | 16 | 5 | 3 | 10 | 4 500 | 20 000 | 0.30 / 120 / 2500 |
| `high` | 48 | 10 | 8 | 40 | 12 000 | 80 000 | 1.00 / 5000 / 20000 |
| `demo` | 40 | 8 | 4 | 24 | 6 000 | 40 000 | 0.35 / 150 / 3000 |

`demo` is the budget embedded in the browser page; Python and JavaScript produce the same answer for the same seed (Section 7).

---

## 5. Why not exhaustive search?

Exhaustive simulation is exact but $O(n)$ times more expensive. Section 6 measures the gap on the two smallest presets: the funnel finds **4 of the 5** top layouts that exhaustive one-replication simulation would choose, and the recommended layout is within the top-5 of the exhaustive rough ranking (rank 3 for `mall`, rank 5 for `night-market`). At the default budget the exhaustive rough pass costs 1.6 s against 1.1 s for the whole funnel on `mall`, and the gap grows with the budget (7 628 layouts for `stadium`, of which the funnel screens 218–2 585 depending on the budget).

The funnel's guarantee is therefore **statistical and empirical**, not exact: the finalist set is screened by a surrogate with $\rho \approx 0.5$–$0.66$ on the tested presets, and the recommendation is the best *simulated* layout among the finalists. A layout that the estimator ranks far below the top and that is not the family best of its $(n_M, n_T)$ pair can be missed; the deterministic family-best inclusion is a heuristic guard, not a guarantee.

---

## 6. Validation

All checks are in `tests/` (around 100 tests, run by `uv run pytest`):

* **Engine vs exact recursions** — one- and multi-server queues against closed-form FIFO recursions (`test_simulate.py`), and an $M/M/c$ queue against Erlang-C to within 10 % (`test_mm_c_queue_agrees_with_erlang_c`);
* **Estimator vs simulation** — `pool_wait` against simulated $M/M/c$ waits within ±30 % across regimes including overload and a 15-minute burst (`test_pool_wait_agrees_with_simulation`); relaxation function against numerical integration; fractional capacity between neighbours; cached and uncached estimator agreement; one-sex scenarios;
* **Solver invariants** — reproducible output for a fixed seed, identical results with worker processes, a bigger budget never worsens the best layout, enumeration counts and maximality, screen-set inclusion, trade-off completeness, overload detection, progress reporting (`test_optimize.py`);
* **Python ↔ JavaScript parity** — the embedded engine in `demo/index.html` is compared with Python on four preset/budget combinations to $10^{-6}$ (`test_parity_js.py`), and the same 32-bit RNG sequence is checked against reference values;
* **The demo is self-contained** — no external resources, embedded presets equal the package presets, the built page is up to date (`test_parity_js.py`).

### 6.1 Measured tables

`uv run python scripts/benchmark.py` (demo budget, sequential; times are from the author's machine — absolute seconds will differ elsewhere, the ratios hold):

**Funnel sizes and surrogate quality**

| preset | layouts | overloaded | rough | candidates | finalists | Spearman ρ (estimate vs rough) |
|---|---:|---:|---:|---:|---:|---:|
| mall | 686 | 76 | 218 | 40 | 8 | 0.507 |
| arena | 2151 | 151 | 705 | 40 | 8 | 0.523 |
| stadium | 7628 | 272 | 2585 | 40 | 8 | 0.655 |
| office | 943 | 92 | 302 | 40 | 8 | 0.602 |
| night-market | 216 | 42 | 150 | 40 | 8 | 0.657 |

**Wall-clock time and answer** (one machine, sequential Python, demo budget)

| preset | analytic screening (s) | rough (s) | full solve (s) | best layout | mean wait | total wait (person-h/day) |
|---|---:|---:|---:|---|---:|---:|
| mall | 0.08 | 0.55 | 3.07 | `U2 M2 W5 S1 T1` | 8.2 s | 5.47 |
| arena | 0.22 | 2.57 | 12.80 | `U3 M0 W5 S3 T4` | 21.8 s | 21.83 |
| stadium | 0.88 | 3.71 | 6.14 | `U14 M2 W11 S1 T1` | 4.1 s | 1.51 |
| office | 0.15 | 0.73 | 3.07 | `U4 M1 W5 S3` | 9.3 s | 5.76 |
| night-market | 0.02 | 0.46 | 4.38 | `U2 M1 W3 S1 T1` | 27.2 s | 24.51 |

**Funnel vs exhaustive one-replication screening** (default budget; every feasible layout simulated once per period)

| preset | feasible | exhaustive-rough top 5 | funnel finalists | overlap |
|---|---:|---|---|---:|
| night-market | 200 | `U4 M0 W2 S3` `U4 M0 W2 S2 T1` `U4 M0 W1 S2 T2` `U4 M0 W3 S2` `U2 M1 W3 S1 T1` | `U2 M1 W3 S1 T1` `U3 M2 W4` `U4 M0 W2 S2 T1` `U4 M0 W1 S2 T2` `U4 M0 W2 S3` | 4 / 5 |
| mall | 664 | `U2 M2 W6 S1` `U2 M1 W6 S1 T1` `U2 M2 W5 S1 T1` `U4 M0 W5 S3` `U3 M2 W7` | `U2 M2 W5 S1 T1` `U2 M2 W6 S1` `U2 M1 W6 S1 T1` `U3 M2 W7` `U3 M0 W4 S3 T1` | 4 / 5 |

The exhaustive rough pass picks the best *one-replication* layout, whereas the funnel's recommendation comes from the finalists' many replications, so the two can differ when the true means are within the simulation noise (at the demo budget the mall's `U2 M2 W5 S1 T1` and `U2 M2 W6 S1` both score 5.47 person-hours a day).

### 6.2 Determinism

For a fixed seed the whole pipeline is deterministic: the RNG is a 32-bit mulberry32, each `(period, replication)` stream is seeded by `stream_seed(seed, stream)`, and ties are broken by enumeration order. The JavaScript port reproduces the same numbers bit-for-bit for the RNG and to $10^{-6}$ for the solution dictionary (the tolerance is for floating-point summation order in a few statistics).

---

## 7. Limitations

* **The estimator is a heuristic surrogate.** Its rank correlation with simulation is moderate; the family-best widening is a heuristic correction for a known bias (dedicated men's stalls) and does not guarantee that every good layout is screened.
* **Periods are independent in the solve.** The replay (`day`, the demo) carries queues across period boundaries; the solver does not. For a scenario whose periods are short (a stadium's 15-minute half-time) this is a modelling choice, not an approximation error, and it is reported in the assumptions.
* **Lognormal service is approximated by moments** in the estimator; the simulation samples the lognormal directly.
* **No arrival abandonment, no balking, no reneging, no walking time, no cleaning downtime** (downtime is supported by the engine but not exposed in the presets), no accessibility or family stalls.
* **The tidal decision is made per period in advance**, not adaptively as the day unfolds.
* **All preset numbers are illustrative**, not measured; the code makes no claim about real restroom design codes.

---

## 8. Reproducibility and citation

```bash
uv sync
uv run pytest                              # ~100 tests
uv run python scripts/benchmark.py         # the tables above
uv run python scripts/build_demo.py --check
uv run toilet optimize --preset mall --profile demo
```

To cite:

```bibtex
@software{toilet_research,
  title  = {Toilet Research: optimal allocation of stalls and urinals},
  author = {StanleyChanH},
  year   = {2026},
  url    = {https://github.com/StanleyChanH/ToiletResearch},
  note   = {Queueing simulation and screening-based optimisation, MIT licence}
}
```

### References

* Erlang, A. K. (1917). Solution of some problems in the theory of probabilities of significance in telephone traffic. *Nyt Tidsskrift for Matematik*.
* Page, E. (1958). Results from a queue with a non-Poisson input. *Journal of the Royal Statistical Society B*.
* Kingman, J. F. C. (1961). The single server queue in heavy traffic. *Mathematical Proceedings of the Cambridge Philosophical Society*.
* Abate, J. & Whitt, W. (1987). Transient behaviour of the $M/M/1$ queue: a reflected random walk. *ACM Transactions on Modeling and Computer Simulation*.
* Harrison, J. M. & Williams, R. J. (1987). Brownian models of feedforward queueing networks. *SIAM Journal on Applied Mathematics*.
* Abramowitz, M. & Stegun, I. A. (1964). *Handbook of Mathematical Functions*, 7.1.26 (the `erfc` polynomial).
* Law, A. M. (2015). *Simulation Modeling and Analysis*, 5th ed. — common random numbers and output analysis.
