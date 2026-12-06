"""Aggregate every measurement into one table, four charts and a markdown page.

    python src/report.py                 # use whatever is in results/raw
    python src/report.py --demo          # fill results with clearly-labelled
                                         # placeholder numbers to test the charts
    python src/report.py --dark          # also write dark-mode PNGs

Inputs it looks for in results/raw:
    dax_benchmark.csv              from src/dax_benchmark.py
    pa_visuals_all.csv             from src/parse_performance_analyzer.py
    level_sizes.csv                from src/build_levels.py
    vertipaq_column_segments.csv   from src/dax_benchmark.py
"""
from __future__ import annotations

import argparse
import re
import json
import os
import sys

import textwrap

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (DATA_LEVELS, RESULTS, RESULTS_CHARTS, RESULTS_RAW,  # noqa: E402
                    ensure_dirs, human_bytes, step)

# Validated categorical slots (blue, orange, aqua, yellow, magenta) plus inks.
LIGHT = {"surface": "#ffffff", "text": "#191919", "muted": "#666666", "grid": "#e5e5e5",
         "series": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]}
DARK = {"surface": "#191919", "text": "#efefef", "muted": "#9c9c9c", "grid": "#333333",
        "series": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"]}

LEVEL_NAMES = {0: "L0 naive flat CSV", 1: "L1 typed and pruned", 2: "L2 star schema",
               3: "L3 integer + DAX rewrite", 4: "L4 daily summary table"}

DEMO_NOTE = "PLACEHOLDER NUMBERS, not measured. Replace by running the benchmark yourself."


# ------------------------------------------------------------------ chart frame

def _style(theme: dict):
    plt.rcParams.update({
        "figure.facecolor": theme["surface"], "axes.facecolor": theme["surface"],
        "savefig.facecolor": theme["surface"], "text.color": theme["text"],
        "axes.labelcolor": theme["muted"], "xtick.color": theme["muted"],
        "ytick.color": theme["muted"], "axes.edgecolor": theme["grid"],
        "font.size": 11, "axes.titlesize": 13, "legend.frameon": False,
        "axes.grid": True, "grid.color": theme["grid"], "grid.linewidth": 0.8,
        "axes.spines.top": False, "axes.spines.right": False,
    })


def _finish(fig, ax, title: str, subtitle: str, theme: dict, path, axis="x"):
    sub = "\n".join(textwrap.wrap(subtitle, 88)) or " "
    pad = 27 + 13 * (sub.count("\n"))
    ax.set_title(title, loc="left", pad=pad, color=theme["text"], fontweight="bold")
    ax.text(0, 1.012, sub, transform=ax.transAxes, color=theme["muted"],
            fontsize=9.5, va="bottom", linespacing=1.4)
    ax.grid(axis=axis, color=theme["grid"], linewidth=0.8)
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)
    print(f"    {path.name}")


def _suffix(dark: bool) -> str:
    return "_dark" if dark else ""


# ----------------------------------------------------------------------- charts

def chart_total_by_level(summary: pd.DataFrame, theme, dark, note) -> None:
    fig, ax = plt.subplots(figsize=(9, 4.6))
    labels = [LEVEL_NAMES.get(lv, f"L{lv}") for lv in summary["level"]]
    vals = summary["page_total_ms"].to_numpy()
    bars = ax.barh(labels, vals, height=0.55, color=theme["series"][0])
    ax.invert_yaxis()
    ax.set_xlabel("milliseconds, sum of five median query times (DAX benchmark, cache cleared)")
    span = vals.max() if len(vals) else 1
    for bar, v, base in zip(bars, vals, [vals[0]] * len(vals)):
        factor = f"  {base / v:,.0f}x faster" if v and base / v >= 1.5 else ""
        ax.text(v + span * 0.012, bar.get_y() + bar.get_height() / 2,
                f"{v:,.0f} ms{factor}" if v >= 100 else f"{v:,.1f} ms{factor}",
                va="center", color=theme["text"], fontsize=10)
    ax.set_xlim(0, span * 1.26)
    _finish(fig, ax, "Query engine: the same five questions at each level",
            note, theme, RESULTS_CHARTS / f"chart_01_total_by_level{_suffix(dark)}.png")


