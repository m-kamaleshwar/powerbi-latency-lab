"""Run every benchmark query against the open .pbix and record the timings.

This is the repeatable half of the lab. Performance Analyzer tells you what one
click cost; this tells you what the same five questions cost at each
optimization level, five times each, with the storage-engine cache cleared
between runs so the numbers mean something.

    python src/dax_benchmark.py --dry-run            # list queries, no engine needed
    python src/dax_benchmark.py --level 0 --label "level 0 naive"
    python src/dax_benchmark.py --level 2 --label "level 2 star"
    python src/dax_benchmark.py --vertipaq-only      # just the model size DMVs

One Power BI Desktop file holds one model, so open the .pbix for the level you
are measuring, then run the matching --level. Results append to
results/raw/dax_benchmark.csv.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, timezone

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pbi_connect  # noqa: E402
from common import DAX_QUERIES, RESULTS_RAW, ensure_dirs, load_config, step  # noqa: E402

BENCH_CSV = RESULTS_RAW / "dax_benchmark.csv"
NAME_RE = re.compile(r"^L(?P<level>\d)_q(?P<n>\d+)_(?P<slug>.+)$")

VERTIPAQ_DMVS = {
    "storage_tables": "SELECT * FROM $SYSTEM.DISCOVER_STORAGE_TABLES",
    "storage_columns": "SELECT * FROM $SYSTEM.DISCOVER_STORAGE_TABLE_COLUMNS",
    "column_segments": "SELECT * FROM $SYSTEM.DISCOVER_STORAGE_TABLE_COLUMN_SEGMENTS",
}


def discover_queries(level: int | None = None, only: str | None = None) -> list[dict]:
    out = []
    for path in sorted(DAX_QUERIES.glob("*.dax")):
        m = NAME_RE.match(path.stem)
        if not m:
            print(f"  skipping {path.name}: expected L<level>_q<n>_<slug>.dax")
            continue
        text = path.read_text(encoding="utf-8")
        first = text.splitlines()[0] if text.splitlines() else ""
        question = first.split("question:", 1)[1].strip() if "question:" in first else path.stem
        item = {"query_id": path.stem, "level": int(m["level"]),
                "question_no": int(m["n"]), "slug": m["slug"],
                "question": question, "statement": text}
        if level is not None and item["level"] != level:
            continue
        if only and only.lower() not in path.stem.lower():
            continue
        out.append(item)
    return out


def capture_vertipaq(client, label: str) -> None:
    """Model size from the engine's own DMVs. Cardinality explains every byte."""
    step("Model size (VertiPaq DMVs)")
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for name, dmv in VERTIPAQ_DMVS.items():
        try:
            cols, rows = client.query(dmv)
        except Exception as exc:
            print(f"  {name}: unavailable ({type(exc).__name__}: {exc})")
            continue
        df = pd.DataFrame(rows, columns=cols)
        df.insert(0, "run_label", label)
        df.insert(0, "captured_at", stamp)
        out = RESULTS_RAW / f"vertipaq_{name}.csv"
        df.to_csv(out, mode="a", header=not out.exists(), index=False)
        print(f"  {name}: {len(df):,} rows -> {out.name}")

    seg = RESULTS_RAW / "vertipaq_column_segments.csv"
    if seg.exists():
        df = pd.read_csv(seg)
        df = df[df["run_label"] == label]
        size_col = next((c for c in df.columns if c.upper().endswith("USED_SIZE")), None)
        tbl_col = next((c for c in df.columns if "DIMENSION_NAME" in c.upper()), None)
        if size_col and tbl_col:
            top = (df.groupby(tbl_col)[size_col].sum().sort_values(ascending=False) / 1024 / 1024)
            print("\n  MB in memory by table:")
            for tname, mb in top.head(10).items():
                print(f"    {str(tname)[:40]:<40} {mb:9.2f} MB")


