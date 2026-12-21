"""Configuration objects: everything a user can tune lives here."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Literal

Distribution = Literal["exponential", "lognormal"]


def _check(cond: bool, message: str) -> None:
    if not cond:
        raise ValueError(message)


@dataclass(frozen=True)
class ServiceTimes:
    """How long each kind of visit takes, in seconds.

    ``cv`` is the coefficient of variation (std-dev / mean) of a single visit
    and only applies to the ``lognormal`` distribution.
    """

    male_urination: float = 40.0
    female_urination: float = 90.0
    male_defecation: float = 300.0
    female_defecation: float = 300.0
    cv: float = 0.6
    distribution: Distribution = "lognormal"

    def validate(self) -> None:
        for name in ("male_urination", "female_urination", "male_defecation", "female_defecation"):
            _check(getattr(self, name) > 0.0, f"service time {name} must be > 0")
        _check(self.cv > 0.0, "service time cv must be > 0")
        _check(
            self.distribution in ("exponential", "lognormal"),
            "service time distribution must be 'exponential' or 'lognormal'",
        )

    def means(self) -> tuple[float, float, float, float]:
        """Order used everywhere: male pee, female pee, male poop, female poop."""
        return (
            self.male_urination,
            self.female_urination,
            self.male_defecation,
            self.female_defecation,
        )


@dataclass(frozen=True, kw_only=True)
class Period:
    """One block of the day with its own crowd (keyword-only: too easy to swap)."""

    name: str
    hours: float
    rate_per_min: float
    female_share: float
    name_en: str = ""

    def label(self, lang: str = "en") -> str:
        if lang == "zh":
            return self.name
        return self.name_en or self.name

    def validate(self) -> None:
        _check(self.hours > 0.0, f"period {self.name!r}: hours must be > 0")
        _check(self.rate_per_min >= 0.0, f"period {self.name!r}: rate must be >= 0")
        _check(
            0.0 <= self.female_share <= 1.0,
            f"period {self.name!r}: female share must be within [0, 1]",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "name_en": self.name_en,
            "hours": self.hours,
            "rate_per_min": self.rate_per_min,
            "female_share": self.female_share,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Period:
        return cls(
            name=str(data["name"]),
            hours=float(data["hours"]),
            rate_per_min=float(data["rate_per_min"]),
            female_share=float(data["female_share"]),
            name_en=str(data.get("name_en", "")),
        )


@dataclass(frozen=True)
class Demand:
    periods: tuple[Period, ...]
    male_defecation_share: float = 0.12
    female_defecation_share: float = 0.10

    def validate(self) -> None:
        _check(len(self.periods) > 0, "demand needs at least one period")
        for p in self.periods:
            p.validate()
        _check(
            any(p.rate_per_min > 0.0 for p in self.periods),
            "at least one period must have a positive arrival rate",
        )
        _check(0.0 <= self.male_defecation_share <= 1.0, "male defecation share must be in [0, 1]")
        _check(
            0.0 <= self.female_defecation_share <= 1.0, "female defecation share must be in [0, 1]"
        )

    def visitors(self) -> list[float]:
        """Expected number of visitors in each period."""
        return [p.hours * p.rate_per_min * 60.0 for p in self.periods]

    def weights(self) -> list[float]:
        """Share of the day's visitors that arrives in each period."""
        raw = [p.hours * p.rate_per_min for p in self.periods]
        total = sum(raw)
        return [r / total for r in raw]


@dataclass(frozen=True)
class Space:
    """The floor.

    Area is measured in *urinal footprints*: a urinal costs 1, a stall costs
    ``stall_per_urinal``.  Shared and tidal stalls can be made more expensive
    than a plain stall (they need an extra door), which is what the cost
    multipliers are for.
    """

    stall_per_urinal: float = 3.0
    budget: float = 30.0
    shared_cost: float = 1.2  # a door on each side costs some floor
    tidal_cost: float = 1.1  # a second lockable door, slightly cheaper

    def validate(self) -> None:
        _check(self.stall_per_urinal > 0.0, "stall/urinal area ratio must be > 0")
        _check(self.budget > 0.0, "area budget must be > 0")
        _check(self.shared_cost > 0.0, "shared stall cost multiplier must be > 0")
        _check(self.tidal_cost > 0.0, "tidal stall cost multiplier must be > 0")


