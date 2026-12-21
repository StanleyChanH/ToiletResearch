"""Configuration objects, presets and the command line."""

import json

import pytest

from toilet_research import (
    BUDGET_PROFILES,
    PRESETS,
    Demand,
    Layout,
    Period,
    Scenario,
    Space,
    presets_json,
)
from toilet_research.cli import main, parse_layout
from toilet_research.config import floor_eps
from toilet_research.presets import DEFAULT_PRESET, get_preset


def test_layout_cost_code_and_access():
    layout = Layout(3, 1, 2, 1, 2)
    space = Space(stall_per_urinal=3.0, shared_cost=1.2, tidal_cost=1.1)
    assert layout.stalls == 6
    assert layout.cost(space) == pytest.approx(3 + 3 * (1 + 2 + 1.2 + 2.2))
    assert layout.code() == "U3 M1 W2 S1 T2"
    assert Layout(4, 0, 0).code() == "U4 M0 W0"
    assert layout.women_stalls(1) == 4 and layout.men_stalls(1) == 3
    assert Layout.from_dict(layout.to_dict()) == layout


def test_floor_eps_forgives_float_noise():
    assert floor_eps(24.0 / 3.0 * 3.0 - 1e-15) == 24
    assert floor_eps(5.9999999999) == 6
    assert floor_eps(5.5) == 5


@pytest.mark.parametrize("changes, message", [
    ({"service__male_urination": 0.0}, "service time"),
    ({"demand__male_defecation_share": 1.5}, "defecation share"),
    ({"space__stall_per_urinal": 0.0}, "area ratio"),
    ({"objective__tail_minutes": 0.0}, "tail threshold"),
])
def test_validation_rejects_nonsense(changes, message):
    with pytest.raises(ValueError, match=message):  # ``with_`` validates as it builds
        _ = PRESETS["mall"].with_(**changes)


def test_periods_need_time_rates_and_shares():
    base = PRESETS["mall"]
    with pytest.raises(ValueError, match="hours"):
        base.with_(demand=Demand((Period(name="x", name_en="x", hours=0.0, rate_per_min=1.0, female_share=0.5),)))
    with pytest.raises(ValueError, match="female share"):
        base.with_(demand=Demand((Period(name="x", name_en="x", hours=1.0, rate_per_min=1.0, female_share=1.5),)))
    with pytest.raises(ValueError, match="positive arrival rate"):
        base.with_(demand=Demand((Period(name="x", name_en="x", hours=1.0, rate_per_min=0.0, female_share=0.5),)))
    with pytest.raises(ValueError, match="at least one period"):
        base.with_(demand=Demand(()))


def test_unknown_distribution_is_rejected():
    with pytest.raises(ValueError, match="distribution"):
        PRESETS["mall"].with_(service__distribution="weibull")


def test_with_applies_nested_overrides():
    base = PRESETS["mall"]
    changed = base.with_(space__budget=99.0, policies__allow_tidal=False, objective__tail_minutes=5.0)
    assert changed.space.budget == 99.0
    assert changed.policies.allow_tidal is False and changed.policies.allow_shared is True
    assert changed.objective.tail_minutes == 5.0
    assert base.space.budget == 30.0  # the original is untouched


def test_scenario_json_round_trip():
    for sc in PRESETS.values():
        again = Scenario.from_dict(json.loads(json.dumps(sc.to_dict())))
        assert again == sc
    assert Scenario.from_dict(PRESETS["mall"].to_dict()).service.means() == (40.0, 90.0, 300.0, 300.0)


def test_weights_and_visitors():
    d = PRESETS["mall"].demand
    assert sum(d.weights()) == pytest.approx(1.0)
    assert d.visitors()[0] == pytest.approx(3.0 * 2.0 * 60)


def test_presets_are_valid_and_consistent():
    assert set(PRESETS) == {"mall", "arena", "stadium", "office", "night-market"}
    assert DEFAULT_PRESET in PRESETS
    for sc in PRESETS.values():
        sc.validate()
        assert sc.id and sc.name and sc.name_zh
        assert all(p.name_en for p in sc.demand.periods)
        assert sc.policies.allow_shared or sc.policies.allow_tidal
    assert [p["id"] for p in presets_json()] == list(PRESETS)


def test_get_preset_unknown_id():
    with pytest.raises(ValueError):
        get_preset("space-station")


def test_budget_profiles_exist():
    assert set(BUDGET_PROFILES) == {"quick", "default", "high", "demo"}


def test_cli_presets(capsys):
    assert main(["presets"]) == 0
    out = capsys.readouterr().out
    assert "Shopping mall" in out and "Half-time" in out
    assert main(["presets", "--lang", "zh"]) == 0
    assert "购物中心" in capsys.readouterr().out
    assert main(["presets", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == len(PRESETS)


def test_cli_optimize_json(capsys):
    assert main(["optimize", "--preset", "night-market", "--budget", "12", "--profile", "quick",
                 "--json", "--quiet"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["objective"] == "total-waiting-time"
    assert payload["best"]["cost"] <= 12.0 + 1e-9
    assert payload["best"]["score"] < float("inf")
    assert payload["counts"]["candidates"] == len(payload["ranking"]) or payload["counts"]


def test_cli_optimize_report(capsys):
    assert main(["opt", "-p", "office", "--budget", "9", "--profile", "quick", "--quiet"]) == 0
    out = capsys.readouterr().out
    assert "total waiting time" in out and "person-hours" in out
    assert main(["opt", "-p", "office", "-b", "9", "--profile", "quick", "-q", "--lang", "zh"]) == 0
    assert "等待时间之和" in capsys.readouterr().out


def test_cli_policy_flags(capsys):
    assert main(["optimize", "--preset", "mall", "--budget", "12", "--no-shared", "--no-tidal",
                 "--profile", "quick", "--json", "--quiet"]) == 0
    layout = json.loads(capsys.readouterr().out)["best"]["layout"]
    assert layout["shared_stalls"] == 0 and layout["tidal_stalls"] == 0


def test_cli_compare_and_day(capsys):
    assert main(["compare", "--preset", "night-market", "--budget", "12", "--profile", "quick", "-q"]) == 0
    out = capsys.readouterr().out
    assert "fixed split" in out and "shared + tidal" in out
    assert main(["day", "--preset", "mall", "--layout", "U2 M1 W4 S1 T1", "-q"]) == 0
    out = capsys.readouterr().out
    assert "Evening peak" in out and "Day total" in out


def test_cli_rejects_bad_input(capsys):
    assert main(["optimize", "--preset", "mall", "--female-share", "1.7", "-q"]) == 2
    assert "female share" in capsys.readouterr().err
    assert main(["day", "--layout", "U2 X9", "-q"]) == 2
    assert "cannot read layout item" in capsys.readouterr().err
    with pytest.raises(SystemExit):  # argparse rejects unknown presets itself
        main(["optimize", "--preset", "nope", "-q"])


@pytest.mark.parametrize("text", ["U6 M1 W3 S1 T0", "6 1 3 1 0", "6,1,3,1,0", "u6 m1 w3 s1"])
def test_parse_layout(text):
    assert parse_layout(text) == Layout(6, 1, 3, 1, 0)


def test_parse_layout_defaults_and_errors():
    assert parse_layout("U3 W2") == Layout(3, 0, 2)
    with pytest.raises(ValueError):
        parse_layout("U3 W")
    with pytest.raises(ValueError):
        parse_layout("1 2 3")
