"""Illustrative scenarios.

Every number here is *made up* to explore the model — they are plausible
round figures, not measurements.  Tune them to your own building.
"""

from __future__ import annotations

from typing import Any

from .config import Demand, Period, Scenario, ServiceTimes, Space

_MALL = Scenario(
    id="mall",
    name="Shopping mall",
    name_zh="购物中心",
    description="A steady all-day crowd with a mild evening peak; women are a little "
    "over half of the visitors.",
    description_zh="全天客流平稳，晚间略有高峰；女性顾客略多于一半。",
    service=ServiceTimes(),
    demand=Demand(
        periods=(
            Period(name="早场", name_en="Morning", hours=3.0, rate_per_min=2.0, female_share=0.55),
            Period(name="午后", name_en="Afternoon", hours=4.0, rate_per_min=3.5, female_share=0.60),
            Period(name="晚高峰", name_en="Evening peak", hours=3.0, rate_per_min=5.0, female_share=0.55),
            Period(name="夜场", name_en="Night", hours=2.0, rate_per_min=2.5, female_share=0.48),
        )
    ),
    space=Space(budget=30.0),
)

_ARENA = Scenario(
    id="arena",
    name="Multi-purpose arena",
    name_zh="体育馆",
    description="One venue, three crowds: a family expo in the morning, a male-heavy "
    "esports final in the afternoon and a concert with mostly female fans at night. "
    "The crowd flips, so tidal stalls should too.",
    description_zh="一个场馆、三种客流：上午的家庭展会、下午男性居多的电竞决赛、晚上女歌迷为主的演唱会。"
    "人流会翻转，潮汐隔间也该跟着翻。",
    service=ServiceTimes(),
    demand=Demand(
        periods=(
            Period(name="上午·展会", name_en="Morning expo", hours=4.0, rate_per_min=3.0, female_share=0.45),
            Period(name="下午·电竞决赛", name_en="Esports final", hours=4.0, rate_per_min=7.0, female_share=0.25),
            Period(name="晚上·演唱会", name_en="Concert", hours=3.0, rate_per_min=5.0, female_share=0.80),
            Period(name="散场", name_en="After the show", hours=0.5, rate_per_min=10.0, female_share=0.80),
        )
    ),
    space=Space(budget=42.0),
)

_STADIUM = Scenario(
    id="stadium",
    name="Football stadium",
    name_zh="体育场",
    description="Almost nobody needs a stall, and then half-time sends everyone at once.",
    description_zh="几乎没人需要隔间，然后中场休息时所有人一拥而上。",
    service=ServiceTimes(),
    demand=Demand(
        periods=(
            Period(name="赛前", name_en="Pre-match", hours=1.5, rate_per_min=4.0, female_share=0.30),
            Period(name="中场休息", name_en="Half-time", hours=0.25, rate_per_min=25.0, female_share=0.28),
            Period(name="赛后", name_en="Full time", hours=0.5, rate_per_min=20.0, female_share=0.28),
        ),
        male_defecation_share=0.03,
        female_defecation_share=0.03,
    ),
    space=Space(budget=60.0),
)

_OFFICE = Scenario(
    id="office",
    name="Office tower",
    name_zh="写字楼",
    description="Quiet most of the day, with a commute bump in the morning and a lunch rush.",
    description_zh="大部分时间很安静，早晚通勤有一波，午休还有一波高峰。",
    service=ServiceTimes(),
    demand=Demand(
        periods=(
            Period(name="早通勤", name_en="Morning commute", hours=2.0, rate_per_min=5.0, female_share=0.45),
            Period(name="上午", name_en="Morning", hours=2.0, rate_per_min=1.5, female_share=0.50),
            Period(name="午休", name_en="Lunch break", hours=2.0, rate_per_min=6.0, female_share=0.50),
            Period(name="下午", name_en="Afternoon", hours=4.0, rate_per_min=1.5, female_share=0.52),
            Period(name="下班", name_en="Evening", hours=2.0, rate_per_min=3.0, female_share=0.40),
        )
    ),
    space=Space(budget=33.0),
)

_NIGHT = Scenario(
    id="night-market",
    name="Night market and bars",
    name_zh="夜市与酒吧街",
    description="Families early in the evening, a male-heavy bar crowd later, and beer "
    "shortens every visit.",
    description_zh="傍晚是家庭客，深夜是男性居多的酒吧客，而且啤酒让每次都变短。",
    service=ServiceTimes(male_urination=30.0, female_urination=75.0),
    demand=Demand(
        periods=(
            Period(name="傍晚·夜市", name_en="Early evening market", hours=4.0, rate_per_min=5.0, female_share=0.50),
            Period(name="深夜·酒吧街", name_en="Late-night bars", hours=4.0, rate_per_min=7.0, female_share=0.30),
            Period(name="凌晨·散场", name_en="Small hours", hours=2.0, rate_per_min=3.0, female_share=0.35),
        ),
        male_defecation_share=0.05,
        female_defecation_share=0.05,
    ),
    space=Space(budget=21.0),
)

PRESETS: dict[str, Scenario] = {
    s.id: s for s in (_MALL, _ARENA, _STADIUM, _OFFICE, _NIGHT)
}
DEFAULT_PRESET = "mall"


def get_preset(preset_id: str) -> Scenario:
    try:
        return PRESETS[preset_id]
    except KeyError as exc:
        raise ValueError(
            f"unknown preset {preset_id!r}; choose one of {', '.join(PRESETS)}"
        ) from exc


def presets_json() -> list[dict[str, Any]]:
    """All presets as JSON-ready dicts, in display order."""
    return [s.to_dict() for s in PRESETS.values()]


__all__ = ["DEFAULT_PRESET", "PRESETS", "get_preset", "presets_json"]