@dataclass(frozen=True)
class Layout:
    """A floor plan: how many of each fixture to build."""

    urinals: int
    male_stalls: int
    female_stalls: int
    shared_stalls: int = 0
    tidal_stalls: int = 0

    @property
    def stalls(self) -> int:
        return self.male_stalls + self.female_stalls + self.shared_stalls + self.tidal_stalls

    def cost(self, space: Space) -> float:
        k = space.stall_per_urinal
        return self.urinals + k * (
            self.male_stalls
            + self.female_stalls
            + space.shared_cost * self.shared_stalls
            + space.tidal_cost * self.tidal_stalls
        )

    def women_stalls(self, tidal_to_female: int = 0) -> int:
        return self.female_stalls + self.shared_stalls + tidal_to_female

    def men_stalls(self, tidal_to_female: int = 0) -> int:
        return self.male_stalls + self.shared_stalls + self.tidal_stalls - tidal_to_female

    def code(self) -> str:
        """Short human-readable tag such as ``U3 M1 W4 S1 T2``."""
        parts = [f"U{self.urinals}", f"M{self.male_stalls}", f"W{self.female_stalls}"]
        if self.shared_stalls:
            parts.append(f"S{self.shared_stalls}")
        if self.tidal_stalls:
            parts.append(f"T{self.tidal_stalls}")
        return " ".join(parts)

    def to_dict(self) -> dict[str, int]:
        return {
            "urinals": self.urinals,
            "male_stalls": self.male_stalls,
            "female_stalls": self.female_stalls,
            "shared_stalls": self.shared_stalls,
            "tidal_stalls": self.tidal_stalls,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Layout:
        return cls(
            urinals=int(d["urinals"]),
            male_stalls=int(d["male_stalls"]),
            female_stalls=int(d["female_stalls"]),
            shared_stalls=int(d.get("shared_stalls", 0)),
            tidal_stalls=int(d.get("tidal_stalls", 0)),
        )


@dataclass(frozen=True)
class Policies:
    """Which flexibility the design is allowed to use."""

    allow_shared: bool = True
    allow_tidal: bool = True
    men_pee_in_stalls: bool = True

    def to_dict(self) -> dict[str, bool]:
        return {
            "allow_shared": self.allow_shared,
            "allow_tidal": self.allow_tidal,
            "men_pee_in_stalls": self.men_pee_in_stalls,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Policies:
        return cls(bool(d["allow_shared"]), bool(d["allow_tidal"]), bool(d["men_pee_in_stalls"]))


@dataclass(frozen=True)
class Objective:
    """What "best" means.

    The objective is the **total waiting time of everybody**: a layout is
    scored per period by the sum of every visitor's wait, and across periods by
    the sum over the day.  Service times do not depend on the layout, so the
    total time spent in the restroom differs from it by a constant.  Because
    every layout is simulated on the same visitors, ranking by the sum is the
    same as ranking by the mean wait per visitor, which is what the solver
    reports as ``score``.

    ``tail_minutes`` only picks which wait threshold is *reported*.
    """

    tail_minutes: float = 3.0

    def validate(self) -> None:
        _check(self.tail_minutes > 0.0, "tail threshold must be > 0 minutes")


@dataclass(frozen=True)
class Scenario:
    """A complete problem statement."""

    id: str
    name: str
    name_zh: str
    description: str
    description_zh: str
    service: ServiceTimes
    demand: Demand
    space: Space
    policies: Policies = field(default_factory=Policies)
    objective: Objective = field(default_factory=Objective)

    def validate(self) -> None:
        self.service.validate()
        self.demand.validate()
        self.space.validate()
        self.objective.validate()

    def with_(self, **changes: Any) -> Scenario:
        """Return a copy with nested ``section__field`` overrides applied."""
        nested: dict[str, dict[str, Any]] = {}
        flat: dict[str, Any] = {}
        for key, value in changes.items():
            if "__" in key:
                section, field_name = key.split("__", 1)
                nested.setdefault(section, {})[field_name] = value
            else:
                flat[key] = value
        out = replace(self, **flat) if flat else self
        for section, fields in nested.items():
            out = replace(out, **{section: replace(getattr(out, section), **fields)})
        out.validate()
        return out

    def to_dict(self) -> dict[str, Any]:
        s = self.service
        return {
            "id": self.id,
            "name": self.name,
            "name_zh": self.name_zh,
            "description": self.description,
            "description_zh": self.description_zh,
            "service": {
                "male_urination": s.male_urination,
                "female_urination": s.female_urination,
                "male_defecation": s.male_defecation,
                "female_defecation": s.female_defecation,
                "cv": s.cv,
                "distribution": s.distribution,
            },
            "demand": {
                "periods": [p.to_dict() for p in self.demand.periods],
                "male_defecation_share": self.demand.male_defecation_share,
                "female_defecation_share": self.demand.female_defecation_share,
            },
            "space": {
                "stall_per_urinal": self.space.stall_per_urinal,
                "budget": self.space.budget,
                "shared_cost": self.space.shared_cost,
                "tidal_cost": self.space.tidal_cost,
            },
            "policies": self.policies.to_dict(),
            "objective": {"tail_minutes": self.objective.tail_minutes},
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Scenario:
        return cls(
            id=str(d["id"]),
            name=str(d["name"]),
            name_zh=str(d.get("name_zh", d["name"])),
            description=str(d.get("description", "")),
            description_zh=str(d.get("description_zh", "")),
            service=ServiceTimes(**d["service"]),
            demand=Demand(
                periods=tuple(Period.from_dict(p) for p in d["demand"]["periods"]),
                male_defecation_share=float(d["demand"]["male_defecation_share"]),
                female_defecation_share=float(d["demand"]["female_defecation_share"]),
            ),
            space=Space(**d["space"]),
            policies=Policies.from_dict(d["policies"]),
            objective=Objective(**d["objective"]),
        )


@dataclass(frozen=True)
class SimBudget:
    """How much simulation the solver is allowed.

    * ``candidates`` layouts get a few replications (``reps``) and the
      ``finalists`` best of those get many (``final_reps``).
    * Replications per period are capped so that no single period contributes
      more than ``arrivals_per_period`` (candidates) or
      ``final_arrivals_per_period`` (finalists) simulated visitors — heavy
      crowds simply get fewer replications, which keeps the solver responsive on
      any scenario.
    * Before that, the estimated best ``screen_frac`` of the layouts (at least
      ``screen_min``, at most ``screen_max``) get a one-replication rough
      simulation that decides which layouts become candidates.
    """

    candidates: int = 16
    finalists: int = 5
    reps: int = 3
    final_reps: int = 10
    arrivals_per_period: int = 4500
    final_arrivals_per_period: int = 20000
    seed: int = 7
    screen_frac: float = 0.30
    screen_min: int = 120
    screen_max: int = 2500

    def reps_for(self, arrivals: int, final: bool = False) -> int:
        cap = self.final_arrivals_per_period if final else self.arrivals_per_period
        reps = self.final_reps if final else self.reps
        return max(1, min(reps, cap // max(arrivals, 1)))


BUDGET_PROFILES: dict[str, SimBudget] = {
    "quick": SimBudget(
        candidates=10, finalists=3, reps=2, final_reps=5, arrivals_per_period=2000,
        final_arrivals_per_period=8000, seed=7, screen_frac=0.15, screen_min=60, screen_max=600,
    ),
    "default": SimBudget(),
    "high": SimBudget(
        candidates=48, finalists=10, reps=8, final_reps=40, arrivals_per_period=12000,
        final_arrivals_per_period=80000, seed=7, screen_frac=1.0, screen_min=5000, screen_max=20000,
    ),
    # identical to the browser demo, so the two front-ends agree on a seed
    "demo": SimBudget(
        candidates=40, finalists=8, reps=4, final_reps=24, arrivals_per_period=6000,
        final_arrivals_per_period=40000, seed=7, screen_frac=0.35, screen_min=150, screen_max=3000,
    ),
}


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def floor_eps(x: float) -> int:
    """Floor that forgives floating point noise (``24 / 3 * 3`` is not always 24)."""
    return math.floor(x + 1e-9)
