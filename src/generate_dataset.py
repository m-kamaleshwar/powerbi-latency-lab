"""Build data/levels/level0_naive.csv: the deliberately bad 3-million-row export.

This is the starting point of the lab. It looks like the CSV a grid operator or
a source system actually hands you: every column is text, Finnish decimal
commas, timestamps pre-split into year/month/hour strings, two unique-per-row
identifier columns, and a free-text comment column. Power BI will load it, and
it will be slow. That is the point.

    python src/generate_dataset.py                 # use data/raw if present, else synthetic
    python src/generate_dataset.py --synthetic     # never call the API
    python src/generate_dataset.py --rows 250000   # quick pass for a laptop or CI
    python src/generate_dataset.py --regions       # 5x fan-out to balancing zones (~15M rows)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (DATA_LEVELS, DATA_RAW, RESULTS_RAW, ensure_dirs,  # noqa: E402
                    human_bytes, load_config, step, timed)

OUT = DATA_LEVELS / "level0_naive.csv"
CHUNK = 250_000

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
QUALITY = np.array(["FINAL", "FINAL", "FINAL", "FINAL", "FINAL", "FINAL",
                    "FINAL", "FINAL", "PRELIMINARY", "ESTIMATED"])
COMMENTS = np.array([
    "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "",
    "Value interpolated after SCADA gap, see incident INC-204417 for the full timeline",
    "Revised after balance settlement correction; previous value retained in archive",
    "Meter communication outage, substituted with forecast profile for this interval",
])

# Rough MW shape per series: (base, daily swing, seasonal swing, noise, floor)
SERIES_SHAPE = {
    "CONS_FI":    (9200, 1400,  2600, 220, 4500),
    "PROD_FI":    (8100, 1100,  2100, 200, 3800),
    "WIND_FI":    (1500, 150,   700,  600, 0),
    "NUCLEAR_FI": (3300, 40,    120,  60,  0),
    "HYDRO_FI":   (1900, 500,   550,  180, 0),
    "COGEN_IND":  (1600, 180,   420,  90,  0),
    "COGEN_DH":   (1700, 320,   900,  120, 0),
    "NETIMP_FI":  (1100, 400,   500,  300, -2000),
    "BATTERY_FI": (25,   45,    15,   35,  0),
}


def _fi_number(values: np.ndarray) -> np.ndarray:
    """1234.56 -> '1 234,56' (Finnish locale, as source systems export it)."""
    txt = np.char.mod("%.2f", values)
    txt = np.char.replace(txt, ".", ",")
    out = []
    for s in txt:
        neg = s.startswith("-")
        s2 = s[1:] if neg else s
        intpart, frac = s2.split(",")
        if len(intpart) > 3:
            groups = []
            while len(intpart) > 3:
                groups.insert(0, intpart[-3:])
                intpart = intpart[:-3]
            groups.insert(0, intpart)
            intpart = " ".join(groups)
        out.append(("-" if neg else "") + intpart + "," + frac)
    return np.array(out, dtype=object)


def _hex_ids(rng: np.random.Generator, n: int, width: int) -> list[str]:
    """Unique-per-row hex identifiers. These are the columns that wreck
    VertiPaq compression, so the lab needs them to be genuinely distinct."""
    parts = (width + 15) // 16
    cols = [rng.integers(0, 1 << 63, size=n, dtype=np.uint64) for _ in range(parts)]
    return ["".join(format(int(c[i]), "x").zfill(16) for c in cols)[:width]
            for i in range(n)]


def _synthetic_values(codes: list[str], ts: pd.DatetimeIndex,
                      rng: np.random.Generator) -> dict[str, np.ndarray]:
    hour = ts.hour.values + ts.minute.values / 60.0
    doy = ts.dayofyear.values
    daily = np.sin((hour - 6) / 24 * 2 * np.pi)
    seasonal = np.cos((doy - 15) / 365.25 * 2 * np.pi)
    out = {}
    for code in codes:
        base, dsw, ssw, noise, floor = SERIES_SHAPE.get(code, (1000, 100, 100, 50, 0))
        v = base + dsw * daily + ssw * seasonal
        v = v + rng.normal(0, noise, size=len(ts))
        if code == "WIND_FI":  # wind is autocorrelated, not white noise
            gust = np.cumsum(rng.normal(0, 55, size=len(ts)))
            gust = gust - np.linspace(0, gust[-1], len(ts))
            v = np.clip(v + gust, 0, 6200)
        out[code] = np.clip(v, floor, None)
    return out


def _load_raw(interval_minutes: int) -> pd.DataFrame | None:
    """Load the fetched Fingrid files and normalise them onto one slot grid.

    The source is not uniform. Fingrid moved these series to 3-minute records
    on 2024-04-16; before that the same hours exist only as zero-length point
    readings and 1-minute records, and around the changeover both forms exist
    for the same instants. Three different handlings are therefore wrong:
    keeping everything double-counts the overlap, dropping everything that is
    not 3 minutes deletes the first months of 2024, and forward-filling
    invents readings.

    What this does instead is resample. Every observation is floored to the
    slot grid and averaged within its slot, so each series ends up with at
    most one row per slot, every row really is interval_minutes long, and a
    slot with no observation stays absent rather than being filled in.
    """
    files = sorted(DATA_RAW.glob("fingrid_*.csv"))
    if not files:
        return None
    frames = [pd.read_csv(f) for f in files]
    df = pd.concat(frames, ignore_index=True)
    if df.empty:
        return None

    df["start_time"] = pd.to_datetime(df["start_time"], utc=True, errors="coerce")
    df["end_time"] = pd.to_datetime(df["end_time"], utc=True, errors="coerce")
    df = df.dropna(subset=["start_time", "value"])
    before = len(df)
    print(f"  using {len(files)} real Fingrid file(s): {before:,} rows")

    slot = ((df["end_time"] - df["start_time"]).dt.total_seconds() / 60).round()
    counts = slot.value_counts().sort_index()
    if len(counts) > 1:
        print("  slot lengths in the source:")
        for minutes, n in counts.items():
            label = "" if pd.isna(minutes) else f"{minutes:>5.0f} min"
            print(f"    {label:>9}  {n:>12,} rows")

    # An observation longer than one slot describes a period this grid cannot
    # represent, so it is excluded rather than smeared across slots.
    too_long = slot > interval_minutes
    if too_long.any():
        print(f"  excluding {int(too_long.sum()):,} row(s) longer than "
              f"{interval_minutes} min (they span several slots)")
        df = df[~too_long]

    freq = f"{interval_minutes}min"
    df["slot_start"] = df["start_time"].dt.floor(freq)
    grouped = (df.groupby(["series_code", "slot_start"], sort=False)
                 .agg(value=("value", "mean"), observations=("value", "size"))
                 .reset_index()
                 .rename(columns={"slot_start": "start_time"}))

    collapsed = before - len(grouped)
    print(f"  resampled to {interval_minutes}-minute slots: {len(grouped):,} slots "
          f"from {before:,} observations ({collapsed:,} collapsed or excluded)")

    span = grouped.groupby("series_code")["start_time"].agg(["min", "max", "count"])
    per_day = 24 * 60 // interval_minutes
    print("  completeness per series:")
    for code, row in span.sort_values("count", ascending=False).iterrows():
        days = (row["max"] - row["min"]).total_seconds() / 86400 + 1 / per_day
        expected = max(1, round(days * per_day))
        print(f"    {code:<12} {int(row['count']):>9,} of {expected:>9,} slots "
              f"{row['count'] / expected * 100:>6.1f}%   "
              f"{row['min'].date()} to {row['max'].date()}")

    return grouped.sort_values(["start_time", "series_code"])


def build(target_rows, cfg: dict, synthetic: bool, fan_out: bool) -> None:
    ensure_dirs()
    series = cfg["fingrid"]["datasets"]
    codes = [s["code"] for s in series]
    meta = {s["code"]: s for s in series}
    regions = cfg["regions"] if fan_out else [None]
    rng = np.random.default_rng(cfg["synthetic_seed"])
    interval = cfg["interval_minutes"]

    raw = None if synthetic else _load_raw(interval)
    if raw is None and not synthetic:
        raise SystemExit(
            "No Fingrid files in data/raw/, and --synthetic was not passed.\n"
            "  Real data:      export FINGRID_API_KEY=... && python src/fingrid_fetch.py\n"
            "  Without a key:  python src/generate_dataset.py --synthetic\n"
            "  Refusing to quietly substitute synthetic data for real data.")

    source = "synthetic" if raw is None else "fingrid_api"
    per_series: dict[str, tuple] = {}

    if raw is not None:
        # One output row per observation that actually exists in the source.
        # Never reindex a series onto another series' timestamps: the nine
        # feeds do not share a clock, and filling the gaps would invent
        # readings that Fingrid never published.
        codes = sorted(raw["series_code"].unique().tolist())
        cap = None
        if target_rows:
            cap = max(1, int(target_rows) // (len(codes) * len(regions)))
        for code in codes:
            sdf = raw[raw["series_code"] == code].sort_values("start_time")
            if cap is not None:
                sdf = sdf.iloc[:cap]
            per_series[code] = (pd.DatetimeIndex(sdf["start_time"]),
                                sdf["value"].to_numpy(dtype="float64"))
        counts = {c: len(v[0]) for c, v in per_series.items()}
        print("  observations per series:")
        for code, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            print(f"    {code:<12} {n:>10,}")
        if len(set(counts.values())) == 1 and len(counts) > 1:
            print("  note: every series has an identical count, which is unusual "
                  "for independent feeds; check for a cap or a reindex")
    else:
        rows_per_ts = len(codes) * len(regions)
        ts_needed = max(1, int(target_rows or cfg["target_rows"]) // rows_per_ts)
        stamps = pd.date_range(cfg["start_date"], periods=ts_needed,
                               freq=f"{interval}min", tz="UTC")
        values = _synthetic_values(codes, stamps, rng)
        for code in codes:
            per_series[code] = (stamps, values[code])
        print(f"  synthetic: {len(codes)} series x {len(stamps):,} intervals"
              f"{f' x {len(regions)} regions' if fan_out else ''}")

    total = sum(len(v[0]) for v in per_series.values()) * len(regions)
    step(f"Writing {total:,} rows to {OUT.name}")
    print(f"  SOURCE: {'SYNTHETIC, generated shapes' if source == 'synthetic' else 'REAL Fingrid open data from data/raw/'}")
    if OUT.exists():
        OUT.unlink()

    header = True
    written = 0
    first_stamp = min(v[0][0] for v in per_series.values() if len(v[0]))
    last_stamp = max(v[0][-1] for v in per_series.values() if len(v[0]))

    with timed(f"wrote {OUT.name}"):
        for code in codes:
            stamps_c, vals_c = per_series[code]
            for lo in range(0, len(stamps_c), CHUNK):
                block = stamps_c[lo:lo + CHUNK]
                vals = vals_c[lo:lo + CHUNK]
                frames = []
                for region in regions:
                    frames.append(_wide_chunk(block, vals, code, meta.get(code, {}),
                                              region, interval, rng, written, source))
                    written += len(block)
                chunk = pd.concat(frames, ignore_index=True)
                # The first chunk carries a UTF-8 BOM. Without it Power BI reads
                # the file as Windows-1252 and the non-breaking space in every
                # number arrives as the two characters "A ", which breaks VALUE()
                # at query time. Later chunks must not repeat the BOM.
                chunk.to_csv(OUT, mode="a", header=header, index=False,
                             encoding="utf-8-sig" if header else "utf-8")
                header = False
                print(f"    {written:,}/{total:,} rows", end="\r")

    size = OUT.stat().st_size
    ncols = len(pd.read_csv(OUT, nrows=1).columns)
    print(f"\n  {OUT}  {human_bytes(size)}  ({total:,} rows, {ncols} columns)")
    pd.DataFrame([{
        "level": "level0_naive", "path": OUT.name, "rows": total,
        "bytes": size, "columns": ncols,
    }]).to_csv(RESULTS_RAW / "level0_size.csv", index=False)

    provenance = {
        "source": source,
        "source_label": ("Source Fingrid / data.fingrid.fi, license CC 4.0 BY"
                         if source == "fingrid_api" else
                         "Synthetic data generated by src/generate_dataset.py. "
                         "Not real grid behaviour."),
        "rows": total,
        "rows_per_series": {c: len(v[0]) for c, v in per_series.items()},
        "series": sorted(codes),
        "period_start": str(first_stamp),
        "period_end": str(last_stamp),
        "interval_minutes": interval,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (DATA_LEVELS / "_provenance.json").write_text(
        json.dumps(provenance, indent=2), encoding="utf-8")
    print(f"  provenance -> data/levels/_provenance.json  (source: {source})")
    print("\nNext: python src/build_levels.py")


def _wide_chunk(block, vals, code, m, region, interval, rng, offset, source="fingrid_api"):
    n = len(block)
    end = block + pd.Timedelta(minutes=interval)
    batch = f"BATCH-{(offset // 50_000):06d}-{code}"
    df = pd.DataFrame({
        "reading_id": _hex_ids(rng, n, 32),
        "timestamp_text": block.strftime("%Y-%m-%d %H:%M:%S.000"),
        "timestamp_utc_text": block.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "end_timestamp_text": end.strftime("%Y-%m-%d %H:%M:%S.000"),
        "date_text": block.strftime("%d.%m.%Y"),
        "year_text": block.strftime("%Y"),
        "month_name": [MONTHS[i - 1] for i in block.month],
        "hour_text": block.strftime("%H"),
        "minute_text": block.strftime("%M"),
        "weekday_name": [WEEKDAYS[i] for i in block.day_of_week],
        "dataset_id_text": str(m.get("id", 0)),
        "series_code": code,
        "series_name_long": m.get("name", code) + " (Fingrid open data, 3 minute resolution)",
        "unit": m.get("unit", "MW"),
        "value_text": _fi_number(vals),
        "quality_flag": QUALITY[rng.integers(0, len(QUALITY), n)],
        "source_system": "FINGRID_OPENDATA" if source == "fingrid_api" else "SYNTHETIC",
        "ingest_batch_id": batch,
        "ingested_at_text": "2026-12-01 03:15:00.000",
        "is_forecast_text": "False",
        "revision_text": "1",
        "file_name": f"fingrid_{m.get('id', 0)}_{code}.csv",
        "row_hash": _hex_ids(rng, n, 16),
        "comment": COMMENTS[rng.integers(0, len(COMMENTS), n)],
        "price_area": "FI",
        "country": "Finland",
    })
    if region is not None:
        df["region_code"] = region["code"]
        df["region_name"] = region["name"]
        df["voltage_level"] = region["voltage_level"]
    return df


def main() -> None:
    cfg = load_config()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rows", type=int, default=None,
                    help="cap rows (default: every real observation)")
    ap.add_argument("--synthetic", action="store_true", help="ignore data/raw, generate shapes")
    ap.add_argument("--regions", action="store_true", help="fan out to 5 balancing zones")
    args = ap.parse_args()
    build(args.rows, cfg, args.synthetic, args.regions)


if __name__ == "__main__":
    main()
