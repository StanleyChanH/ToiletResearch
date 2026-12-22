# Background, related work and research questions

**Why a restroom is a queueing problem, what the literature says, and what this project can and cannot claim.**

This note situates the model. It is written for a reader who comes from optimisation, simulation or social science and wants to know which parts of "potty parity" are model assumptions, which are empirical questions, and which are value judgements. It is not a systematic review; the references are the classic sources for the methods used, plus the origin of the policy debate.

---

## 1. The problem in one paragraph

"Potty parity" is the observation that women's restrooms queue longer than men's, and the policy question is how much floor area to give to women's stalls relative to men's stalls and urinals. The asymmetry is mechanical before it is anything else: a urinal occupies about a third of a stall's footprint and serves a urinating man in 30–60 seconds, whereas a stall serves both urination and defecation and takes minutes. A restroom that splits floor area 50/50 between the sexes therefore gives women far fewer *service opportunities per square metre* than men. The question this project studies is the design question that follows: given an area, a crowd, and visit time distributions, what mix of urinals, men's stalls, women's stalls, shared stalls and tidal (switchable) stalls minimises **the total time everybody spends waiting**?

---

## 2. Why "total waiting time" and not something else

Three objectives are common in the literature and in policy:

| Objective | What it optimises | What it ignores |
|---|---|---|
| **Total waiting time** (this project) | $\sum_i w_i$, the sum of every visitor's wait | distributional fairness; who waits |
| **Per-capita waiting time of women** (the "potty parity" objective) | $\bar W_f$ | men's wait, total cost |
| **Wait ratio** $\bar W_f / \bar W_m$ | relative service level between sexes | scale, total cost |

The objective is a **normative choice**, not a technical one. Total waiting time is the utilitarian choice: it minimises the aggregate time cost to society and is the natural objective for a queueing-theory formulation ($\min \sum_p N_p \bar W_p$). It can, and does, accept large sex differences in average wait as the price of reducing the total (see `docs/results.md` §RQ1). A planner who cares about fairness should either constrain the gap ($\bar W_f \le \bar W_m + \Delta$) or optimise a different objective; the model here reports $\bar W_m$, $\bar W_f$ and the tail share so the trade-off is visible, but the **ranking uses the total only**.

This project deliberately does **not** claim that total waiting time is the right policy objective. It claims that the objective is stated explicitly and the optimiser is exactly correct for it.

---

## 3. What the literature says (method sources)

The model draws on four standard ingredients; the references are in `docs/references.bib`.

* **Erlang-C for multi-server pools** (Erlang 1917) is the steady-state waiting probability for an $M/M/c$ queue; the $M/G/c$ extension with Page's correction (Page 1958) is the $W_\infty = E_c(c,a)\frac{m}{c-a}\frac{1+\mathrm{SCV}}{2}$ formula used by the estimator.
* **Heavy-traffic limits and reflected Brownian motion** (Kingman 1961; Abate & Whitt 1987; Harrison & Williams 1987) justify the finite-horizon correction: a period that starts empty never reaches steady state when $a \approx c$, and the transient of a reflected Brownian motion gives the exact damping $R(u)$ used in `analytic.py`. The heavy-traffic literature is also why the estimator's overload branch uses a Brownian envelope rather than Erlang-C.
* **Discrete-event simulation and common random numbers** (Law 2015) are the evaluation method: the solver compares layouts on the *same* arrival streams so that differences are not crowd noise.
* **The numerical constants**: the `erfc` polynomial is Abramowitz & Stegun 7.1.26.

The search itself is a **screening + ranking** heuristic (a surrogate ranks, simulation reports), a pattern common in simulation-optimisation when the decision space is small but each evaluation is expensive. It is not a new algorithm; the contribution of the project is to make the full pipeline reproducible, documented and inspectable.

---

## 4. What is a model assumption, what is an empirical claim, what is a value judgement

