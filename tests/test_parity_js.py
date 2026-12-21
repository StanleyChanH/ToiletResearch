"""The browser demo must give the same answer as the Python package.

``demo/index.html`` embeds a JavaScript port of the model and the solver.  These tests
run that port under Node and compare its output with the package.  They are skipped
when Node is not installed.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from toilet_research import BUDGET_PROFILES, PRESETS, presets_json, solve
from toilet_research.rng import Rng

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "demo" / "index.html"

# Loads the engine, evaluates ``expr`` (from the JSON on stdin) and prints the result.
HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const ctx = { console, Date, Error };
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx, { filename: 'engine.js' });
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(eval(input.expr)));
"""
SOLVE = "ctx.LooEngine.solve(input.scenario, input.budget).toDict()"
FIRST_DRAWS = "input.seeds.map((s) => { const r = ctx.LooEngine.mulberry32(s); return [r(), r(), r(), r()]; })"

node = shutil.which("node")
requires_node = pytest.mark.skipif(node is None, reason="Node is not installed")
requires_page = pytest.mark.skipif(not PAGE.exists(), reason="demo/index.html has not been built")


def run_js(tmp_path: Path, expr: str, **payload: object) -> object:
    engine = tmp_path / "engine.js"
    engine.write_text(engine_source(), encoding="utf-8")
    out = subprocess.run(
        [node, "-e", HARNESS, str(engine)],
        input=json.dumps({"expr": expr, **payload}),
        text=True,
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=300,
    )
    return json.loads(out.stdout)


def engine_source() -> str:
    match = re.search(r'<script id="engine">\n(.*?)\n</script>', PAGE.read_text(encoding="utf-8"), re.DOTALL)
    assert match, 'demo/index.html has no <script id="engine"> block'
    return match.group(1)


def nearly(a: object, b: object, path: str = "", tol: float = 1e-6) -> None:
    if isinstance(a, dict):
        assert isinstance(b, dict) and set(a) == set(b), f"keys differ at {path}: {set(a) ^ set(b)}"
        for key in a:
            nearly(a[key], b[key], f"{path}.{key}", tol)
    elif isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), f"length differs at {path}: {len(a)} vs {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            nearly(x, y, f"{path}[{i}]", tol)
    elif a is None or b is None:  # JSON writes infinity as null
        inf = float("inf")
        assert (a is None and b == inf) or (b is None and a == inf), f"null mismatch at {path}: {a!r} vs {b!r}"
    elif isinstance(a, float) or isinstance(b, float):
        if a == b:
            return
        assert abs(a - b) <= tol * max(1.0, abs(a), abs(b)), f"value differs at {path}: {a} vs {b}"
    else:
        assert a == b, f"value differs at {path}: {a!r} vs {b!r}"


def load_build():
    spec = importlib.util.spec_from_file_location("build_demo", ROOT / "scripts" / "build_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module.build


@requires_node
@requires_page
@pytest.mark.parametrize("seed", [0, 123456789, 2**32 - 1])
def test_js_rng_draws_the_same_numbers(tmp_path: Path, seed: int) -> None:
    draws = run_js(tmp_path, FIRST_DRAWS, seeds=[seed])[0]
    rng = Rng(seed)
    assert draws == [rng.random() for _ in range(4)]


@pytest.mark.parametrize(
    ("preset", "profile"),
    [("night-market", "quick"), ("mall", "demo"), ("office", "quick"), ("stadium", "quick")],
)
@requires_node
@requires_page
def test_js_solver_matches_python(preset: str, profile: str, tmp_path: Path) -> None:
    scenario, budget = PRESETS[preset], BUDGET_PROFILES[profile]
    py = solve(scenario, budget).to_dict()
    js = run_js(tmp_path, SOLVE, scenario=scenario.to_dict(), budget=vars(budget))
    assert py["best"]["code"] == js["best"]["code"]
    nearly(py, js)


@requires_page
def test_demo_is_up_to_date() -> None:
    assert load_build()() == PAGE.read_text(encoding="utf-8"), (
        "demo/index.html is stale: run `uv run python scripts/build_demo.py`"
    )


@requires_page
def test_demo_embeds_the_presets_and_demo_budget() -> None:
    match = re.search(
        r'<script id="loo-data" type="application/json">(.*?)</script>', PAGE.read_text(encoding="utf-8"), re.DOTALL
    )
    assert match
    data = json.loads(match.group(1).replace("<\\/", "</"))
    assert data["presets"] == presets_json()
    assert data["budget"] == vars(BUDGET_PROFILES["demo"])


@requires_page
def test_demo_is_self_contained() -> None:
    page = PAGE.read_text(encoding="utf-8")
    for pattern in (r'<link[^>]+href="https?://', r'<script[^>]+src=', r"@import", r'url\(\s*["\']?https?://'):
        assert not re.search(pattern, page), f"demo/index.html references an external resource ({pattern})"
