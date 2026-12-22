# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-22

First public release.

### Added
- Queueing model of a restroom: Poisson arrivals per period, lognormal or
  exponential visit lengths, four fixture classes plus shared and tidal
  (switchable) stalls, FIFO queues, adaptive routing of urinating men, optional
  tidal re-assignment per period.
- Objective: the sum of all visitors' waiting time over a day (person-seconds).
- Discrete-event simulator (`simulate.py`) with common random numbers and a
  bit-reproducible 32-bit RNG (mulberry32).
- Closed-form finite-horizon estimator (`analytic.py`): Erlang-C with a
  reflected-Brownian transient, fractional capacity, and two bisection
  equilibria for the routing splits.
- Four-stage screening solver (`optimize.py`): enumerate maximal layouts →
  estimate → rough simulation of a widened screening set → candidates →
  finalists; trade-off curve and four-policy comparison.
- Presets (`mall`, `arena`, `stadium`, `office`, `night-market`) and four
  simulation budgets (`quick`, `default`, `high`, `demo`).
- Command line: `toilet optimize | presets | compare | day` (English and
  Chinese reports, JSON output).
- Single-file bilingual browser demo (`demo/index.html`) with a JavaScript
  engine that matches the Python solver to 1e-6, a day replay, trade-off chart,
  ranking, policy comparison and shareable links.
- Method notes (`docs/algorithm.md`, Chinese `docs/algorithm.zh-CN.md`),
  background and related work (`docs/background.md`, `.zh-CN.md`), results and
  sensitivity study (`docs/results.md`, `.zh-CN.md`), and reproducibility
  scripts (`scripts/benchmark.py`, `scripts/sensitivity.py`) with committed
  `results/*.csv` and `docs/figures/*.svg`.
- Citation metadata (`CITATION.cff`, `docs/references.bib`).

[1.0.0]: https://github.com/StanleyChanH/ToiletResearch/releases/tag/v1.0.0
