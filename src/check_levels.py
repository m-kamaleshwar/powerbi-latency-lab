"""Prove every level's files still give Level 0's answers, before any of them
goes into Power BI. A faster level that returns a different number is a bug,
not an optimisation.

    python src/check_levels.py

Reference answers come from the Level 0 DAX benchmark (6 Dec 2026):
    q1  total consumption, whole period   244,193.04 GWh
    q3  sum of each series' peak MW        54,786.46   (FINAL readings only)
"""
from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_LEVELS  # noqa: E402

STAR = DATA_LEVELS / "star"
SLOT_HOURS = 3 / 60          # one reading covers a 3-minute slot
EXPECTED = {"rows": 4_289_261, "q1_gwh": 244_193.04, "q3_peak_sum": 54_786.46}
TOL = 0.01


def gwh(mw_sum: float) -> float:
    return mw_sum * SLOT_HOURS / 1000


def check(name: str, got: dict) -> bool:
    ok = True
    print(f"\n  {name}")
    for key, want in EXPECTED.items():
        if key not in got:
            continue
        diff = got[key] - want
        good = abs(diff) <= (0 if key == "rows" else TOL)
        ok &= good
        print(f"    {key:<12} {got[key]:>16,.2f}   expected {want:>14,.2f}   "
              f"{'OK' if good else f'MISMATCH ({diff:+,.2f})'}")
    return ok


# Level 0's DAX benchmark fingerprints, as first recorded on 6 Dec 2026. That
# version summed every numeric cell, including year_text read as a number, so
# reproducing them here proves this script computes the same answers as DAX.
L0_FINGERPRINT = {"q2": 10_275_036.82, "q4": 1_550_225.53, "q5": 416_228.74}


def answer_key(l1: pd.DataFrame) -> None:
    """Compute q2, q4 and q5 from the data itself, independent of any level's
    date columns, and print the value every level's benchmark must show."""
    ts = l1["timestamp_utc"].dt.tz_convert("UTC")
    df = pd.DataFrame({"date": ts.dt.date, "year": ts.dt.year, "month": ts.dt.month,
                       "series": l1["series_code"].astype(str), "mw": l1["value_mw"]})
    cons = df[df.series == "CONS_FI"]

    q2 = cons.groupby("date")["mw"].mean()
    q4 = df.groupby(["year", "month", "series"])["mw"].mean()
    gwh_by_year = cons.groupby("year")["mw"].sum().map(gwh)
    py = gwh_by_year.rename(lambda y: y + 1).reindex(gwh_by_year.index)  # whole previous year
    q5 = gwh_by_year.sum() + py.sum()                         # no prior year for the first: skipped

    l0 = {"q2": q2.sum(),
          "q4": q4.sum() + sum(y for (y, _, _) in q4.index),
          "q5": q5 + sum(gwh_by_year.index)}
    measure = {"q2": (len(q2), q2.sum()), "q4": (len(q4), q4.sum()),
               "q5": (len(gwh_by_year), q5)}

    print("\n  Answer key from the data (python), checked against Level 0's DAX")
    ok = True
    for q in ("q2", "q4", "q5"):
        good = abs(l0[q] - L0_FINGERPRINT[q]) <= TOL
        ok &= good
        print(f"    {q}  reproduces L0 fingerprint {L0_FINGERPRINT[q]:>14,.2f}   "
              f"{'OK' if good else f'MISMATCH (python {l0[q]:,.2f})'}")
    print("\n  Every level's benchmark must print (measure columns only):")
    print("    q1  = 244,193.04")
    for q, label in (("q2", "daily profile"), ("q4", "month x series"), ("q5", "year on year")):
        rows, total = measure[q]
        print(f"    {q}  {rows:>5,} rows  sum = {total:,.2f}   ({label})")
    print("    q3  9 rows  sum = 54,786.46   (peak, FINAL readings)")

    # Report card from level 2 on: same period last year (SAMEPERIODLASTYEAR)
    last = cons["date"].max()
    year = last.year
    start_py, end_py = last.replace(year=year - 1, month=1, day=1), last.replace(year=year - 1)
    this_gwh = gwh_by_year.loc[year]
    py_same = gwh(cons.loc[(cons.date >= start_py) & (cons.date <= end_py), "mw"].sum())
    py_whole = gwh_by_year.loc[year - 1]
    print(f"\n  Report card for {year} ({cons.loc[cons.year == year, 'date'].min():%d %b} "
          f"to {last:%d %b}):")
    print(f"    Total consumption GWh                   {this_gwh:>12,.2f}")
    print(f"    Levels 0-1, whole {year - 1}                 {py_whole:>12,.2f}   "
          f"YoY {100 * (this_gwh - py_whole) / py_whole:+.2f}%")
    print(f"    Level 2+, same period ({start_py:%d %b} to {end_py:%d %b} {year - 1})"
          f" {py_same:>9,.2f}   YoY {100 * (this_gwh - py_same) / py_same:+.2f}%")
    if not ok:
        raise SystemExit("  The python answer key does not reproduce Level 0. Stop here.")