def chart_by_question(med: pd.DataFrame, theme, dark, note) -> None:
    piv = med.pivot_table(index="question", columns="level",
                          values="duration_ms", aggfunc="median")
    piv = piv.loc[piv.max(axis=1).sort_values(ascending=False).index]
    levels = sorted(piv.columns)
    fig, ax = plt.subplots(figsize=(10, 0.95 * len(piv) + 3.0))
    h = 0.76 / max(1, len(levels))
    y = np.arange(len(piv))
    for i, lv in enumerate(levels):
        offs = y + (i - (len(levels) - 1) / 2) * h
        ax.barh(offs, piv[lv].to_numpy(), height=h * 0.84,
                color=theme["series"][i % len(theme["series"])],
                label=LEVEL_NAMES.get(lv, f"L{lv}"))
    ax.set_yticks(y)
    ax.set_yticklabels(["\n".join(textwrap.wrap(t, 30)) for t in piv.index], fontsize=10)
    ax.invert_yaxis()
    # The range runs from a few milliseconds to tens of seconds, so a linear
    # axis would hide every level past the first. Log keeps all five readable.
    ax.set_xscale("log")
    lo = max(1.0, float(np.nanmin(piv.to_numpy())) * 0.6)
    ax.set_xlim(lo, float(np.nanmax(piv.to_numpy())) * 1.5)
    ax.set_xlabel("median milliseconds per query, cache cleared before each run (log scale)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.09 - 0.013 * len(piv)),
              ncols=3, fontsize=9.5, labelcolor=theme["text"])
    _finish(fig, ax, "Same five business questions, five model designs",
            note, theme, RESULTS_CHARTS / f"chart_02_by_question{_suffix(dark)}.png")


def chart_model_size(sizes: pd.DataFrame, theme, dark, note) -> None:
    agg = sizes.groupby("level", sort=False)["bytes"].sum().reset_index()
    fig, ax = plt.subplots(figsize=(9, 3.9))
    mb = agg["bytes"] / 1024 / 1024
    bars = ax.barh(agg["level"], mb, height=0.55, color=theme["series"][0])
    ax.invert_yaxis()
    ax.set_xlabel("megabytes in memory (VertiPaq)")
    for bar, v in zip(bars, mb):
        ax.text(v + mb.max() * 0.012, bar.get_y() + bar.get_height() / 2,
                f"{v:,.1f} MB", va="center", color=theme["text"], fontsize=10)
    ax.set_xlim(0, mb.max() * 1.2)
    _finish(fig, ax, "Model size inside Power BI, per level",
            note, theme, RESULTS_CHARTS / f"chart_03_model_size{_suffix(dark)}.png")


def _cold(pa: pd.DataFrame) -> pd.DataFrame:
    """Performance Analyzer exports hold a cold and a warm refresh; compare cold."""
    return pa[pa["cache"] == "cold"] if "cache" in pa.columns else pa


def _level_of(label) -> int | None:
    m = re.search(r"(\d)", str(label))
    return int(m.group(1)) if m else None


def page_ready(pa: pd.DataFrame) -> pd.DataFrame:
    """Wall-clock page time per level and refresh: visuals load in parallel, so
    the page is ready when the slowest finishes, not after the sum of all."""
    g = (pa.groupby(["run_label", "cache"])["page_wall_ms"].first()
           .unstack("cache").reset_index())
    g["level"] = g["run_label"].map(_level_of)
    return g.dropna(subset=["level"]).sort_values("level")


def chart_page_ready(pa: pd.DataFrame, theme, dark, note) -> None:
    g = page_ready(pa)
    labels = [LEVEL_NAMES.get(int(lv), f"L{lv}") for lv in g["level"]]
    y = np.arange(len(g))
    fig, ax = plt.subplots(figsize=(9.5, 0.8 * len(g) + 2.4))
    for i, (col, name) in enumerate((("cold", "first refresh after opening"),
                                     ("warm", "second refresh"))):
        vals = g[col].to_numpy()
        ax.barh(y + (i - 0.5) * 0.36, vals, height=0.32, color=theme["series"][i],
                label=name, edgecolor=theme["surface"], linewidth=2)
        for yi, v in zip(y, vals):
            ax.text(v * 1.01, yi + (i - 0.5) * 0.36, f"{v:,.0f} ms", va="center",
                    color=theme["text"], fontsize=9.5)
    ax.set_yticks(y)
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlabel("milliseconds until the last visual is drawn, Power BI Performance Analyzer")
    ax.set_xlim(0, float(np.nanmax(g[["cold", "warm"]].to_numpy())) * 1.2)
    ax.legend(loc="lower right", fontsize=9.5, labelcolor=theme["text"])
    _finish(fig, ax, "What the user waits for: the page, ready",
            note, theme, RESULTS_CHARTS / f"chart_04_pa_breakdown{_suffix(dark)}.png")