| Statement | Status | Where |
|---|---|---|
| Arrivals are Poisson within a period | **Assumption** (standard queueing model; bursty arrivals at a stadium half-time violate it) | `docs/algorithm.md` §2 |
| Visit lengths are lognormal with a set CV | **Assumption** (lognormal fits positive right-skewed durations; the CV is a knob) | `config.py`, `docs/algorithm.md` §2 |
| People do not balk or abandon a long queue | **Assumption** (real queues lose people; a balking model would change the optimum) | `docs/algorithm.md` §2 |
| Men jockey to the shorter queue; shared stalls serve the longest-waiting visitor | **Behavioural assumption** (a plausible equilibrium, not measured) | `docs/algorithm.md` §2 |
| Periods are scored independently in the solve | **Modelling choice** (the replay chains them; solve does not) | `docs/algorithm.md` §2.3 |
| Urinals take ~1/3 of a stall; visits 40–90 s / 300 s; 10–12 % need a stall | **Illustrative numbers**, chosen to be plausible rather than estimated | `presets.py` |
| "Sharing is worth ~15 % at the mall" | **Model result** for the illustrative mall, not a claim about real malls | `docs/results.md` §RQ3 |
| "Total waiting time is the objective" | **Value judgement** (utilitarian) | `docs/results.md` §2, above |
| "A restroom should give women more stalls" | **Not a claim of this project** — the model returns whichever layout minimises the stated objective for the stated inputs | — |

The presets are deliberately labelled illustrative in the README and in the demo footer. Real numbers would need field data on arrival rates, sex shares, service times (including the urination/defecation split) and the cost of floor area; the model is parameterised so those numbers can be substituted.

---

## 5. Research questions this repository can answer

The sensitivity study (`docs/results.md`, generated by `scripts/sensitivity.py`) answers four questions about the **model**:

* **RQ1** How does the optimal mix change as the crowd turns from male-heavy to female-heavy? (It moves monotonically, with a roughly eighteen-fold rise in total wait from 20 % to 80 % women, and the tidal share appears only above 50 %.)
* **RQ2** How sensitive is the answer to the stall : urinal area ratio? (Very: a factor of ~5 000 in total wait from ratio 2 to 6, and flexible stalls disappear from the optimum above ratio 3.5.)
* **RQ3** What are shared and tidal stalls worth? (Sharing ≈ 15 % at the mall; tidal stalls 0 % when the crowd does not flip; six tidal stalls at the arena where it does.)
* **RQ4** What layout does each preset get? (See `docs/results.md`.)

Questions **outside** the model's scope: construction cost, equity/fairness constraints, accessibility and family stalls, cleaning downtime, walking time, adaptive signage, and empirical validation against measured restroom queues.

---

## 6. What a richer dataset would change

Four things, in order of expected impact:

1. **Measured service-time distributions** by sex and by need (urination vs defecation), including the CV. The defaults are 40 s / 90 s for urination and 300 s for defecation with CV 0.6; the defecation share is 12 % / 10 %.
2. **Arrival profiles within a period**, because bursts (a stadium half-time, an intermission, a flight landing) are the regime where the finite-horizon correction matters most.
3. **Behavioural parameters**: the probability of abandoning a queue, the choice between urinals and stalls when both have queues, and how people react to a visible queue.
4. **Costs**: floor-area price and fixture cost per unit area, if the objective should be cost per wait-minute saved rather than wait-minutes alone.

With those, every number in the presets is a one-line change in `presets.py`; the solver, the estimator and the validation do not depend on them.

---

## 7. Further reading (entry points)

* Deacon, S. & Hughes, J. (2013). *Potty parity: the right to equal restroom access*. (legal/policy overview of the US debate)
* Gershenson, C. (2018). *Restroom queues: a simple model*. (pedagogical queueing model of restrooms)
* Any queueing-textbook chapter on $M/M/c$ and $M/G/c$, e.g. Gross, Shortle, Thompson & Harris, *Fundamentals of Queueing Theory*; the Erlang-C and heavy-traffic references above cover the formulas used here.
* Law, A. M. (2015). *Simulation Modeling and Analysis*, for common random numbers and output analysis.

> These entry points are listed for orientation; this project has not verified every claim attributed to them, and none of them is a source for the illustrative preset numbers.

---

## 8. Ethics and limitations statement

* The model is a **decision aid for exploring trade-offs**, not a building code, a compliance tool, or an empirical finding about any real venue.
* The objective (total waiting time) has distributional consequences: a layout that minimises it can leave one group waiting substantially longer on average. The per-group averages are always reported next to the total for this reason.
* The presets' demographic assumptions (women's share, defecation shares) are illustrative and should not be read as claims about any population.
* No personal data are collected; the browser demo runs entirely locally and stores only the language preference in `localStorage`.
