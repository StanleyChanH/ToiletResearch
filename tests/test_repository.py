"""Repository-level checks: committed artefacts match what the scripts produce."""

from __future__ import annotations

import csv
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sensitivity_tables_are_committed_and_well_formed():
    path = ROOT / "results" / "sensitivity.csv"
    assert path.exists(), "results/sensitivity.csv is missing: run scripts/sensitivity.py"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert len(rows) >= 20
    experiments = {r["experiment"] for r in rows}
    assert {"women_share_%", "stall_ratio", "flexibility", "scenario"} <= experiments
    for row in rows:
        assert row["best_layout"].startswith("U")
        assert float(row["wait_total_hours"]) > 0.0
    # the four policy variants are present and the fixed split is the baseline
    flex = {r["setting"]: r for r in rows if r["experiment"] == "flexibility"}
    assert set(flex) == {"fixed", "shared_only", "tidal_only", "both"}
    assert float(flex["fixed"]["saving_pct"]) == 0.0


def test_benchmark_and_exhaustive_tables_are_committed():
    for name, columns in (
        ("benchmark.csv", {"preset", "layouts", "overloaded", "rough", "rho"}),
        ("exhaustive.csv", {"preset", "feasible", "funnel_best", "exhaustive_rough_best", "overlap_top5"}),
    ):
        path = ROOT / "results" / name
        assert path.exists(), f"results/{name} is missing: run scripts/sensitivity.py"
        rows = list(csv.DictReader(path.open(encoding="utf-8")))
        assert rows and columns <= set(rows[0])
        for row in rows:
            if "rho" in row:
                assert 0.0 < float(row["rho"]) < 1.0


def test_results_figures_exist_and_are_svg():
    for name in ("sensitivity.svg", "rho.svg"):
        text = (ROOT / "docs" / "figures" / name).read_text(encoding="utf-8")
        assert text.startswith("<svg") and text.rstrip().endswith("</svg>")


def test_documents_cross_reference_existing_files():
    docs = ROOT / "docs"
    for name in ("algorithm.md", "algorithm.zh-CN.md", "results.md", "results.zh-CN.md",
                 "background.md", "background.zh-CN.md"):
        text = (docs / name).read_text(encoding="utf-8")
        assert len(text.splitlines()) > 60, name
        # check relative links to local files resolve, skipping anchors and URLs
        for target in re.findall(r"\]\(([^)#][^)]*)\)", text):
            if target.startswith(("http", "mailto:")):
                continue
            assert (docs / target).exists(), f"{name}: broken link {target}"


def test_readmes_are_translations_of_each_other_in_structure():
    en = (ROOT / "README.md").read_text(encoding="utf-8")
    zh = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    en_heads = [line for line in en.splitlines() if line.startswith("## ")]
    zh_heads = [line for line in zh.splitlines() if line.startswith("## ")]
    assert len(en_heads) == len(zh_heads), (len(en_heads), len(zh_heads))
    # both link the method notes, the results and the other README
    for token in ("docs/algorithm", "docs/results", "README"):
        assert token in en and token in zh


def test_citation_metadata_mentions_the_package():
    cff = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert "cff-version: 1.2.0" in cff
    assert "StanleyChanH/ToiletResearch" in cff
    bib = (ROOT / "docs" / "references.bib").read_text(encoding="utf-8")
    assert "toilet_research" in bib and bib.count("@") >= 8


def test_scripts_import():
    for name in ("benchmark", "sensitivity"):
        module = load_script(name)
        assert hasattr(module, "main")
