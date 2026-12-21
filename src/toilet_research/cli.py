"""Command line interface: ``toilet optimize | presets | compare | day``."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import replace
from functools import partial
from typing import Any

from . import __version__
from .analytic import analytic_layout
from .config import BUDGET_PROFILES, Layout, Period, Policies, Scenario, SimBudget
from .optimize import Solution, auto_jobs, compare_policies, solve
from .presets import DEFAULT_PRESET, PRESETS, get_preset, presets_json
from .simulate import INF, DayReplay, simulate_day

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _fmt_secs(seconds: float, lang: str = "en") -> str:
    """``12 s``, ``3 min 04 s`` or ``2 h 05 min``."""
    if seconds == INF or math.isnan(seconds):
        return "超载" if lang == "zh" else "overloaded"
    if seconds < 60:
        return f"{seconds:.0f} s"
    if seconds < 3600:
        minutes, rest = divmod(round(seconds), 60)
        return f"{minutes} min {rest:02d} s"
    hours, minutes = divmod(round(seconds), 3600)
    return f"{hours} h {minutes // 60:02d} min"


def _label(period: Period, lang: str) -> str:
    return period.name if lang == "zh" else (period.name_en or period.name)


def _scenario_name(sc: Scenario, lang: str) -> str:
    return sc.name_zh if lang == "zh" else sc.name


def _layout_text(layout: Layout, lang: str = "en") -> str:
    if lang == "zh":
        parts = [f"{layout.urinals} 个尿兜", f"{layout.male_stalls} 个男隔间", f"{layout.female_stalls} 个女隔间"]
        if layout.shared_stalls:
            parts.append(f"{layout.shared_stalls} 个共用")
        if layout.tidal_stalls:
            parts.append(f"{layout.tidal_stalls} 个潮汐")
    else:
        parts = [f"{layout.urinals} urinals", f"{layout.male_stalls} men's stalls",
                 f"{layout.female_stalls} women's stalls"]
        if layout.shared_stalls:
            parts.append(f"{layout.shared_stalls} shared")
        if layout.tidal_stalls:
            parts.append(f"{layout.tidal_stalls} tidal")
    return " · ".join(parts)


def _add_scenario_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--preset", "-p", default=DEFAULT_PRESET, choices=sorted(PRESETS),
                        help="illustrative scenario to start from (default: %(default)s)")
    parser.add_argument("--budget", "-b", type=float, help="floor area, in urinal footprints")
    parser.add_argument("--ratio", "-r", type=float,
                        help="area of one stall divided by the area of one urinal")
    parser.add_argument("--rate", type=float, help="override arrivals per minute in every period")
    parser.add_argument("--female-share", type=float, help="override the female share in every period")
    parser.add_argument("--no-shared", action="store_true", help="forbid shared (unisex) stalls")
    parser.add_argument("--no-tidal", action="store_true", help="forbid tidal (switchable) stalls")
    parser.add_argument("--no-pee-in-stalls", action="store_true",
                        help="men may only urinate at a urinal")
    parser.add_argument("--seed", type=int, help="random seed for the arrival streams")
    parser.add_argument("--profile", default="default", choices=sorted(BUDGET_PROFILES),
                        help="simulation budget: quick, default, high, or demo "
                             "(the browser demo's exact budget)")
    parser.add_argument("--jobs", "-j", type=int, default=1,
                        help="worker processes for the rough simulation stage; 0 picks a "
                             "sane number for this machine (default: 1, sequential)")
    parser.add_argument("--lang", default="en", choices=("en", "zh"),
                        help="language of the printed report (default: %(default)s)")


def _scenario_from_args(args: argparse.Namespace) -> Scenario:
    scenario = get_preset(args.preset)
    changes: dict[str, Any] = {}
    if args.budget is not None:
        changes["space__budget"] = args.budget
    if args.ratio is not None:
        changes["space__stall_per_urinal"] = args.ratio
    if args.rate is not None or args.female_share is not None:
        periods = []
        for p in scenario.demand.periods:
            if args.rate is not None:
                p = replace(p, rate_per_min=args.rate)
            if args.female_share is not None:
                p = replace(p, female_share=args.female_share)
            periods.append(p)
        changes["demand"] = replace(scenario.demand, periods=tuple(periods))
    base = scenario.policies
    changes["policies"] = Policies(
        allow_shared=base.allow_shared and not args.no_shared,
        allow_tidal=base.allow_tidal and not args.no_tidal,
        men_pee_in_stalls=base.men_pee_in_stalls and not args.no_pee_in_stalls,
    )
    return scenario.with_(**changes)


def _budget_from_args(args: argparse.Namespace) -> SimBudget:
    budget = BUDGET_PROFILES[args.profile]
    if args.seed is not None:
        budget = replace(budget, seed=args.seed)
    return budget


def _jobs_from_args(args: argparse.Namespace) -> int:
    return auto_jobs() if args.jobs == 0 else max(1, args.jobs)


def _progress(step: dict[str, Any]) -> None:
    labels = {"screen": "estimating layouts", "rough": "rough simulation", "simulate": "simulating"}
    if step["stage"] not in labels or step["total"] <= 0:
        return
    bar = "#" * (20 * step["done"] // step["total"])
    end = "\n" if step["done"] == step["total"] and step["stage"] == "simulate" else ""
    sys.stderr.write(f"\r  {labels[step['stage']]:<20} |{bar:<20}| {step['done']}/{step['total']}   {end}")
    sys.stderr.flush()


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #


def _header(sol: Solution, lang: str) -> list[str]:
    sc = sol.scenario
    space = sc.space
    zh = lang == "zh"
    title = f"Toilet Research · {_scenario_name(sc, lang)}"
    line = (
        f"面积预算 {space.budget:g} 个尿兜位 · 一个隔间 = {space.stall_per_urinal:g} 个尿兜位 · "
        f"共 {sol.n_layouts} 个可行布局（其中 {sol.n_overloaded} 个无法服务所有人）"
        if zh else
        f"Area budget {space.budget:g} urinal footprints · one stall = "
        f"{space.stall_per_urinal:g} urinals · {sol.n_layouts} maximal layouts "
        f"({sol.n_overloaded} cannot serve everyone at all)"
    )
    return [title, line, ""]


def render_report(sol: Solution, lang: str = "en") -> str:
    fmt = partial(_fmt_secs, lang=lang)
    best = sol.best
    sc = sol.scenario
    zh = lang == "zh"
    out = _header(sol, lang)
    out.append("推荐布局" if zh else "Recommended layout")
    out.append(f"  {best.layout.code()}   ({_layout_text(best.layout, lang)})")
    out.append(f"  占用 {best.cost:g} / {sc.space.budget:g} 面积" if zh
               else f"  uses {best.cost:g} of {sc.space.budget:g} area")
    out.append("")
    ci = 1.96 * best.se
    if zh:
        out.append(
            f"  优化目标 · 全体人员等待时间之和：每天 {best.wait_total_seconds / 3600:.2f} 人·小时"
            f"（{best.visitors_per_day:.0f} 位顾客，人均 {fmt(best.score)}，95% 置信区间 ± {fmt(ci)}）"
        )
        out.append(
            f"  男性平均等待 {fmt(best.wait_mean_male)}，女性 {fmt(best.wait_mean_female)} · "
            f"{100 * best.tail_prob:.1f}% 的人等待超过 {sc.objective.tail_minutes:g} 分钟"
        )
    else:
        out.append(
            f"  Objective · total waiting time: {best.wait_total_seconds / 3600:.2f} person-hours a day "
            f"({best.visitors_per_day:.0f} visitors, {fmt(best.score)} each, 95% CI ± {fmt(ci)})"
        )
        out.append(
            f"  Men wait {fmt(best.wait_mean_male)} and women {fmt(best.wait_mean_female)} on average · "
            f"{100 * best.tail_prob:.1f}% wait longer than {sc.objective.tail_minutes:g} min"
        )
    util = best.util
    out.append(
        f"  利用率：尿兜 {100 * util[0]:.0f}%，男隔间 {100 * util[1]:.0f}%，"
        f"女隔间 {100 * util[2]:.0f}%，共用隔间 {100 * util[3]:.0f}%"
        if zh else
        f"  Utilisation: urinals {100 * util[0]:.0f}%, men's stalls {100 * util[1]:.0f}%, "
        f"women's stalls {100 * util[2]:.0f}%, shared stalls {100 * util[3]:.0f}%"
    )
    out.append("")
    if zh:
        out.append(f"  {'时段':<14}{'潮汐→女':>8}{'男等待':>12}{'女等待':>12}{'队列峰值 男/女':>14}{'等待总和':>14}")
    else:
        out.append(f"  {'period':<22}{'tide→women':>11}{'wait men':>12}{'wait women':>13}"
                   f"{'peak queue M/W':>16}{'total wait':>14}")
    for p, n in zip(best.periods, sc.demand.visitors()):
        if p.arrivals == 0:
            continue
        tide = f"{p.tidal_to_female}/{best.layout.tidal_stalls}" if best.layout.tidal_stalls else "—"
        if zh:
            out.append(f"  {_label(p, lang):<14}{tide:>8}{fmt(p.wait_mean_male):>12}"
                       f"{fmt(p.wait_mean_female):>12}{f'{p.queue_max[1]}/{p.queue_max[2]}':>14}"
                       f"{fmt(n * p.wait_mean):>14}")
        else:
            out.append(f"  {_label(p, lang):<22}{tide:>11}{fmt(p.wait_mean_male):>12}"
                       f"{fmt(p.wait_mean_female):>13}{f'{p.queue_max[1]}/{p.queue_max[2]}':>16}"
                       f"{fmt(n * p.wait_mean):>14}")
    out.append("")
    out.append("隔间与尿兜的取舍（解析估算）" if zh else "Stalls versus urinals (closed-form estimate)")
    if zh:
        out.append(f"  {'隔间':>4}{'尿兜':>6}   {'该隔间数下的最优':<28}{'人均等待估算':>14}")
    else:
        out.append(f"  {'stalls':>6}{'urinals':>9}   {'best with this many':<28}{'est. wait':>14}")
    for point in sol.tradeoff:
        out.append(f"  {point.stalls:>6}{point.urinals:>9}   {point.layout.code():<28}"
                   f"{fmt(point.analytic_score):>14}")
    out.append("")
    out.append(f"前 {len(sol.ranking)} 个布局（仿真）" if zh else f"Top {len(sol.ranking)} layouts (simulated)")
    if zh:
        out.append(f"  {'#':>2}  {'布局':<24}{'男等待':>10}{'女等待':>10}{'等待总和':>14}{'人均 ± 标准误':>22}")
    else:
        out.append(f"  {'#':>2}  {'layout':<24}{'wait men':>10}{'wait women':>12}{'total':>10}{'mean ± s.e.':>22}")
    w_women, w_total = (10, 14) if zh else (12, 10)
    for rank, r in enumerate(sol.ranking, 1):
        total = f"{r.wait_total_seconds / 3600:.2f} 时" if zh else f"{r.wait_total_seconds / 3600:.2f} h"
        out.append(f"  {rank:>2}  {r.layout.code():<24}{fmt(r.wait_mean_male):>10}"
                   f"{fmt(r.wait_mean_female):>{w_women}}{total:>{w_total}}"
                   f"{fmt(r.score):>15} ± {fmt(r.se)}")
    out.append("")
    out.append(f"Solved in {sol.elapsed:.1f} s with seed {sol.budget.seed} · "
               "illustrative model, not a building code.")
    return "\n".join(out)


def render_presets(lang: str = "en") -> str:
    zh = lang == "zh"
    out = ["内置场景（所有数字均为示意）：" if zh else "Illustrative scenarios (all numbers are made up):", ""]
    for sc in PRESETS.values():
        out.append(f"{sc.id:<14} {_scenario_name(sc, lang)}")
        out.append(f"  {sc.description_zh if zh else sc.description}")
        out.append(f"  面积 {sc.space.budget:g} 个尿兜位（一个隔间 = {sc.space.stall_per_urinal:g} 个尿兜位）"
                   if zh else
                   f"  area {sc.space.budget:g} urinal footprints (stall = {sc.space.stall_per_urinal:g} urinals)")
        for p in sc.demand.periods:
            out.append(f"    {_label(p, lang):<28} {p.hours:>4g} h  {p.rate_per_min:>5g} /min  "
                       + (f"女性 {100 * p.female_share:.0f}%" if zh else f"women {100 * p.female_share:.0f}%"))
        out.append("")
    return "\n".join(out)


def render_compare(results: list[tuple[Policies, Solution]], lang: str = "en") -> str:
    fmt = partial(_fmt_secs, lang=lang)
    zh = lang == "zh"
    out = ["灵活性对比" if zh else "Flexibility comparison", ""]
    if zh:
        out.append(f"  {'策略':<20}{'最优布局':<26}{'男等待':>10}{'女等待':>10}{'等待总和':>12}{'人均':>12}")
    else:
        out.append(f"  {'policy':<22}{'best layout':<26}{'wait men':>10}{'wait women':>12}"
                   f"{'total':>10}{'mean':>12}")
    names = {
        (False, False): "固定男女" if zh else "fixed split",
        (True, False): "共用隔间" if zh else "shared stalls",
        (False, True): "潮汐隔间" if zh else "tidal stalls",
        (True, True): "共用 + 潮汐" if zh else "shared + tidal",
    }
    baseline_width = 10 if zh else 12
    for policies, sol in results:
        best = sol.best
        out.append(
            f"  {names[(policies.allow_shared, policies.allow_tidal)]:<22}{best.layout.code():<26}"
            f"{fmt(best.wait_mean_male):>10}{fmt(best.wait_mean_female):>{baseline_width}}"
            f"{best.wait_total_seconds / 3600:>8.2f}{' 时' if zh else ' h'}"
            f"{fmt(best.score):>12}"
        )
    out.append("")
    return "\n".join(out)


def render_day(replay: DayReplay, scenario: Scenario, lang: str = "en") -> str:
    """Replay summary: per period, how bad the queues got in one continuous day."""
    fmt = partial(_fmt_secs, lang=lang)
    record, starts, day = replay.record, replay.starts, replay.stream
    zh = lang == "zh"
    out = [
        f"用 {_layout_text(replay.layout, lang)} 连续回放一天" if zh
        else f"One continuous day with {_layout_text(replay.layout, lang)}",
        "",
    ]
    if zh:
        out.append(f"  {'时段':<14}{'到达':>8}{'男队峰值':>10}{'女队峰值':>10}{'最长等待':>12}{'时段末仍在排队':>16}")
    else:
        out.append(f"  {'period':<22}{'arrivals':>9}{'peak men':>10}{'peak women':>12}"
                   f"{'longest wait':>14}{'still queued':>14}")
    for p, period in enumerate(scenario.demand.periods):
        lo = starts[p]
        hi = starts[p + 1] if p + 1 < len(starts) else day.duration
        arrived = [i for i, t in enumerate(day.t) if lo <= t < hi]
        peak_m = peak_w = still = 0
        longest = 0.0
        for i in arrived:
            longest = max(longest, record.start[i] - day.t[i])
            if record.start[i] >= hi:
                still += 1
        for time_, _, qm, qw in record.queue_log:
            if lo <= time_ < hi:
                peak_m = max(peak_m, qm)
                peak_w = max(peak_w, qw)
        name = _label(period, lang)
        width = 14 if zh else 22
        if zh:
            out.append(f"  {name:<{width}}{len(arrived):>8}{peak_m:>10}{peak_w:>10}"
                       f"{fmt(longest):>12}{still:>16}")
        else:
            out.append(f"  {name:<{width}}{len(arrived):>9}{peak_m:>10}{peak_w:>12}"
                       f"{fmt(longest):>14}{still:>14}")
    stats = replay.stats
    longest_all = max(stats.wait_max_male, stats.wait_max_female)
    out.append("")
    out.append(
        f"  全天 {stats.arrivals} 人：男性平均等待 {fmt(stats.mean_male)}，"
        f"女性 {fmt(stats.mean_female)}，最长 {fmt(longest_all)}"
        if zh else
        f"  Day total {stats.arrivals} visitors: men wait {fmt(stats.mean_male)}, "
        f"women {fmt(stats.mean_female)}, longest {fmt(longest_all)}"
    )
    return "\n".join(out)


def parse_layout(text: str) -> Layout:
    """Accept ``"U6 M1 W3 S1 T0"``, ``"6 1 3 1 0"`` or ``"6,1,3,1,0"`` (order U, M, W, S, T)."""
    tokens = text.strip().replace(",", " ").split()
    values = {"u": 0, "m": 0, "w": 0, "s": 0, "t": 0}
    if tokens and tokens[0][0].isdigit():
        if len(tokens) != 5:
            raise ValueError("a bare layout needs five numbers: urinals, men's, women's, shared, tidal")
        return Layout(*(int(v) for v in tokens))
    for token in tokens:
        letter, number = token[0].lower(), token[1:]
        if letter not in values or not number.isdigit():
            raise ValueError(f"cannot read layout item {token!r}; use e.g. \"U6 M1 W3 S1\"")
        values[letter] = int(number)
    return Layout(values["u"], values["m"], values["w"], values["s"], values["t"])


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #


def cmd_optimize(args: argparse.Namespace) -> int:
    scenario = _scenario_from_args(args)
    budget = _budget_from_args(args)
    sol = solve(scenario, budget, progress=None if args.quiet else _progress, jobs=_jobs_from_args(args))
    if args.json:
        print(json.dumps(sol.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(render_report(sol, args.lang))
    return 0


def cmd_presets(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps(presets_json(), ensure_ascii=False, indent=2))
    else:
        print(render_presets(args.lang))
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    scenario = _scenario_from_args(args)
    budget = _budget_from_args(args)
    results = compare_policies(scenario, budget, jobs=1 if args.quiet else _jobs_from_args(args))
    if args.json:
        payload = [
            {
                "allow_shared": pol.allow_shared,
                "allow_tidal": pol.allow_tidal,
                "best": sol.best.to_dict(),
            }
            for pol, sol in results
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_header(results[0][1], args.lang)[0])
        print(render_compare(results, args.lang))
    return 0


def cmd_day(args: argparse.Namespace) -> int:
    scenario = _scenario_from_args(args)
    budget = _budget_from_args(args)
    if args.layout:
        layout = parse_layout(args.layout)
        tide = analytic_layout(layout, scenario)[1]  # the tide the closed-form estimate picks
    else:
        sol = solve(scenario, budget, progress=None if args.quiet else _progress,
                    jobs=_jobs_from_args(args))
        layout, tide = sol.best.layout, sol.best.tide
    print(render_day(simulate_day(layout, tide, scenario, budget), scenario, args.lang))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="toilet",
        description="How many stalls and urinals should a restroom have?",
    )
    parser.add_argument("--version", action="version", version=f"toilet-research {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_opt = sub.add_parser("optimize", help="find the fixture split with the smallest total wait",
                           aliases=["opt"])
    _add_scenario_flags(p_opt)
    p_opt.add_argument("--json", action="store_true", help="print the full solution as JSON")
    p_opt.add_argument("--quiet", "-q", action="store_true", help="hide the progress bar")
    p_opt.set_defaults(func=cmd_optimize)

    p_pre = sub.add_parser("presets", help="list the built-in scenarios")
    p_pre.add_argument("--json", action="store_true", help="print the scenarios as JSON")
    p_pre.add_argument("--lang", default="en", choices=("en", "zh"))
    p_pre.set_defaults(func=cmd_presets)

    p_cmp = sub.add_parser("compare", help="fixed split vs shared vs tidal vs both")
    _add_scenario_flags(p_cmp)
    p_cmp.add_argument("--json", action="store_true", help="print the comparison as JSON")
    p_cmp.add_argument("--quiet", "-q", action="store_true", help="hide the progress bar")
    p_cmp.set_defaults(func=cmd_compare)

    p_day = sub.add_parser("day", help="replay one continuous day and report the queues")
    _add_scenario_flags(p_day)
    p_day.add_argument("--layout", help="replay this layout instead of solving "
                                        "(e.g. \"U6 M1 W3 S1\" or \"6,1,3,1,0\")")
    p_day.add_argument("--quiet", "-q", action="store_true", help="hide the progress bar")
    p_day.set_defaults(func=cmd_day)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
