"""Compare the regenerated results/*.csv with the committed ones.

    uv run python scripts/check_results.py              # against the working tree (no-op)
    uv run python scripts/check_results.py --against HEAD

Wall-clock columns (``time_seconds``, ``t_est``, ``t_rough``, ``funnel_time_seconds``) are
excluded: they differ between machines.  Float columns are compared with a relative
tolerance of 1e-3, because the last printed digit can differ across platforms.
"""

from __future__ import annotations

import csv
import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMING = {"time_seconds", "t_est", "t_rough", "funnel_time_seconds"}
FILES = ("sensitivity.csv", "benchmark.csv", "exhaustive.csv")


def rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def same(a: str, b: str) -> bool:
    if a == b:
        return True
    try:
        x, y = float(a), float(b)
    except ValueError:
        return False
    return abs(x - y) <= 1e-3 * max(1.0, abs(x), abs(y))


def main(argv: list[str]) -> int:
    ref = "HEAD" if "--against" in argv and "HEAD" in argv else None
    ok = True
    for name in FILES:
        path = ROOT / "results" / name
        new = rows(path.read_text(encoding="utf-8"))
        if ref:
            text = subprocess.check_output(
                ["git", "-C", str(ROOT), "show", f"{ref}:results/{name}"], text=True
            )
            old = rows(text)
        else:
            old = new
        if len(old) != len(new):
            print(f"{name}: {len(old)} rows before, {len(new)} after")
            ok = False
            continue
        for i, (o, n) in enumerate(zip(old, new)):
            for key in o:
                if key in TIMING:
                    continue
                if not same(o[key], n.get(key, "")):
                    print(f"{name} row {i + 1}: {key}: {o[key]!r} -> {n.get(key)!r}")
                    ok = False
    if ok:
        print("results/*.csv are reproducible (timing columns excluded)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