def chart_pa_breakdown(pa: pd.DataFrame, theme, dark, note) -> None:
    pa = _cold(pa)
    g = (pa.groupby("run_label")[["dax_query_ms", "render_ms", "other_ms"]]
           .sum().sort_values("dax_query_ms", ascending=False))
    fig, ax = plt.subplots(figsize=(9.5, 0.72 * len(g) + 2.6))
    left = np.zeros(len(g))
    names = {"dax_query_ms": "DAX query", "render_ms": "Visual render", "other_ms": "Other"}
    for i, col in enumerate(["dax_query_ms", "render_ms", "other_ms"]):
        vals = g[col].to_numpy()
        ax.barh(g.index, vals, left=left, height=0.62,
                color=theme["series"][i], label=names[col],
                edgecolor=theme["surface"], linewidth=2)  # 2px surface gap
        left += vals
    ax.set_xlabel("milliseconds, Power BI Performance Analyzer")
    ax.invert_yaxis()
    ax.legend(loc="lower right", ncols=3, fontsize=9.5, labelcolor=theme["text"])
    for yi, total in enumerate(left):
        ax.text(total * 1.01, yi, f"{total:,.0f} ms", va="center",
                color=theme["text"], fontsize=10)
    ax.set_xlim(0, left.max() * 1.18)
    _finish(fig, ax, "Where the wait actually goes: query time against render time",
            note, theme, RESULTS_CHARTS / f"chart_04_pa_breakdown{_suffix(dark)}.png")


# ------------------------------------------------------------------------- data

def _demo_frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    questions = ["Total consumption energy (GWh) for the whole period",
                 "Average MW per day for consumption",
                 "Peak MW by series",
                 "Average MW by month and series (matrix visual)",
                 "Consumption GWh this year vs the same period last year"]
    shape = {0: [7800, 4100, 3600, 5200, 11400], 1: [980, 720, 540, 900, 2100],
             2: [210, 165, 120, 240, 380], 3: [95, 70, 48, 110, 150],
             4: [22, 15, 11, 26, 34]}
    rows = []
    for lv, ms in shape.items():
        for qn, (q, base) in enumerate(zip(questions, ms), start=1):
            for it in range(1, 6):
                rows.append({"level": lv, "question_no": qn, "question": q,
                             "query_id": f"L{lv}_q{qn}", "iteration": it,
                             "duration_ms": base * (1 + 0.04 * ((it % 3) - 1)),
                             "counted": it > 1, "error": ""})
    bench = pd.DataFrame(rows)
    pa = pd.DataFrame([
        {"run_label": LEVEL_NAMES[0], "dax_query_ms": 32100, "render_ms": 2400, "other_ms": 900},
        {"run_label": LEVEL_NAMES[1], "dax_query_ms": 5240, "render_ms": 1500, "other_ms": 600},
        {"run_label": LEVEL_NAMES[2], "dax_query_ms": 1115, "render_ms": 980, "other_ms": 430},
        {"run_label": LEVEL_NAMES[3], "dax_query_ms": 473, "render_ms": 910, "other_ms": 400},
        {"run_label": LEVEL_NAMES[4], "dax_query_ms": 108, "render_ms": 870, "other_ms": 390},
    ])
    sizes = pd.DataFrame([
        {"level": LEVEL_NAMES[0], "bytes": 1_180_000_000},
        {"level": LEVEL_NAMES[1], "bytes": 44_000_000},
        {"level": LEVEL_NAMES[2], "bytes": 25_000_000},
        {"level": LEVEL_NAMES[4], "bytes": 1_600_000},
    ])
    return bench, pa, sizes


def provenance_note() -> str:
    """Charts must say which data they were built on. Real or synthetic."""
    path = DATA_LEVELS / "_provenance.json"
    if not path.exists():
        return ""
    try:
        prov = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if prov.get("source") == "fingrid_api":
        return f" Data: real Fingrid open data, {prov.get('rows', 0):,} rows."
    return f" Data: SYNTHETIC, {prov.get('rows', 0):,} rows, not real grid behaviour."


def _vertipaq_sizes() -> pd.DataFrame | None:
    """Model size in memory per level, from the engine's own DMVs: the latest
    real benchmark run of each level (L<level>_run<n>), segments summed."""
    seg = _read("vertipaq_column_segments.csv")
    if seg is None or "run_label" not in seg.columns:
        return None
    seg = seg[seg["run_label"].astype(str).str.fullmatch(r"L\d_run\d+")]
    if seg.empty:
        return None
    latest = seg.groupby("run_label")["captured_at"].max().reset_index()
    latest["level"] = latest["run_label"].str[1].astype(int)
    keep = latest.sort_values("captured_at").groupby("level").tail(1)
    used = seg[seg["run_label"].isin(keep["run_label"])]
    out = (used.groupby("run_label")["USED_SIZE"].sum().reset_index(name="bytes")
               .merge(keep[["run_label", "level"]], on="run_label")
               .sort_values("level"))
    out["level"] = out["level"].map(LEVEL_NAMES)
    return out[["level", "bytes"]]


