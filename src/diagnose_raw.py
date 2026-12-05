"""Answer one question: are the non-3-minute rows duplicates, or coverage?

Fingrid's files hold several slot lengths. If the odd ones sit on days that
already have a full 3-minute feed, they are duplicate coverage and dropping
them is correct. If they sit on days the 3-minute feed never reached, they are
the only record of those hours and dropping them puts holes in the data.

    python src/diagnose_raw.py
    python src/diagnose_raw.py --series CONS_FI
"""
from __future__ import annotations

import argparse
import os
import sys
import warnings

import pandas as pd

warnings.filterwarnings("ignore")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_RAW, load_config, step  # noqa: E402

SLOTS_PER_DAY = {3: 480}


def load(series: str | None) -> pd.DataFrame:
    files = sorted(DATA_RAW.glob("fingrid_*.csv"))
    if not files:
        raise SystemExit("No files in data/raw/")
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    if series:
        df = df[df["series_code"] == series]
    df["start_time"] = pd.to_datetime(df["start_time"], utc=True, errors="coerce")
    df["end_time"] = pd.to_datetime(df["end_time"], utc=True, errors="coerce")
    df = df.dropna(subset=["start_time"])
    df["slot"] = ((df["end_time"] - df["start_time"]).dt.total_seconds() / 60).round()
    df["month"] = df["start_time"].dt.to_period("M")
    df["day"] = df["start_time"].dt.date
    return df


def main() -> None:
    cfg = load_config()
    interval = cfg["interval_minutes"]
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--series", help="limit to one series code, e.g. CONS_FI")
    args = ap.parse_args()

    df = load(args.series)
    codes = sorted(df["series_code"].unique())

    step("Rows per month by slot length (blank means none)")
    for code in codes:
        sdf = df[df["series_code"] == code]
        piv = sdf.pivot_table(index="month", columns="slot", values="start_time",
                              aggfunc="count").fillna(0).astype(int)
        keep_col = float(interval)
        print(f"\n  {code}")
        print(f"  {'month':<9}" + "".join(f"{int(c):>9}min" for c in piv.columns)
              + f"{'3min days':>11}{'verdict':>26}")
        for month, row in piv.iterrows():
            n_keep = int(row.get(keep_col, 0))
            days = month.days_in_month
            full = n_keep >= days * 480 * 0.98
            other = int(row.sum()) - n_keep
            if n_keep == 0 and other:
                verdict = "ONLY odd slots: coverage"
            elif full and other:
                verdict = "3min full: duplicates"
            elif other and not full:
                verdict = "3min partial: check"
            else:
                verdict = ""
            print(f"  {str(month):<9}" + "".join(f"{int(v):>12,}" for v in row)
                  + f"{n_keep / 480:>10.0f}{verdict:>26}")

    step("Do the odd rows land on days the 3-minute feed already covers?")
    for code in codes:
        sdf = df[df["series_code"] == code]
        three = set(sdf.loc[sdf["slot"] == interval, "day"])
        odd = sdf[sdf["slot"] != interval]
        if odd.empty:
            print(f"  {code:<12} no odd rows")
            continue
        odd_days = set(odd["day"])
        overlap = odd_days & three
        only = odd_days - three
        print(f"  {code:<12} odd rows on {len(odd_days):,} days: "
              f"{len(overlap):,} also have 3-min data, {len(only):,} do NOT")
        if only:
            s = sorted(only)
            print(f"               uncovered span: {s[0]} to {s[-1]}")

    step("What this means")
    print("  'also have 3-min data'  -> duplicate coverage, dropping is correct")
    print("  'do NOT'                -> the only record of those hours; dropping")
    print("                             them leaves gaps and understates totals")


if __name__ == "__main__":
    main()
