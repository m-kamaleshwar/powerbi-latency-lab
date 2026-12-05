"""Shared helpers: paths, config loading, timing, console output."""
from __future__ import annotations

import json
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "config.json"
DATA_RAW = ROOT / "data" / "raw"
DATA_LEVELS = ROOT / "data" / "levels"
RESULTS = ROOT / "results"
RESULTS_RAW = RESULTS / "raw"
RESULTS_CHARTS = RESULTS / "charts"
DAX_QUERIES = ROOT / "dax" / "queries"


def load_config(path: Path | None = None) -> dict:
    with open(path or CONFIG_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def ensure_dirs() -> None:
    for d in (DATA_RAW, DATA_LEVELS, RESULTS_RAW, RESULTS_CHARTS):
        d.mkdir(parents=True, exist_ok=True)


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024.0:
            return f"{n:,.1f} {unit}"
        n /= 1024.0
    return f"{n:,.1f} PB"


@contextmanager
def timed(label: str):
    """Print how long a block took. Yields a one-key dict holding the seconds."""
    holder = {"seconds": 0.0}
    start = time.perf_counter()
    try:
        yield holder
    finally:
        holder["seconds"] = time.perf_counter() - start
        print(f"  [{holder['seconds']:7.2f}s] {label}")


def step(msg: str) -> None:
    print(f"\n==> {msg}")


def have_pyarrow() -> bool:
    try:
        import pyarrow  # noqa: F401
        return True
    except ImportError:
        return False