def run(args) -> None:
    cfg = load_config()
    ensure_dirs()
    queries = discover_queries(args.level, args.query)
    if not queries:
        raise SystemExit("No matching queries in dax/queries/")

    iterations = args.iterations or cfg["benchmark"]["iterations"]
    clear = cfg["benchmark"]["clear_cache_between_runs"] and not args.no_clear_cache
    label = args.label or (f"level{args.level}" if args.level is not None else "all")

    step(f"{len(queries)} quer{'y' if len(queries) == 1 else 'ies'}, "
         f"{iterations} iteration(s) each, cold cache: {clear}")
    for q in queries:
        print(f"  {q['query_id']:<30} {q['question'][:60]}")

    if args.dry_run:
        print("\n  --dry-run: nothing executed. Drop the flag to measure.")
        return

    try:
        client = pbi_connect.connect(args.port, args.catalog)
    except (pbi_connect.NoInstanceFound, RuntimeError) as exc:
        raise SystemExit(f"\n  {exc}")

    try:
        catalog = args.catalog or (pbi_connect.catalogs(client) or [None])[0]
        print(f"  catalog: {catalog}")
        if args.vertipaq_only:
            capture_vertipaq(client, label)
            return

        rows = []
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for q in queries:
            print(f"\n  {q['query_id']}")
            for i in range(1, iterations + 1):
                cache_state = "warm"
                if clear and catalog:
                    try:
                        pbi_connect.clear_cache(client, catalog)
                        cache_state = "cold"
                    except Exception as exc:
                        print(f"    cache clear failed, timings are warm: {exc}")
                try:
                    ms, cols, result = pbi_connect.timed_query(client, q["statement"])
                    nrows, check = len(result), result_check(cols, result)
                except Exception as exc:
                    print(f"    run {i}: FAILED {type(exc).__name__}: {str(exc)[:200]}")
                    rows.append({**_meta(q, stamp, label, i), "cache": cache_state,
                                 "duration_ms": None, "result_rows": None,
                                 "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
                    continue
                keep = not (cfg["benchmark"]["drop_first"] and i == 1)
                print(f"    run {i}: {ms:9.1f} ms  {nrows:>7,} rows  {check}"
                      f"{'' if keep else '   (warm-up, excluded)'}")
                rows.append({**_meta(q, stamp, label, i), "cache": cache_state,
                             "duration_ms": round(ms, 2), "result_rows": nrows,
                             "result_check": check, "error": "", "counted": keep})

        df = pd.DataFrame(rows)
        if "counted" not in df.columns:
            df["counted"] = True
        df["counted"] = df["counted"].fillna(True)
        if BENCH_CSV.exists():
            # read and rewrite so a new column never misaligns older rows
            df_all = pd.concat([pd.read_csv(BENCH_CSV), df], ignore_index=True)
        else:
            df_all = df
        df_all.to_csv(BENCH_CSV, index=False)
        print(f"\n  appended {len(df)} rows to {BENCH_CSV.relative_to(BENCH_CSV.parents[2])}")

        ok = df[(df.counted) & df.duration_ms.notna()]
        if not ok.empty:
            step("Median ms per question")
            piv = (ok.groupby(["question_no", "question"])["duration_ms"]
                     .median().round(1).reset_index())
            print(piv.to_string(index=False))

        capture_vertipaq(client, label)
    finally:
        client.close()
    print("\nNext: python src/report.py")


def _meta(q, stamp, label, i) -> dict:
    return {"captured_at": stamp, "run_label": label, "level": q["level"],
            "query_id": q["query_id"], "question_no": q["question_no"],
            "question": q["question"], "iteration": i}


def result_check(cols: list[str], rows: list) -> str:
    """A short fingerprint of a query's answer, so every level can be proved to
    return the same result. Only measure columns count (DAX names them "[Name]");
    group-by columns are left out, because one level may return the year as
    text and another as a number for the same correct answer. One row: its
    values. Many rows: row count and the sum of the measure cells.
    Expected values: python src/check_levels.py"""
    if not rows:
        return "empty"

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    keep = [i for i, c in enumerate(cols) if str(c).startswith("[")] or list(range(len(cols)))
    if len(rows) == 1:
        parts = [f"{num(rows[0][i]):,.2f}" if num(rows[0][i]) is not None else str(rows[0][i])
                 for i in keep]
        return "= " + " | ".join(parts)
    total = sum(n for r in rows for n in (num(r[i]) for i in keep) if n is not None)
    return f"sum = {total:,.2f}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--level", type=int, choices=[0, 1, 2, 3, 4])
    ap.add_argument("--query", help="substring of the query id, e.g. q5")
    ap.add_argument("--iterations", type=int)
    ap.add_argument("--label", help="name for this run in the results file")
    ap.add_argument("--port", type=int)
    ap.add_argument("--catalog")
    ap.add_argument("--no-clear-cache", action="store_true")
    ap.add_argument("--vertipaq-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    run(ap.parse_args())


if __name__ == "__main__":
    main()
