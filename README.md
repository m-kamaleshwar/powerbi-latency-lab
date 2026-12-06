# Fingrid Power BI latency lab
[![ci](https://github.com/m-kamaleshwar/powerbi-latency-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/m-kamaleshwar/powerbi-latency-lab/actions/workflows/ci.yml)

4.3 million rows of Finnish electricity grid data, one laptop, and five
versions of the same dashboard. Each version is measured, not guessed.

Power BI advice is usually a list of tips with no numbers attached. This repo
takes one realistic dataset, builds the same five visuals five times on top of
five different models, and measures every one of them with the storage-engine
cache cleared between runs. The pipeline, the DAX, and the measurement harness
are all here, so the result is reproducible on your own machine.

```
level 0   one flat CSV, every column text, 26 columns, no relationships
level 1   correct types, dead columns dropped, Parquet
level 2   star schema: narrow fact, four dimensions, single-direction filters
level 3   same model, DAX rewritten
level 4   daily and hourly pre-aggregations
```

## Quick start

```bash
pip install -r requirements.txt

# Real Fingrid data. Free key: https://data.fingrid.fi/en/instructions
export FINGRID_API_KEY=...
python src/fingrid_fetch.py --list                              # confirm the dataset ids
python src/fingrid_fetch.py --start 2024-01-01 --end 2026-01-01 # about 11 minutes
python src/generate_dataset.py
python src/build_levels.py
```

Real data is the default and the only path that runs without an explicit flag.
If `data/raw/` is empty, `generate_dataset.py` stops and says so rather than
quietly substituting generated numbers.

Synthetic mode exists for CI and for anyone who does not want to register. It
has to be asked for, it stamps `source_system = SYNTHETIC` into every row, and
it records itself in `data/levels/_provenance.json`, which the report then
prints under every chart:

```bash
python src/generate_dataset.py --synthetic
```

### The nine series

All active 3-minute MW series, ids verified against data.fingrid.fi on
2026-12-04. A pull from January 2024 to the end of November 2026 gives
about 4.3 million observations across the nine.

| id | Series | Code |
|---:|---|---|
| 193 | Electricity consumption in Finland | `CONS_FI` |
| 192 | Electricity production in Finland | `PROD_FI` |
| 181 | Wind power production | `WIND_FI` |
| 188 | Nuclear power production | `NUCLEAR_FI` |
| 191 | Hydro power production | `HYDRO_FI` |
| 202 | Industrial cogeneration | `COGEN_IND` |
| 201 | Cogeneration of district heating | `COGEN_DH` |
| 194 | Net import/export of electricity | `NETIMP_FI` |
| 398 | Battery energy storage discharging power | `BATTERY_FI` |

That writes `data/levels/`. Then follow [powerbi/README.md](powerbi/README.md)
to build the five `.pbix` files, and measure:

```bash
# with the .pbix for that level open in Power BI Desktop
python src/dax_benchmark.py --level 2 --label "L2 star schema"

# after exporting a Performance Analyzer recording
python src/parse_performance_analyzer.py results/raw/level2.json --label "L2 star schema"

# once all five levels are captured
python src/report.py --dark
```

## Results

> The committed charts use placeholder numbers so the repo renders before you
> have measured anything. Run the benchmark and `python src/report.py` to
> replace them with your own.

Machine: Dell Inspiron 5402, Intel Core i5-1135G7 (4 cores / 8 threads, 2.40 GHz base), 8 GB RAM, Windows 11 Home, Power BI Desktop 2.160.1233.0 64-bit (November 2026)

| Level | Page total, five visuals | vs level 0 | Model on disk |
|---|---:|---:|---:|
| L0 naive flat CSV | | 1x | |
| L1 typed and pruned | | | |
| L2 star schema | | | |
| L3 DAX rewritten | | | |
| L4 pre-aggregated | | | |

![Page total by level](results/charts/chart_01_total_by_level.png)

![Median milliseconds per question](results/charts/chart_02_by_question.png)

![Query time against render time](results/charts/chart_04_pa_breakdown.png)

The third chart is the one worth sitting with. At level 0 the DAX query is
almost the entire wait and rendering is noise. By level 4 rendering is most of
what is left, which is the signal that the model is no longer the problem.

## How it fits together

```mermaid
flowchart LR
  A["Fingrid open data API<br/>9 series, 3 min resolution"] --> B["fingrid_fetch.py"]
  B --> C["generate_dataset.py<br/>level0_naive.csv, 4.29M rows"]
  C --> D["build_levels.py"]
  D --> E["level1_typed.parquet"]
  D --> F["star/ fact + 4 dims"]
  D --> G["agg_hourly, agg_daily"]
  E & F & G --> H["Power BI Desktop<br/>5 .pbix files"]
  H --> I["dax_benchmark.py<br/>local AS engine, cold cache"]
  H --> J["parse_performance_analyzer.py<br/>exported JSON"]
  I & J --> K["report.py<br/>tables and charts"]
```

## Repo map

| Path | What it holds |
|---|---|
| `src/fingrid_fetch.py` | Fingrid API client, rate-limit aware, resumable |
| `src/generate_dataset.py` | resamples the source and builds the naive flat file |
| `src/build_levels.py` | the four physical layouts plus a cardinality profile |
| `src/diagnose_raw.py` | tells duplicate coverage apart from sole coverage in data/raw |
| `src/pbi_connect.py` | finds the Power BI Desktop engine port and connects |
| `src/dax_benchmark.py` | repeatable DAX timings, cold cache, VertiPaq DMVs |
| `src/parse_performance_analyzer.py` | Performance Analyzer JSON to tidy CSV |
| `src/report.py` | one summary table and four charts, light and dark |
| `dax/queries/` | 25 files: five questions at five levels |
| `powerbi/README.md` | how to build each `.pbix`, step by step |
| `docs/optimization-levels.md` | what changes at each level and why it works |
| `docs/measurement-method.md` | how the numbers are measured, and their limits |
| `docs/youtube-script.md` | the video plan this repo was built for |

## The five questions

Every level answers exactly these, with the same grain and the same filters. A
faster number that answers an easier question is not an optimization.

1. Total consumption energy (GWh) for the whole period
2. Average MW per day for consumption
3. Peak MW by series
4. Average MW by month and series
5. Consumption GWh this year against the same period last year

## Requirements

- Python 3.11 or later, and `pip install -r requirements.txt`
- Power BI Desktop, for the dashboard half. Windows only.
- For `src/dax_benchmark.py`, one client library for the local engine:
  `pip install pywin32` or `pip install pyadomd pythonnet`
- Optional: [DAX Studio](https://daxstudio.org/), for the storage-engine and
  formula-engine split and for VertiPaq Analyzer

The data pipeline and the report run anywhere, including CI. Only the benchmark
needs Windows, because that is where the Power BI Desktop engine lives.

## Data and licence

Source data is Fingrid open data: Source Fingrid / data.fingrid.fi, license
CC 4.0 BY. The synthetic generator produces data with the same schema and a
similar shape so the repo is usable without an API key; synthetic runs are
labelled as such and are never presented as measurements of real grid
behaviour.

Code in this repo is MIT licensed. See [LICENSE](LICENSE).
