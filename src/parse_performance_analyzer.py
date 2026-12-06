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

    # A real export is a tree. Each visual refresh has one root event,
    # "Visual Container Lifecycle", whose length is the Duration Power BI shows.
    # Under it: Query > Execute Semantic Query > Execute DAX Query (the DAX
    # time) and Render (the visual display time). Each "Refresh visuals" click
    # is a UserAction_Refresh; the first one after reopening the file is cold.
    def root_of(ev: dict) -> dict:
        seen = set()
        while ev.get("parentId") in by_id and ev["id"] not in seen:
            seen.add(ev["id"])
            ev = by_id[ev["parentId"]]
        return ev

    refreshes = sorted(_parse_time(e.get("start")) for e in events
                       if isinstance(e, dict)
                       and (e.get("metrics") or {}).get("sourceLabel") == "UserAction_Refresh")
    lifecycles = [e for e in events if isinstance(e, dict)
                  and e.get("name") == "Visual Container Lifecycle" and e.get("end")]
    if not lifecycles:
        return events_df, pd.DataFrame()
    by_root: dict = {}
    for ev in events:
        if isinstance(ev, dict) and ev.get("id"):
            by_root.setdefault(root_of(ev)["id"], []).append(ev)

    out = []
    for lc in lifecycles:
        start = _parse_time(lc["start"])
        refresh_no = sum(1 for r in refreshes if r is not None and r <= start)
        desc = by_root.get(lc["id"], [])
        dax = sum(_duration_ms(e) or 0.0 for e in desc if e.get("name") == "Execute DAX Query")
        render = sum(_duration_ms(e) or 0.0 for e in desc
                     if e.get("name") == "Render" and e.get("parentId") == lc["id"])
        total = _duration_ms(lc) or 0.0
        m = lc.get("metrics") or {}
        out.append({
            "run_label": label,
            "refresh": refresh_no,
            "cache": "cold" if refresh_no <= 1 else "warm",
            "visual_id": m.get("visualId", ""),
            "visual_title": m.get("visualTitle") or m.get("visualType") or "(unnamed visual)",
            "visual_type": m.get("visualType", ""),
            "dax_query_ms": dax,
            "render_ms": render,
            "other_ms": max(0.0, total - dax - render),
            "total_ms": total,
            "end_ms": _parse_time(lc["end"]),
            "refresh_start_ms": max([r for r in refreshes if r is not None and r <= start],
                                    default=start),
        })
    visuals = pd.DataFrame(out)
    # what the user waits for: visuals load in parallel, so the page is done
    # when the slowest visual finishes, not after the sum of all of them
    page = (visuals.groupby("refresh")
                   .apply(lambda g: g["end_ms"].max() - g["refresh_start_ms"].min(),
                          include_groups=False)
                   .rename("page_wall_ms"))
    visuals = (visuals.merge(page, left_on="refresh", right_index=True)
                      .drop(columns=["end_ms", "refresh_start_ms"])
                      .sort_values(["refresh", "total_ms"], ascending=[True, False])
                      .reset_index(drop=True))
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
        print(f"  {len(events)} events, {visuals['refresh'].nunique()} refresh(es)")
        for (n, cache), g in visuals.groupby(["refresh", "cache"]):
            print(f"\n  refresh {n} ({cache}): page ready after "
                  f"{g['page_wall_ms'].iloc[0]:,.0f} ms")
            print(g[["visual_title", "dax_query_ms", "render_ms", "other_ms", "total_ms"]]
                  .round(0).to_string(index=False))

    if all_visuals:
        combined = pd.concat(all_visuals, ignore_index=True)
        combined.to_csv(RESULTS_RAW / "pa_visuals_all.csv", index=False)
        print("\n  combined -> results/raw/pa_visuals_all.csv")
        print("\nNext: python src/report.py")


if __name__ == "__main__":
    main()
