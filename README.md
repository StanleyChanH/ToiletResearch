# Toilet Research

**How many stalls and urinals should a restroom have — and how many should go to men, to women, to either, or to whoever needs them this hour?**

Give this project a floor area, a crowd and how long visits take. It searches every way to split the area between *men's stalls*, *women's stalls*, *shared stalls*, *tidal (switchable) stalls* and *urinals*, simulates the queues, and recommends the layout with the **smallest total waiting time for everybody**.

[![CI](https://github.com/StanleyChanH/ToiletResearch/actions/workflows/ci.yml/badge.svg)](https://github.com/StanleyChanH/ToiletResearch/actions/workflows/ci.yml)
[![Play the live demo](https://img.shields.io/badge/demo-play%20in%20your%20browser-1A1C1E)](https://stanleychanh.github.io/ToiletResearch/)
[![Method](https://img.shields.io/badge/method-algorithm%20notes-1A1C1E)](docs/algorithm.md)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-1A1C1E)](https://docs.astral.sh/uv/)
[![License: MIT](https://img.shields.io/badge/license-MIT-1A1C1E)](LICENSE)
[![English](https://img.shields.io/badge/README-English-1A1C1E)](README.md)
[![中文](https://img.shields.io/badge/README-%E4%B8%AD%E6%96%87-1A1C1E)](README.zh-CN.md)

![The browser demo in English: the recommended layout for a shopping mall, with the day's replay below](docs/demo-en.png)

**Live demo: [stanleychanh.github.io/ToiletResearch](https://stanleychanh.github.io/ToiletResearch/)** · **中文说明: [README.zh-CN.md](README.zh-CN.md)**

> Try the demo first: pick a scenario, drag a slider, watch the queues replay and see the recommended layout change. Then run the CLI if you want the numbers for yourself.

- **Play with it:** open [`demo/index.html`](demo/index.html) in a browser (or the [live demo](https://stanleychanh.github.io/ToiletResearch/)). It is a single self-contained file — no server, no build step, no network — in Chinese and English. The settings live in the link: the “Copy link” button gives you a URL that reopens exactly the scenario you built.
- **Script it:** `uv run toilet optimize --preset arena` prints a report with the recommended layout, the stalls-versus-urinals trade-off and the runner-up layouts.
- **Read on** for the model, the seven knobs you can turn, and why the mall above ends up with two urinals, two men's stalls, five women's stalls, one shared stall and one tidal stall. The mathematical formulation, the four-stage solver, its complexity and the validation tables are written up in [docs/algorithm.md](docs/algorithm.md) (中文版: [docs/algorithm.zh-CN.md](docs/algorithm.zh-CN.md)).

> Every number in the presets is made up. This is a queueing-theory sandbox for exploring trade-offs, not a building code.

---

## Contents

- [Quick start](#quick-start)
- [The seven things you configure](#the-seven-things-you-configure)
- [What "optimal" means](#what-optimal-means)
- [How the solver works](#how-the-solver-works)
- [Method notes: the optimisation algorithm](#method-notes-the-optimisation-algorithm)
- [The model](#the-model)
- [Built-in scenarios](#built-in-scenarios)
- [Command line](#command-line)
- [Python API](#python-api)
- [The browser demo](#the-browser-demo)
- [What you find when you play with it](#what-you-find-when-you-play-with-it)
- [Project layout](#project-layout)
- [Development](#development)
- [License](#license)

## Quick start

The project is managed with [uv](https://docs.astral.sh/uv/) and needs Python 3.10 or newer.

```bash
uv run toilet optimize --preset mall --profile demo
```

That installs the package into a local virtual environment on first use and prints (with the demo profile; `--profile default` takes about the same time and lands on the same layout with wider error bars):

```text
Recommended layout
  U2 M2 W5 S1 T1   (2 urinals · 2 men's stalls · 5 women's stalls · 1 shared · 1 tidal)
  uses 29.9 of 30 area

  Objective · total waiting time: 5.47 person-hours a day (2400 visitors, 8 s each, 95% CI ± 2 s)
  Men wait 5 s and women 11 s on average · 0.8% wait longer than 3 min
```

A layout code reads `U<urinals> M<men's stalls> W<women's stalls> S<shared stalls> T<tidal stalls>`.

For the demo page, just open the file — double-click it, or serve the repository:

```bash
uv run python -m http.server 8000     # then visit http://localhost:8000/demo/
```

## The seven things you configure

| # | Setting | Where | Default (mall) |
|---|---------|-------|----------------|
| 1 | **Stall-to-urinal area ratio** — how many urinal footprints one stall occupies | `space.stall_per_urinal`, `--ratio` | 3.0 |
| 2 | **How long men and women take to urinate** | `service.male_urination`, `service.female_urination` | 40 s, 90 s |
| 3 | **How long men and women take to defecate** | `service.male_defecation`, `service.female_defecation` | 300 s, 300 s |
| 4 | **The crowd: arrivals per minute and the women's share** — one slider for the day, or a different rate and split per period | `demand.periods[]` (the demo's「女性占比」slider sets every period at once) | four periods, 55–60 % women |
| 5 | **Whether shared (all-gender) stalls are allowed** | `policies.allow_shared`, `--no-shared` | yes |
| 6 | **The share of men and of women who need a stall** (defecate) | `demand.male_defecation_share`, `demand.female_defecation_share` | 12 %, 10 % |
| 7 | **Whether tidal stalls are allowed** — stalls signed "men" or "women" depending on the hour | `policies.allow_tidal`, `--no-tidal` | yes |

Plus a few things the model needs and you may tune: the floor-area budget (in urinal footprints), the extra area a shared or tidal stall takes (doors on both sides), the variability and distribution of visit lengths, and whether men may urinate in a stall when the urinals are busy.

## What "optimal" means

The objective is the **sum of everyone's waiting time**: person-hours of queueing per day, across all periods, men and women alike. There is no fairness weighting. The report still shows the average wait of men and of women separately, and the share of visitors waiting longer than three minutes, so you can see who the winners and losers of a layout are — but the ranking is by the total.

A layout in which somebody has no fixture they may use at all scores infinity and is set aside; the report says how many such layouts there are.

## How the solver works

The problem is a discrete, noisy black-box optimisation: five integer counts define a layout, the objective (everyone's total waiting time) has no closed form because visitors route adaptively between queues and service times are lognormal, and the feasible set is the few hundred to a few thousand maximal layouts that fit the area. Simulating each one properly takes thousands of visitors, so the solver runs a **four-stage screening funnel** — cheap proxies first, accurate simulation last:

1. **Enumerate** every maximal layout that fits the area (no unused corner big enough for another fixture).
2. **Estimate** each one in closed form: an Erlang-C queue for each pool of fixtures, damped by the exact transient of a reflected Brownian motion because a period starts empty, with two 12-step bisections for the routing equilibria (men split between urinals and stalls; shared stalls split between the two stall queues until their waits match). This is fast enough to score thousands of layouts (~0.1 s for 686) and ranks them well enough to prune with — Spearman ρ ≈ 0.51–0.66 against a one-replication simulation, measured in the method notes.
3. **Rough simulation** of a widened screening set (the estimate's top 30 % plus the best layout of every men's-stall and tidal-stall family), one replication per period.
4. **Candidates**: the best K layouts by rough score (K = 16 default, 40 demo), each simulated with a few replications.
5. **Finalists**: the best F candidates (5 default, 8 demo), re-simulated with many more replications (10–24 per period, tens of thousands of visitors) and ranked with standard errors. The returned layout is the best finalist — always a simulation score, never an estimate.

Every layout sees the *same* arrival streams (common random numbers, mulberry32 seeded per period and replication), so differences between layouts are not noise from different crowds. For layouts with tidal stalls the solver picks, per period, how many tidal stalls to sign for women. A solve takes 2–13 s depending on the scenario; `--profile quick|default|high|demo` trades accuracy for time, and `demo` is the exact budget the browser page uses, so page and command line agree to the digit for a given seed.

## Method notes: the optimisation algorithm

The full write-up — problem statement and notation, the finite-horizon Erlang-C estimator, the two routing equilibria, the funnel stages and their budgets, complexity, determinism, the measured funnel sizes / timings / Spearman ρ / exhaustive-search comparison, limitations and references — is in **[docs/algorithm.md](docs/algorithm.md)** (Chinese: **[docs/algorithm.zh-CN.md](docs/algorithm.zh-CN.md)**). Every table in it is produced by `uv run python scripts/benchmark.py`.

In one paragraph: the objective is $\min_L \sum_p N_p \bar W_p(L, x_p)$ over maximal layouts $L=(n_U,n_M,n_W,n_S,n_T)$ that fit the area budget; $\bar W_p$ is a simulation mean; the estimator is a surrogate; the funnel screens with one replication, ranks candidates with a few, and reports the best finalist after many. The guarantee is statistical and empirical, not exact — Section 5 of the notes says what can be missed.

## The model

- **Arrivals** follow a Poisson process in each period; periods have their own rate and women's share. Visitors arrive, join a queue, are served first-come-first-served and leave. Nobody gives up.
- **Visit lengths** are lognormal by default (exponential optional) with the means you set, independent of which fixture is used.
- **Who uses what.** Women use women's, shared, or tidal stalls signed for women. Men urinate at a urinal if one is free; otherwise they use a stall they may enter (men's, shared, or a tidal stall signed for men), or join whichever queue — urinal or stall — looks shorter. Men defecate in a stall. A **shared** stall goes to whoever has waited longest across both queues. A **tidal** stall flips between "men" and "women" at period boundaries, once its occupant leaves.
- **Periods are scored independently** from an empty floor: everyone who arrives during the period is eventually served, and waiting time is counted until service starts. The `day` command and the demo's replay instead chain the periods into one continuous day so that queues carry over.
- **Area.** A urinal is one footprint; a stall is `stall_per_urinal` footprints; a shared or tidal stall costs a little more (doors on two sides).

The *Model assumptions* section at the bottom of the demo page says the same in plain words.

## Built-in scenarios

| Preset | The crowd | Area | What the solver recommends (default budget) |
|--------|-----------|------|---------------------------------------------|
| `mall` | steady all day, mild evening peak, 55–60 % women | 30 | `U2 M2 W5 S1 T1` — sharing absorbs the evening peak |
| `arena` | family expo, then a male-heavy esports final, then a concert with 80 % women | 42 | `U3 M0 W4 S2 T6` — most stalls are tidal |
| `stadium` | almost nobody needs a stall until half-time sends everyone at once | 60 | `U14 M2 W11 S1 T1` — urinals, urinals, urinals |
| `office` | two commute peaks and a lunch rush | 33 | `U2 M2 W6 S1 T1` |
| `night-market` | short visits, a late bar crowd | 21 | `U2 M1 W3 S1 T1` |

All numbers are illustrative. List them with `uv run toilet presets` (`--lang zh` for Chinese).

## Command line

```text
toilet optimize [--preset NAME] [--budget N] [--ratio R] [--rate R] [--female-share S]
                [--no-shared] [--no-tidal] [--no-pee-in-stalls] [--seed N]
                [--profile quick|default|high|demo] [--jobs N] [--lang en|zh] [--json] [--quiet]
toilet presets  [--lang en|zh] [--json]
toilet compare  [same scenario flags as optimize]        # fixed split vs shared vs tidal vs both
toilet day      [same flags] [--layout "U2 M2 W5 S1 T1"]  # replay one continuous day
```

- `optimize` (alias `opt`) is the main command. `--budget` is the area in urinal footprints; `--rate` and `--female-share` override every period at once. `--json` prints the full solution, including every finalist's per-period statistics.
- `compare` solves the same building four times — fixed split, shared stalls only, tidal stalls only, both — so you can read off what each kind of flexibility is worth:

  ```text
    policy                best layout                 wait men  wait women     total        mean
    fixed split           U3 M2 W7                        14 s         9 s    7.38 h        11 s
    shared stalls         U2 M2 W6 S1                      5 s        13 s    6.31 h         9 s
    tidal stalls          U3 M2 W7                        14 s         9 s    7.38 h        11 s
    shared + tidal        U2 M2 W5 S1 T1                   5 s        13 s    6.31 h         9 s
  ```

- `day` replays the periods back to back and reports peak queue lengths and the longest wait per period, for the recommended layout or one you name.
- `--jobs 0` runs the rough-simulation stage in worker processes. It is opt-in because the results are identical either way; the sequential default is the most portable.

## Python API

```python
from toilet_research import (
    BUDGET_PROFILES, Layout, PRESETS, analytic_layout, simulate_day, solve,
)

# Start from a preset and change what you like.  Nested fields use section__field.
scenario = PRESETS["arena"].with_(
    space__budget=50.0,                 # a bigger floor
    service__female_urination=75.0,     # faster visits
    policies__allow_tidal=False,        # no switchable stalls
)

solution = solve(scenario, BUDGET_PROFILES["demo"])
best = solution.best
print(best.layout.code())               # U2 M0 W5 S9: nine shared stalls
print(round(best.wait_total_seconds / 3600, 2), "person-hours a day")
for period in best.periods:
    print(period.name_en, round(period.wait_mean_female, 1), "s average wait for women")

# Replay the recommendation as one continuous day (one tidal assignment per period)
replay = simulate_day(best.layout, best.tide, scenario, BUDGET_PROFILES["demo"])
print(round(max(replay.stats.wait_max_male, replay.stats.wait_max_female)), "s longest wait")

# The closed-form estimate on its own — milliseconds per layout.
# Layout(urinals, men's stalls, women's stalls, shared stalls, tidal stalls)
print(round(analytic_layout(Layout(2, 2, 5, 1, 1), PRESETS["mall"])[0], 1), "s estimated")
```

`solve()` accepts a `progress` callback that receives `{"stage": "screen" | "rough" | "simulate", "done": n, "total": n}` dictionaries, and `solution.to_dict()` is JSON-serialisable (`Infinity` becomes `null`). The scenario object round-trips through `Scenario.to_dict()` / `Scenario.from_dict()`.

## The browser demo

`demo/index.html` is generated from `demo/src/` by `scripts/build_demo.py`. It embeds:

- **the presets and the demo budget, straight from the Python package**, so the page and the CLI cannot drift apart;
- **`engine.js`**, a line-by-line port of the model and solver to JavaScript, down to the random-number generator. With the same seed it returns the same recommended layout as Python — `tests/test_parity_js.py` checks this on several preset/budget pairs;
- the interface: scenario preset chips and a settings panel for the seven knobs above (a single **women's share** slider showing men's/women's percentages and daily head-counts, crowd-by-period editing for time-varying ratios, and an "advanced" section), a sticky results nav (layout · replay · trade-off · ranking · comparison) with a **Copy link** button, the recommended layout drawn as a row of door plates, a plain-language **“what this layout does”** list (crowd split, how much area the urinals take, what the shared and tidal stalls are doing), a replay of a whole day (press play or scrub the timeline; jump to the busiest moment; locks turn red, the tidal stall changes its sign, the three queues fill up; click any fixture), the stalls-versus-urinals trade-off chart, a clickable ranked table with each runner-up's gap to the best, and a one-click comparison of the four policies with a one-sentence verdict.

Everything runs in the browser; nothing is sent anywhere. The page remembers your language choice.

## What you find when you play with it

A few things the sandbox makes visible:

- **Urinals are cheap seats.** A urinal serves a man in about 40 seconds in a third of the area of a stall, so with a male-heavy crowd (the stadium) the solver fills the wall with them. With a female-heavy crowd it tears them out.
- **Sharing is worth about 15 % at the mall** (7.4 → 6.3 person-hours a day): one stall serving the longer of two queues absorbs the evening peak without sitting idle in the afternoon.
- **Tidal stalls shine when the crowd flips** — the arena's day is 45 % women in the morning and 80 % at the concert, so most stalls become switchable — and are worth nothing when it does not (the mall's tide stays "women" all day).
- **Fifteen minutes of half-time beat an hour of careful planning**: the stadium's problem is a single burst, and no split of 60 footprints keeps the women's queue short there.
- **Area has a knee.** The trade-off chart is on a log scale because the wait falls by a factor of ten with every extra stall until it flattens; after the knee, more area buys almost nothing.

## If this was useful

- ★ **Star the repository** if you want more queueing-theory toys like this.
- Open an issue with a scenario we got wrong or a knob you want (e.g. cleaning downtime, accessibility stalls, child-height urinals).
- The live page is served from `main` by GitHub Pages; `index.html` at the root redirects to `demo/index.html`.

## Project layout

```text
src/toilet_research/
  rng.py        mulberry32, the arrival streams, lognormal/exponential draws
  config.py     Scenario (service, demand, space, policies, objective), Layout, SimBudget
  analytic.py   Erlang-C with a finite-horizon correction; the fast Estimator
  simulate.py   the discrete-event engine; period and day replays; records
  optimize.py   enumeration, screening, the funnel, Solution, compare_policies
  presets.py    the built-in scenarios
  cli.py        the `toilet` command
demo/
  index.html    generated single-file demo (open this)
  src/          style.css, body.html, i18n.js, engine.js, app.js
index.html          redirect to demo/index.html (GitHub Pages root)
scripts/build_demo.py
scripts/benchmark.py   reproducible measurements behind docs/algorithm.md
tests/          unit tests, queueing-theory checks against exact recursions, JS parity
docs/algorithm.md, docs/algorithm.zh-CN.md   the optimisation method
docs/demo.png, docs/demo-en.png   screenshots used by the READMEs
```

## Development

```bash
uv sync                                   # environment with the dev group
uv run pytest                             # about a hundred tests, under a minute
uv run ruff check src tests scripts       # lint
uv run python scripts/build_demo.py       # regenerate demo/index.html after editing demo/src
```

The test suite checks the engine against exact M/M/1 and multi-server recursions, Erlang-C against brute force, the finite-horizon correction against simulation, that Python and JavaScript agree on the solution dictionary to 1e-6, and that the committed `demo/index.html` is up to date (`scripts/build_demo.py --check` is what CI runs).

## License

MIT — see [LICENSE](LICENSE).
