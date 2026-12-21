"""Deterministic random numbers and pre-generated arrival streams.

The browser demo (``demo/index.html``) re-implements the exact same mulberry32
generator and the exact same sampling order, so both front-ends consume
identical random streams for a given seed.  ``tests/test_parity_js.py`` guards
that promise; change one side and you must change the other.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

_M32 = 0xFFFFFFFF
_TWO32 = 4294967296.0
_TWO_PI = 6.283185307179586
_TINY = 1e-12


class Rng:
    """mulberry32 — a tiny 32-bit generator that is trivial to port."""

    __slots__ = ("_s",)

    def __init__(self, seed: int) -> None:
        self._s = seed & _M32

    def random(self) -> float:
        s = (self._s + 0x6D2B79F5) & _M32
        self._s = s
        t = ((s ^ (s >> 15)) * (s | 1)) & _M32
        t = ((t + (((t ^ (t >> 7)) * (t | 61)) & _M32)) & _M32) ^ t
        t ^= t >> 14
        return t / _TWO32


def stream_seed(base: int, stream: int) -> int:
    """Derive the 32-bit seed of the ``stream``-th arrival stream."""
    return (base + ((stream + 1) * 0x9E3779B9 & _M32)) & _M32


@dataclass
class Stream:
    """One realisation of a demand period.

    Every random draw is made *before* any layout is simulated, so all layouts
    are compared on common random numbers: the same people walk into every
    floor plan.  ``female`` is 1 for women, ``poop`` is 1 for visitors who need
    a stall to defecate, ``svc`` is the service time in seconds.
    """

    t: list[float]
    female: bytearray
    poop: bytearray
    svc: list[float]
    duration: float

    def __len__(self) -> int:  # pragma: no cover - convenience
        return len(self.t)


def _lognormal_params(mean: float, cv: float) -> tuple[float, float]:
    sigma2 = math.log(1.0 + cv * cv)
    return math.log(mean) - 0.5 * sigma2, math.sqrt(sigma2)


def sampler(mean: float, cv: float, distribution: str, rng: Rng):
    """Return a zero-argument callable drawing service times with this mean.

    ``exponential`` is the textbook M/M/c assumption; ``lognormal`` (the
    default) has a minimum-ish time and a long right tail, which is closer to
    how long people actually take.
    """
    if distribution == "exponential":
        return lambda: -math.log(1.0 - rng.random()) * mean
    if distribution == "lognormal":
        mu, sigma = _lognormal_params(mean, cv)
        return lambda: math.exp(mu + sigma * _standard_normal(rng))
    raise ValueError(f"unknown service-time distribution {distribution!r}")


def _standard_normal(rng: Rng) -> float:
    # Box-Muller: two uniforms per normal deviate, no rejection, fixed consumption.
    u1 = rng.random()
    u1 = max(u1, _TINY)
    return math.sqrt(-2.0 * math.log(1.0 - u1)) * math.cos(_TWO_PI * rng.random())


def make_stream(
    rng: Rng,
    duration: float,
    rate_per_s: float,
    female_share: float,
    male_poop_share: float,
    female_poop_share: float,
    means: Sequence[float],
    cv: float,
    distribution: str,
) -> Stream:
    """Draw arrivals for a period of ``duration`` seconds.

    ``means`` is ``(male urination, female urination, male defecation, female
    defecation)`` in seconds.  The draw order per visitor is fixed: inter-arrival
    time, sex, need, service time.
    """
    if duration <= 0.0:
        raise ValueError("duration must be positive")
    if rate_per_s < 0.0:
        raise ValueError("arrival rate must be non-negative")
    t: list[float] = []
    female = bytearray()
    poop = bytearray()
    svc: list[float] = []
    draw = [sampler(m, cv, distribution, rng) for m in means]
    if rate_per_s > 0.0:
        now = 0.0
        while True:
            u = rng.random()
            u = max(u, _TINY)
            now -= math.log(1.0 - u) / rate_per_s
            if now > duration:
                break
            is_female = rng.random() < female_share
            share = female_poop_share if is_female else male_poop_share
            is_poop = rng.random() < share
            which = (1 if is_female else 0) + (2 if is_poop else 0)  # m-pee, f-pee, m-poop, f-poop
            t.append(now)
            female.append(1 if is_female else 0)
            poop.append(1 if is_poop else 0)
            svc.append(draw[which]())
    return Stream(t, female, poop, svc, duration)
