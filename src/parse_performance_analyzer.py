"""Turn a Power BI Performance Analyzer export into something you can chart.

In Power BI Desktop: View > Performance analyzer > Start recording > Refresh
visuals > Export. You get a .json file that is awkward to read and impossible
to compare across runs. This flattens it into two tidy tables:

    results/raw/pa_events_<label>.csv    one row per event, with durations
    results/raw/pa_visuals_<label>.csv   one row per visual: DAX, render, other

    python src/parse_performance_analyzer.py results/raw/level0.json --label "level 0"
    python src/parse_performance_analyzer.py results/raw/*.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import RESULTS_RAW, ensure_dirs, step  # noqa: E402

QUERY_HINTS = ("query", "dax", "execution metrics")
RENDER_HINTS = ("render", "display", "visual container lifecycle")


def _parse_time(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() * 1000.0
    except ValueError:
        return None


def _duration_ms(ev: dict) -> float | None:
    metrics = ev.get("metrics") or {}
    for key in ("durationMs", "duration", "DurationMs", "totalDuration"):
        if isinstance(metrics.get(key), (int, float)):
            return float(metrics[key])
        if isinstance(ev.get(key), (int, float)):
            return float(ev[key])
    start, end = _parse_time(ev.get("start")), _parse_time(ev.get("end"))
    if start is not None and end is not None:
        return max(0.0, end - start)
    return None


def _bucket(name: str) -> str:
    low = (name or "").lower()
    if any(h in low for h in QUERY_HINTS):
        return "dax_query_ms"
    if any(h in low for h in RENDER_HINTS):
        return "render_ms"
    return "other_ms"


def _visual_title(ev: dict, by_id: dict) -> str:
    """Walk up the parent chain until an event names the visual."""
    seen = set()
    cur = ev
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        metrics = cur.get("metrics") or {}
        for key in ("visualTitle", "visualName", "title", "visualType"):
            if metrics.get(key):
                return str(metrics[key])
        parent = cur.get("parentId")
        cur = by_id.get(parent) if parent is not None else None
    return "(unnamed visual)"


def flatten(path: Path, label: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    events = payload.get("events", payload if isinstance(payload, list) else [])
    by_id = {ev.get("id"): ev for ev in events if isinstance(ev, dict)}

    rows = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        metrics = ev.get("metrics") or {}
        rows.append({
            "source_file": path.name,
            "run_label": label,
            "event_id": ev.get("id"),
            "parent_id": ev.get("parentId"),
            "event_name": ev.get("name"),
            "component": ev.get("component"),
            "visual_title": _visual_title(ev, by_id),
            "bucket": _bucket(ev.get("name", "")),
            "duration_ms": _duration_ms(ev),
            "query_text": str(metrics.get("QueryText", ""))[:2000],
        })
    events_df = pd.DataFrame(rows)
    if events_df.empty:
        print(f"  {path.name}: no events found, is this a Performance Analyzer export?")
        return events_df, pd.DataFrame()

    leaves = events_df[~events_df["event_id"].isin(events_df["parent_id"].dropna())]
    use = leaves if leaves["duration_ms"].notna().any() else events_df
    visuals = (use.pivot_table(index=["run_label", "visual_title"], columns="bucket",
                               values="duration_ms", aggfunc="sum", fill_value=0.0)
                  .reset_index())
    for col in ("dax_query_ms", "render_ms", "other_ms"):
        if col not in visuals.columns:
            visuals[col] = 0.0
    visuals["total_ms"] = visuals[["dax_query_ms", "render_ms", "other_ms"]].sum(axis=1)
    visuals = visuals.sort_values("total_ms", ascending=False)
    return events_df, visuals


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="Performance Analyzer .json export(s)")
    ap.add_argument("--label", help="run label; default is the file stem")
    args = ap.parse_args()
    ensure_dirs()

    paths = [Path(p) for pattern in args.files for p in sorted(glob.glob(pattern))]
    if not paths:
        raise SystemExit("No files matched.")

    all_visuals = []
    for path in paths:
        label = args.label or path.stem
        step(f"{path.name}  (label: {label})")
        events, visuals = flatten(path, label)
        if events.empty:
            continue
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)
        events.to_csv(RESULTS_RAW / f"pa_events_{safe}.csv", index=False)
        visuals.to_csv(RESULTS_RAW / f"pa_visuals_{safe}.csv", index=False)
        all_visuals.append(visuals)
        print(f"  {len(events)} events, {len(visuals)} visuals")
        print(visuals[["visual_title", "dax_query_ms", "render_ms", "other_ms", "total_ms"]]
              .round(1).to_string(index=False))
        print(f"\n  page total: {visuals['total_ms'].sum():,.0f} ms")

    if all_visuals:
        combined = pd.concat(all_visuals, ignore_index=True)
        combined.to_csv(RESULTS_RAW / "pa_visuals_all.csv", index=False)
        print("\n  combined -> results/raw/pa_visuals_all.csv")
        print("\nNext: python src/report.py")


if __name__ == "__main__":
    main()
