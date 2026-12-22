# Convenience targets; every command runs through uv.
.PHONY: help install test lint demo demo-check benchmark sensitivity sensitivity-quick check all

help:
	@echo "make install          uv sync"
	@echo "make test             pytest (skips JS parity tests without node)"
	@echo "make lint             ruff check"
	@echo "make demo             rebuild demo/index.html from demo/src"
	@echo "make demo-check       fail if demo/index.html is stale"
	@echo "make benchmark        timing / funnel tables (docs/algorithm.md)"
	@echo "make sensitivity      results/*.csv and docs/figures/*.svg (docs/results.md)"
	@echo "make check            lint + demo-check + tests"
	@echo "make all              check + benchmark + sensitivity + demo"

install:
	uv sync

test:
	uv run pytest

lint:
	uv run ruff check src tests scripts

demo:
	uv run python scripts/build_demo.py

demo-check:
	uv run python scripts/build_demo.py --check

benchmark:
	uv run python scripts/benchmark.py

sensitivity:
	uv run python scripts/sensitivity.py

sensitivity-quick:
	uv run python scripts/sensitivity.py --quick

check: lint demo-check test

all: check benchmark sensitivity demo
