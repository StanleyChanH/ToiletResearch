## What changed and why

## How it was checked
- [ ] `uv run pytest`
- [ ] `uv run ruff check src tests scripts`
- [ ] `uv run python scripts/build_demo.py --check` (or rebuilt `demo/index.html` if `demo/src` changed)
- [ ] if a solver or preset changed: `scripts/benchmark.py` / `scripts/sensitivity.py` re-run and the CSV/figures committed with the text that quotes them
- [ ] if a model rule changed: `docs/algorithm.md` and `docs/algorithm.zh-CN.md` updated

## Notes for the reviewer
