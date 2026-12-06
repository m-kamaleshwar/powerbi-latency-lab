"""Smoke tests: the data pipeline runs end to end and the parsers are correct.

    python -m pytest tests -q
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

ROWS = 4_500  # 9 series x 500 intervals


def _run(*args: str) -> None:
    proc = subprocess.run([sys.executable, *args], cwd=ROOT,
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.fixture(scope="module")
def built() -> dict:
    _run(str(SRC / "generate_dataset.py"), "--synthetic", "--rows", str(ROWS))
    _run(str(SRC / "build_levels.py"))
    return {"level0": ROOT / "data" / "levels" / "level0_naive.csv",
            "star": ROOT / "data" / "levels" / "star"}


def test_level0_shape(built):
    df = pd.read_csv(built["level0"], dtype=str)
    assert len(df) == ROWS
    assert df.shape[1] == 26
    # The two columns the lab exists to delete must really be unique per row.
    assert df["reading_id"].nunique() == ROWS
    assert df["row_hash"].nunique() == ROWS
    # Values must be text in the Finnish style, not numbers.
    assert df["value_text"].str.contains(",").all()


def test_finnish_number_parsing():
    from build_levels import _parse_fi_number
    got = _parse_fi_number(pd.Series(["9 986,72", "1 234,50", "-2 000,00", "7,25"]))
    assert list(got) == [9986.72, 1234.50, -2000.00, 7.25]


def test_star_schema(built):
    star = built["star"]
    fact = next(star.glob("fact_reading.*"))
    dims = {p.stem for p in star.glob("dim_*.*")}
    assert dims == {"dim_date", "dim_time", "dim_series", "dim_quality"}
    f = pd.read_parquet(fact) if fact.suffix == ".parquet" else pd.read_csv(fact)
    assert len(f) == ROWS
    assert set(f.columns) == {"date_key", "time_key", "series_key",
                              "quality_key", "value_mw", "value_cmw"}
    # The scaled integer column must round-trip to the float within half a cent.
    assert ((f["value_cmw"] / 100 - f["value_mw"]).abs() < 0.005).all()


def test_aggregate_preserves_totals(built):
    star = built["star"]
    fact_p = next(star.glob("fact_reading.*"))
    agg_p = next(star.glob("agg_daily.*"))
    rd = pd.read_parquet if fact_p.suffix == ".parquet" else pd.read_csv
    fact, agg = rd(fact_p), rd(agg_p)
    assert agg["reading_count"].sum() == len(fact)
    # Weighted average over the aggregate equals the mean over the detail.
    weighted = (agg["value_mw_avg"] * agg["reading_count"]).sum() / agg["reading_count"].sum()
    assert abs(weighted - fact["value_mw"].mean()) < 1e-6
    # The peak survives aggregation.
    assert abs(agg["value_mw_max"].max() - fact["value_mw"].max()) < 1e-9


def test_dax_queries_are_discoverable():
    from dax_benchmark import discover_queries
    qs = discover_queries()
    assert len(qs) == 25, "expected 5 questions at 5 levels"
    for level in range(5):
        assert len([q for q in qs if q["level"] == level]) == 5
    assert all(q["question"] and not q["question"].startswith("L") for q in qs)
    # The same five questions must exist at every level, or the comparison lies.
    by_level = {lv: {q["question"] for q in qs if q["level"] == lv} for lv in range(5)}
    assert len({frozenset(v) for v in by_level.values()}) == 1


def test_performance_analyzer_parser():
    """The fixture is a trimmed real export (Level 0, 6 Dec 2026): two visuals,
    each refreshed cold then warm. Expected values are what Power BI's own
    Performance Analyzer pane displayed for that recording."""
    from parse_performance_analyzer import flatten
    sample = Path(__file__).parent / "sample_performance_analyzer.json"
    events, visuals = flatten(sample, "test")
    assert len(visuals) == 4                      # 2 visuals x 2 refreshes
    assert set(visuals["cache"]) == {"cold", "warm"}
    matrix = visuals[(visuals.visual_title == "Average output by month and series (MW)")
                     & (visuals.cache == "cold")].iloc[0]
    assert matrix["total_ms"] == pytest.approx(9931, abs=1)
    assert matrix["dax_query_ms"] == pytest.approx(9722, abs=1)
    assert matrix["render_ms"] == pytest.approx(27, abs=1)
    card_warm = visuals[(visuals.visual_title == "Card") & (visuals.cache == "warm")].iloc[0]
    assert card_warm["total_ms"] == pytest.approx(3485, abs=1)
    # the parts never add up to more than the whole
    assert (visuals.dax_query_ms + visuals.render_ms <= visuals.total_ms + 1).all()


def test_report_runs_with_demo_data():
    _run(str(SRC / "report.py"), "--demo")
    out = ROOT / "results" / "latency_summary.md"
    assert out.exists()
    assert "PLACEHOLDER" in out.read_text(encoding="utf-8")
    assert (ROOT / "results" / "charts" / "chart_01_total_by_level.png").exists()


def test_config_is_valid_json():
    cfg = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
    assert cfg["target_rows"] >= 1_000_000
    codes = [d["code"] for d in cfg["fingrid"]["datasets"]]
    assert len(codes) == len(set(codes))


def test_cadence_change_is_resampled_not_discarded(tmp_path):
    """Fingrid moved these series to 3-minute records on 2024-04-16. Before
    that the same hours exist only as zero-length point readings, and around
    the changeover both forms exist. Everything must land on the slot grid
    exactly once: no double counting over the overlap, no hole before the
    switch."""
    import importlib
    import pandas as pd
    import generate_dataset as gd

    raw = gd.DATA_RAW
    backup = {p: p.read_bytes() for p in raw.glob("fingrid_*.csv")}
    for p in backup:
        p.unlink()
    try:
        fmt = "%Y-%m-%dT%H:%M:%S.000Z"
        day0 = pd.Timestamp("2024-01-01", tz="UTC")     # before the switch
        day1 = pd.Timestamp("2024-04-16", tz="UTC")     # after, with overlap
        rows = []
        for i in range(480):                            # point readings, start == end
            t = day0 + pd.Timedelta(minutes=3 * i)
            rows.append((t, t))
        for i in range(480):                            # real 3-minute records
            t = day1 + pd.Timedelta(minutes=1 + 3 * i)
            rows.append((t, t + pd.Timedelta(minutes=3)))
        for i in range(1440):                           # same day, 1-minute records
            t = day1 + pd.Timedelta(minutes=i)
            rows.append((t, t + pd.Timedelta(minutes=1)))
        pd.DataFrame({
            "dataset_id": 193, "series_code": "CONS_FI",
            "start_time": [r[0].strftime(fmt) for r in rows],
            "end_time": [r[1].strftime(fmt) for r in rows],
            "value": 9000.0,
        }).to_csv(raw / "fingrid_193_CONS_FI.csv", index=False)

        importlib.reload(gd)
        df = gd._load_raw(3)

        assert len(df) == 960, f"two full days of 3-minute slots, got {len(df)}"
        assert df["start_time"].is_unique, "a slot must appear at most once"
        assert (df["start_time"].dt.minute % 3 == 0).all(), "all on the slot grid"
        # Energy must match the truth: 2 days at a flat 9000 MW is 432 GWh.
        gwh = (df["value"] * 0.05).sum() / 1000
        assert abs(gwh - 2 * 24 * 9000 / 1000) < 1e-6, gwh
    finally:
        for p in raw.glob("fingrid_*.csv"):
            p.unlink()
        for p, data in backup.items():
            p.write_bytes(data)


def test_no_rows_are_fabricated_across_series():
    """The nine Fingrid feeds do not share a clock and do not have equal
    counts. An earlier version reindexed every series onto the union of all
    timestamps and forward-filled the gaps, which invented readings and made
    every series come out with an identical row count. Each series must keep
    exactly its own observations."""
    import importlib
    import pandas as pd
    import generate_dataset as gd

    raw = gd.DATA_RAW
    backup = {p: p.read_bytes() for p in raw.glob("fingrid_*.csv")}
    for p in backup:
        p.unlink()
    out = gd.DATA_LEVELS / "level0_naive.csv"
    out_backup = out.read_bytes() if out.exists() else None
    try:
        start = pd.Timestamp("2024-01-01", tz="UTC")
        fmt = "%Y-%m-%dT%H:%M:%S.000Z"
        plan = {"CONS_FI": (1, 480), "PROD_FI": (0, 300), "WIND_FI": (2, 120)}
        for code, (offset, n) in plan.items():
            ts = [start + pd.Timedelta(minutes=offset + 3 * i) for i in range(n)]
            pd.DataFrame({
                "dataset_id": 1, "series_code": code,
                "start_time": [t.strftime(fmt) for t in ts],
                "end_time": [(t + pd.Timedelta(minutes=3)).strftime(fmt) for t in ts],
                "value": 1000.0,
            }).to_csv(raw / f"fingrid_1_{code}.csv", index=False)

        importlib.reload(gd)
        gd.build(None, gd.load_config(), synthetic=False, fan_out=False)
        got = pd.read_csv(out, dtype=str).series_code.value_counts().to_dict()
        assert got == {c: n for c, (_, n) in plan.items()}, got
        assert len(set(got.values())) == 3, "counts must differ, not be padded equal"
    finally:
        for p in raw.glob("fingrid_*.csv"):
            p.unlink()
        for p, data in backup.items():
            p.write_bytes(data)
        if out_backup is not None:
            out.write_bytes(out_backup)