def _read(name: str) -> pd.DataFrame | None:
    path = RESULTS_RAW / name
    if not path.exists():
        return None
    df = pd.read_csv(path)
    return None if df.empty else df


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--demo", action="store_true", help="use placeholder numbers")
    ap.add_argument("--dark", action="store_true", help="also write dark-mode PNGs")
    args = ap.parse_args()
    ensure_dirs()

    if args.demo:
        bench, pa, sizes = _demo_frames()
        note = DEMO_NOTE + provenance_note()
    else:
        bench, pa, sizes = _read("dax_benchmark.csv"), _read("pa_visuals_all.csv"), _vertipaq_sizes()
        note = "Measured on this machine. Method: docs/measurement-method.md. " + provenance_note()
        if bench is None and pa is None and sizes is None:
            raise SystemExit("Nothing in results/raw yet. Try: python src/report.py --demo")

    med = pd.DataFrame()
    summary = pd.DataFrame()
    if bench is not None:
        ok = bench.copy()
        if "run_label" in ok.columns and not args.demo:
            # real runs only (L<level>_run<n>); smoke tests are excluded
            ok = ok[ok["run_label"].astype(str).str.fullmatch(r"L\d_run\d+")]
        if "counted" in ok.columns:
            ok = ok[ok["counted"].astype(str).str.lower().isin(["true", "1"])]
        ok = ok[pd.to_numeric(ok["duration_ms"], errors="coerce").notna()]
        ok["duration_ms"] = ok["duration_ms"].astype(float)
        # one wording per question: the latest run's text wins, so a relabelled
        # query file does not split one question into two rows
        latest_text = ok.drop_duplicates("question_no", keep="last").set_index("question_no")["question"]
        ok["question"] = ok["question_no"].map(latest_text)
        med = (ok.groupby(["level", "question_no", "question"])["duration_ms"]
                 .median().reset_index())
        summary = (med.groupby("level")["duration_ms"].sum()
                      .reset_index(name="page_total_ms").sort_values("level"))

    step("Charts")
    for dark in ([False, True] if args.dark else [False]):
        theme = DARK if dark else LIGHT
        _style(theme)
        if not summary.empty:
            chart_total_by_level(summary, theme, dark, note)
            chart_by_question(med, theme, dark, note)
        if sizes is not None:
            chart_model_size(sizes, theme, dark, note)
        if pa is not None:
            if "page_wall_ms" in pa.columns:
                chart_page_ready(pa, theme, dark, note)
            else:
                chart_pa_breakdown(pa, theme, dark, note)

    step("Summary table")
    lines = ["# Latency results", "", f"_{note}_", ""]
    if not summary.empty:
        med.to_csv(RESULTS / "latency_by_question.csv", index=False)
        summary.to_csv(RESULTS / "latency_summary.csv", index=False)
        base = summary["page_total_ms"].iloc[0]
        if pa is not None and "page_wall_ms" in pa.columns:
            g = page_ready(pa)
            b0 = g["cold"].iloc[0]
            lines += ["## Page ready (Performance Analyzer)", "",
                      "| Level | First refresh | Second refresh | vs level 0 |",
                      "|---|---:|---:|---:|"]
            for _, r in g.iterrows():
                lines.append(f"| {LEVEL_NAMES.get(int(r['level']))} | {r['cold']:,.0f} ms | "
                             f"{r['warm']:,.0f} ms | {b0 / r['cold']:,.1f}x |")
            lines.append("")
        lines += ["## Query engine, five questions (DAX benchmark)", "",
                  "| Level | Total | vs level 0 |", "|---|---:|---:|"]
        for _, r in summary.iterrows():
            lines.append(f"| {LEVEL_NAMES.get(r['level'], r['level'])} | "
                         f"{r['page_total_ms']:,.1f} ms | {base / r['page_total_ms']:,.0f}x |")
        piv = med.pivot_table(index="question", columns="level",
                              values="duration_ms", aggfunc="median").round(0)
        lines += ["", "## Median ms per question", "",
                  piv.to_markdown(floatfmt=",.0f")]
        print(summary.to_string(index=False))
    if sizes is not None:
        agg = sizes.groupby("level", sort=False)["bytes"].sum().reset_index()
        lines += ["", "## Model size in memory (VertiPaq)", "", "| Level | Size |", "|---|---:|"]
        for _, r in agg.iterrows():
            lines.append(f"| {r['level']} | {human_bytes(r['bytes'])} |")
    if pa is not None:
        lines += ["", "## Performance Analyzer breakdown", "",
                  _cold(pa).groupby("run_label")[["dax_query_ms", "render_ms", "other_ms"]]
                    .sum().round(0).to_markdown(floatfmt=",.0f")]

    out = RESULTS / "latency_summary.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n  {out.relative_to(out.parents[1])}")


if __name__ == "__main__":
    main()
