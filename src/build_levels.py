"""Turn the naive CSV into the four physical layouts the lab benchmarks.

    level 0  level0_naive.csv        26 text columns, one flat table
    level 1  level1_typed.parquet    typed, pruned, binary columnar
    level 2  star/fact_reading + dim_date + dim_time + dim_series + dim_quality
    level 3  (no new files: level 2 model, rewritten DAX)
    level 4  agg_hourly + agg_daily on top of level 2

Run after generate_dataset.py:

    python src/build_levels.py
    python src/build_levels.py --profile-only      # just the cardinality report
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (DATA_LEVELS, RESULTS_RAW, ensure_dirs, have_pyarrow,  # noqa: E402
                    human_bytes, load_config, step, timed)

L0 = DATA_LEVELS / "level0_naive.csv"
STAR = DATA_LEVELS / "star"
CHUNK = 400_000

KEEP_L1 = ["timestamp_utc", "date", "year", "month_no", "series_code", "value_mw", "unit",
           "quality_flag", "is_forecast"]


# --------------------------------------------------------------------------- IO

_WARNED = {"parquet": False}


def _write(df: pd.DataFrame, path_no_ext, label: str) -> dict:
    """Parquet when pyarrow is available, CSV otherwise. Returns a size record."""
    if have_pyarrow():
        path = path_no_ext.with_suffix(".parquet")
        df.to_parquet(path, index=False, compression="snappy")
    else:
        path = path_no_ext.with_suffix(".csv")
        df.to_csv(path, index=False)
        if not _WARNED["parquet"]:
            print("    note: pyarrow is not installed, so these are CSV, not Parquet. "
                  "`pip install pyarrow` for the real size comparison.")
            _WARNED["parquet"] = True
    size = path.stat().st_size
    print(f"    {path.name:<34} {len(df):>12,} rows  {human_bytes(size):>10}")
    return {"level": label, "path": path.name, "rows": len(df),
            "columns": df.shape[1], "bytes": size}


def _parse_fi_number(s: pd.Series) -> pd.Series:
    return pd.to_numeric(
        s.astype(str)
         .str.replace(" ", "", regex=False)
         .str.replace(" ", "", regex=False)
         .str.replace(",", ".", regex=False),
        errors="coerce")


# ------------------------------------------------------------------ dimensions

def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    lv = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lv) // 451
    month = (h + lv - 7 * m + 114) // 31
    day = ((h + lv - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _finnish_holidays(years) -> dict[date, str]:
    out: dict[date, str] = {}
    for y in years:
        e = _easter(y)
        out[date(y, 1, 1)] = "New Year's Day"
        out[date(y, 1, 6)] = "Epiphany"
        out[e - timedelta(days=2)] = "Good Friday"
        out[e] = "Easter Sunday"
        out[e + timedelta(days=1)] = "Easter Monday"
        out[date(y, 5, 1)] = "May Day"
        out[e + timedelta(days=39)] = "Ascension Day"
        out[e + timedelta(days=49)] = "Pentecost"
        mid = next(date(y, 6, d) for d in range(20, 27) if date(y, 6, d).weekday() == 5)
        out[mid - timedelta(days=1)] = "Midsummer Eve"
        out[mid] = "Midsummer Day"
        saints = next(date(y, 10, 31) + timedelta(days=k) for k in range(7)
                      if (date(y, 10, 31) + timedelta(days=k)).weekday() == 5)
        out[saints] = "All Saints' Day"
        out[date(y, 12, 6)] = "Independence Day"
        out[date(y, 12, 24)] = "Christmas Eve"
        out[date(y, 12, 25)] = "Christmas Day"
        out[date(y, 12, 26)] = "Boxing Day"
    return out


def build_dim_date(lo: pd.Timestamp, hi: pd.Timestamp) -> pd.DataFrame:
    days = pd.date_range(lo.normalize(), hi.normalize(), freq="D")
    hol = _finnish_holidays(sorted({d.year for d in days}))
    season = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring",
              5: "Spring", 6: "Summer", 7: "Summer", 8: "Summer",
              9: "Autumn", 10: "Autumn", 11: "Autumn"}
    df = pd.DataFrame({
        "date_key": (days.year * 10000 + days.month * 100 + days.day).astype("int32"),
        "date": days.date,
        "year": days.year.astype("int16"),
        "quarter": ("Q" + days.quarter.astype(str)),
        "month_no": days.month.astype("int8"),
        "month_name": days.strftime("%B"),
        "year_month": days.strftime("%Y-%m"),
        "iso_week": days.isocalendar().week.to_numpy().astype("int8"),
        "weekday_no": (days.dayofweek + 1).astype("int8"),
        "weekday_name": days.strftime("%A"),
        "is_weekend": days.dayofweek >= 5,
        "season": [season[m] for m in days.month],
        "holiday_name": [hol.get(d.date(), "") for d in days],
    })
    df["is_holiday"] = df["holiday_name"] != ""
    return df


def build_dim_time(interval: int) -> pd.DataFrame:
    minutes = np.arange(0, 1440, interval)
    hour = (minutes // 60).astype("int8")
    minute = (minutes % 60).astype("int8")
    return pd.DataFrame({
        "time_key": minutes.astype("int16"),
        "time_label": [f"{h:02d}:{m:02d}" for h, m in zip(hour, minute)],
        "hour": hour,
        "minute": minute,
        "quarter_hour": [f"{h:02d}:{(m // 15) * 15:02d}" for h, m in zip(hour, minute)],
        "is_peak_hour": (hour >= 8) & (hour < 20),
        "day_part": np.select(
            [hour < 6, hour < 12, hour < 18], ["Night", "Morning", "Afternoon"], "Evening"),
    })


def build_dim_series(cfg: dict, codes) -> pd.DataFrame:
    attrs = {
        "CONS_FI":    ("Consumption", "Demand",     False, False),
        "PROD_FI":    ("Production",  "Total",      False, True),
        "WIND_FI":    ("Production",  "Wind",       True,  True),
        "NUCLEAR_FI": ("Production",  "Nuclear",    False, True),
        "HYDRO_FI":   ("Production",  "Hydro",      True,  True),
        "COGEN_IND":  ("Production",  "CHP industry", False, True),
        "COGEN_DH":   ("Production",  "CHP district heat", False, True),
        "NETIMP_FI":  ("Exchange",    "Cross-border", False, False),
        "BATTERY_FI": ("Storage",     "Battery",    False, True),
    }
    meta = {d["code"]: d for d in cfg["fingrid"]["datasets"]}
    rows = []
    for i, code in enumerate(sorted(codes), start=1):
        cat, fuel, renewable, is_prod = attrs.get(code, ("Other", "Other", False, False))
        m = meta.get(code, {})
        rows.append({"series_key": np.int8(i), "series_code": code,
                     "series_name": m.get("name", code), "dataset_id": m.get("id", 0),
                     "unit": m.get("unit", "MW"), "category": cat, "fuel_type": fuel,
                     "is_renewable": renewable, "is_production": is_prod})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------- level build

def level1_and_star(cfg: dict) -> list[dict]:
    if not L0.exists():
        raise SystemExit(f"{L0} is missing. Run: python src/generate_dataset.py")

    step("Level 1: parse, type, prune")
    dtypes = {c: "string" for c in pd.read_csv(L0, nrows=1).columns}
    parts = []
    with timed("parsed level 0"):
        for chunk in pd.read_csv(L0, dtype=dtypes, chunksize=CHUNK):
            ts = pd.to_datetime(chunk["timestamp_utc_text"],
                                format="%Y-%m-%dT%H:%M:%S.%fZ", utc=True)
            out = pd.DataFrame({
                "timestamp_utc": ts,
                # Level 0 carried these as text (date_text, year_text, month_name).
                # Level 1 keeps the information, typed: a real date, numbers for
                # year and month, so the axis and the month columns sort properly.
                "date": ts.dt.date,
                "year": ts.dt.year.astype("int16"),
                "month_no": ts.dt.month.astype("int8"),
                "series_code": chunk["series_code"].astype("category"),
                "value_mw": _parse_fi_number(chunk["value_text"]).astype("float64"),
                "unit": chunk["unit"].astype("category"),
                "quality_flag": chunk["quality_flag"].astype("category"),
                "is_forecast": chunk["is_forecast_text"].eq("True"),
            })
            parts.append(out)
    l1 = pd.concat(parts, ignore_index=True)
    del parts
    recs = [_write(l1, DATA_LEVELS / "level1_typed", "level1_typed")]

    step("Level 2: star schema")
    STAR.mkdir(parents=True, exist_ok=True)
    ts = l1["timestamp_utc"].dt.tz_convert("UTC")
    dim_date = build_dim_date(ts.min(), ts.max())
    dim_time = build_dim_time(cfg["interval_minutes"])
    dim_series = build_dim_series(cfg, l1["series_code"].astype(str).unique())
    quality = sorted(l1["quality_flag"].astype(str).unique())
    dim_quality = pd.DataFrame({"quality_key": np.arange(1, len(quality) + 1, dtype="int8"),
                                "quality_flag": quality,
                                "is_final": [q == "FINAL" for q in quality]})

    skey = dict(zip(dim_series.series_code, dim_series.series_key))
    qkey = dict(zip(dim_quality.quality_flag, dim_quality.quality_key))
    fact = pd.DataFrame({
        "date_key": (ts.dt.year * 10000 + ts.dt.month * 100 + ts.dt.day).astype("int32"),
        "time_key": (ts.dt.hour * 60 + ts.dt.minute).astype("int16"),
        "series_key": l1["series_code"].astype(str).map(skey).astype("int8"),
        "quality_key": l1["quality_flag"].astype(str).map(qkey).astype("int8"),
        "value_mw": l1["value_mw"].astype("float64"),
        # Same number, stored as a scaled integer. Compare the two columns in
        # DAX Studio's VertiPaq Analyzer: integers encode far smaller than floats.
        "value_cmw": (l1["value_mw"] * 100).round().astype("int32"),
    })
    recs.append(_write(fact, STAR / "fact_reading", "level2_star"))
    for name, d in (("dim_date", dim_date), ("dim_time", dim_time),
                    ("dim_series", dim_series), ("dim_quality", dim_quality)):
        recs.append(_write(d, STAR / name, "level2_star"))

    step("Level 4: pre-aggregations")
    # Group by every column a report question filters on. quality_key is kept
    # because the peak question counts FINAL readings only; dropping it would
    # let the aggregate answer a different question, faster.
    agg_hourly = (fact.assign(hour=(fact.time_key // 60).astype("int8"))
                       .groupby(["date_key", "hour", "series_key", "quality_key"], observed=True)
                       .agg(value_mw_avg=("value_mw", "mean"),
                            value_mw_min=("value_mw", "min"),
                            value_mw_max=("value_mw", "max"),
                            reading_count=("value_mw", "size"))
                       .reset_index())
    agg_daily = (fact.groupby(["date_key", "series_key", "quality_key"], observed=True)
                      .agg(value_mw_avg=("value_mw", "mean"),
                           value_mw_min=("value_mw", "min"),
                           value_mw_max=("value_mw", "max"),
                           reading_count=("value_mw", "size"))
                      .reset_index())
    recs.append(_write(agg_hourly, STAR / "agg_hourly", "level4_agg"))
    recs.append(_write(agg_daily, STAR / "agg_daily", "level4_agg"))
    return recs


MEASURE_COLUMNS = {"value_text", "value_mw", "value_cmw"}


def _verdict(col: str, distinct: int, n: int, avg_len: float) -> str:
    share = distinct / max(1, n)
    if col in MEASURE_COLUMNS:
        return "measure - keep, store as scaled integer"
    if "timestamp" in col and share > 0.2:
        return "SPLIT - one date key plus one time key"
    if share > 0.5:
        return "DROP - unique per row, kills compression"
    if avg_len >= 40:
        return "DROP - wide free text, no visual uses it"
    if distinct <= 400:
        return "keep as dimension attribute"
    return "move to a dimension - high cardinality here"


def profile_columns() -> pd.DataFrame:
    """Cardinality per column: the number that predicts VertiPaq size."""
    step("Column profile (cardinality drives model size)")
    # Sample every Nth row rather than the first N. The file is written series
    # by series, so the first 300k rows would only show two of the nine series.
    total = sum(1 for _ in open(L0, encoding="utf-8")) - 1
    stride = max(1, total // 300_000)
    sample = pd.read_csv(L0, dtype="string",
                         skiprows=(lambda i: i > 0 and i % stride != 0) if stride > 1 else None)
    print(f"  sampling every {stride:,} row(s): {len(sample):,} of {total:,}")
    rows = []
    for col in sample.columns:
        nun = sample[col].nunique(dropna=True)
        avg_len = round(float(sample[col].dropna().str.len().mean() or 0), 1)
        rows.append({"column": col, "distinct_in_sample": nun,
                     "share_distinct": round(nun / len(sample), 4),
                     "avg_text_len": avg_len,
                     "verdict": _verdict(col, nun, len(sample), avg_len)})
    prof = pd.DataFrame(rows).sort_values("distinct_in_sample", ascending=False)
    prof.to_csv(RESULTS_RAW / "column_profile.csv", index=False)
    print(prof.head(12).to_string(index=False))
    return prof


def main() -> None:
    cfg = load_config()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile-only", action="store_true")
    args = ap.parse_args()
    ensure_dirs()

    if args.profile_only:
        profile_columns()
        return

    l0 = {"level": "level0_naive", "path": L0.name, "bytes": L0.stat().st_size,
          "rows": sum(1 for _ in open(L0, encoding="utf-8")) - 1,
          "columns": len(pd.read_csv(L0, nrows=1).columns)}
    print(f"  {L0.name:<34} {l0['rows']:>12,} rows  {human_bytes(l0['bytes']):>10}")
    recs = [l0] + level1_and_star(cfg)
    sizes = pd.DataFrame(recs)
    sizes.to_csv(RESULTS_RAW / "level_sizes.csv", index=False)
    profile_columns()

    step("Bytes on disk per level")
    summary = sizes.groupby("level", sort=False)["bytes"].sum().reset_index()
    base = summary["bytes"].iloc[0]
    summary["human"] = summary["bytes"].map(human_bytes)
    summary["vs_level0"] = (summary["bytes"] / base).map(lambda x: f"{x:.3f}x")
    print(summary[["level", "human", "vs_level0"]].to_string(index=False))
    print("\nNext: open powerbi/README.md and build the five report pages, "
          "then run src/dax_benchmark.py")


if __name__ == "__main__":
    main()