def main() -> None:
    results = []

    l1 = pd.read_parquet(DATA_LEVELS / "level1_typed.parquet",
                         columns=["timestamp_utc", "series_code", "value_mw", "quality_flag"])
    results.append(check("Level 1  level1_typed.parquet", {
        "rows": len(l1),
        "q1_gwh": gwh(l1.loc[l1.series_code == "CONS_FI", "value_mw"].sum()),
        "q3_peak_sum": (l1[l1.quality_flag == "FINAL"]
                        .groupby("series_code", observed=True)["value_mw"].max().sum()),
    }))
    answer_key(l1)
    del l1

    series = pd.read_parquet(STAR / "dim_series.parquet", columns=["series_key", "series_code"])
    cons_key = int(series.loc[series.series_code == "CONS_FI", "series_key"].iloc[0])
    quality = pd.read_parquet(STAR / "dim_quality.parquet")
    final_keys = set(quality.loc[quality.is_final, "quality_key"])
    fact = pd.read_parquet(STAR / "fact_reading.parquet",
                           columns=["series_key", "quality_key", "value_mw", "value_cmw"])
    cons = fact.series_key == cons_key
    final = fact[fact.quality_key.isin(final_keys)]
    results.append(check("Level 2  fact_reading.parquet (value_mw)", {
        "rows": len(fact),
        "q1_gwh": gwh(fact.loc[cons, "value_mw"].sum()),
        "q3_peak_sum": final.groupby("series_key")["value_mw"].max().sum(),
    }))
    results.append(check("Level 2  fact_reading.parquet (value_cmw, scaled integer)", {
        "q1_gwh": gwh(fact.loc[cons, "value_cmw"].astype("int64").sum() / 100),
        "q3_peak_sum": final.groupby("series_key")["value_cmw"].max().sum() / 100,
    }))
    del fact, final

    daily = pd.read_parquet(STAR / "agg_daily.parquet")
    hourly = pd.read_parquet(STAR / "agg_hourly.parquet")
    for name, agg in (("Level 4  agg_daily.parquet", daily), ("Level 4  agg_hourly.parquet", hourly)):
        if "quality_key" not in agg.columns:
            raise SystemExit(f"  {name}: no quality_key column. Re-run src/build_levels.py")
        c = agg.series_key == cons_key
        results.append(check(name, {
            "rows": int(agg["reading_count"].sum()),
            "q1_gwh": gwh((agg.loc[c, "value_mw_avg"] * agg.loc[c, "reading_count"]).sum()),
            "q3_peak_sum": (agg[agg.quality_key.isin(final_keys)]
                            .groupby("series_key")["value_mw_max"].max().sum()),
        }))

    print("\n  " + ("ALL LEVELS MATCH LEVEL 0" if all(results)
                    else "MISMATCH: fix this before building the level in Power BI"))
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
