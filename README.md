# Fingrid Power BI Latency Lab

[![CI](https://github.com/m-kamaleshwar/powerbi-latency-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/m-kamaleshwar/powerbi-latency-lab/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Power BI Desktop](https://img.shields.io/badge/Power%20BI-Desktop-F2C811)
![DAX](https://img.shields.io/badge/DAX-benchmarked-2CB5E8)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)

Why is a Power BI dashboard slow, and which fix actually makes it fast? This
project takes 4.3 million rows of real Finnish electricity grid data, builds the
same one-page report five times on five different models, and measures every
one of them on an ordinary 8 GB laptop.

**Status:** version 1.0. All five levels built and measured on 6 December 2026.
Every level is proved to return exactly the same answers as the first, so every
speed difference below is a fair comparison. The five reports are included as
Power BI templates, without data. Lint and tests run in GitHub Actions on every
push.

**Want to try it right now?** The whole pipeline runs without an API key: see
[Try it without an API key](#try-it-without-an-api-key).

![What the user waits for: the page, ready](results/charts/chart_04_pa_breakdown.png)

## What the project does

Power BI performance advice usually comes as a list of tips with no numbers
attached. This project measures the tips instead.

The same report page (a bar chart, a line chart, a card, a matrix and a year
slicer, plus three text boxes) is built five times, on five models of the same
data:

| Level | What changes |
|---|---|
| 0 | One flat CSV, every column text, 26 columns, no relationships |
| 1 | Correct data types, dead columns dropped |
| 2 | Star schema: one fact table, four dimensions, a marked date table |
| 3 | The value stored as a whole number, and the DAX rewritten |
| 4 | A daily summary table that the visuals read |

Every level is measured two ways: Power BI's own Performance Analyzer for what
the user waits for, and a scripted benchmark that times the same five queries
against the engine with its cache cleared before every run.

One rule holds throughout: **a faster number that answers an easier question is
not an optimization.** Every level must reproduce level 0's answers exactly,
and the repo proves it on every run.

## What the measurements revealed

1. **The boring fix wins.** Giving every column its correct data type and
   dropping the columns no visual uses made the page **22 times faster** (9,975
   ms to 444 ms) and the queries **235 times faster** (11,424 ms to 48.6 ms).
   It also shrank the model from 154 MB to 29 MB. Nothing after level 1 came
   close. Level 0 stored every number as text in Finnish format (`9 999,97`),
   so every measure converted text to numbers, row by row, on every click.

2. **After level 1, the page waits on Power BI, not on the data.** Levels 1 to
   4 all load the page in 364 to 444 ms. By level 1 each visual's query takes
   under 30 ms, a small fraction of the page; the rest is Power BI drawing
   visuals.
   That is why the engine got 235 times faster but the page only 22 times.

3. **Refreshing a naive model a second time does not help.** At level 0 the
   second refresh took 10,132 ms against 9,975 ms for the first. The most
   likely reason: the text conversion runs in the formula engine, and that work
   is not cached, so every refresh repeats it. Level 1 confirmed the prediction
   made from level 0: once the columns are typed, the second refresh (257 ms)
   takes about half the time of the first (444 ms).

4. **The star schema bought correctness, not speed.** Level 2 was no faster
   than level 1. What it changed was the answer. Levels 0 and 1 compare a year
   with the whole previous year, so 2026 (January to November) was set against
   all twelve months of 2025 and showed consumption **falling 7.30%**. With a
   marked date table, level 2 compares January to November with January to
   November: consumption **rose 2.71%**. A fast dashboard that compares 11
   months with 12 is fast and wrong. The star schema also made the model a
   third smaller (29.4 MB to 20.1 MB) and sorted the months January to
   December instead of alphabetically.

5. **Two popular tips did nothing measurable.** Storing the value as a whole
   number (MW x 100) instead of a decimal saved exactly nothing: both columns
   take 10.69 MB, because with about 142,000 distinct values the engine stores
   them the same way. Rewriting the measures (`SUM` for `SUMX`, variables,
   `KEEPFILTERS`, `DIVIDE`) changed nothing outside noise. The one real gain at
   level 3 came from grouping the matrix by whole-number keys instead of text
   (25.1 ms to 16.5 ms). These tips fix badly written models; they do not make
   well-written ones faster.

6. **A summary table must keep every column a question filters on.** The first
   level 4 design summarised by day and series only, which silently dropped the
   quality flag that the peak question filters on. It would have answered
   "peak of all readings" (54,823.46 MW summed across series) instead of "peak
   of final readings" (54,786.46 MW): a different question, answered faster.
   `src/check_levels.py` caught it before anything was built in Power BI. Once
   fixed, the summary made the queries 16% faster than level 3 and changed
   nothing the user can feel on a 20 MB model.

7. **My own pipeline nearly invented data.** The first version lined all nine
   Fingrid feeds up on one shared timeline and filled the gaps. Every series
   came out at exactly 545,448 rows: nine independent real-world feeds with
   identical row counts. That is not data, that is the code inventing rows. It
   also produced a year-on-year fall of 17% that never happened. The fix keeps
   one row per real observation, and handles a real change in the source:
   Fingrid moved these series to 3-minute records on 16 April 2024, and before
   that the same hours exist only as point readings, so both are resampled onto
   the same 3-minute grid. The result reconciles: 2024 consumption comes to
   81.57 TWh, against Finland's published figure of about 82 TWh.

8. **Power Query changes data without telling you.** Automatic type detection
   read `999,99` as a thousands separator and turned it into `99999`, with no
   error. Opening the UTF-8 file as Windows-1252 turned the non-breaking space
   in `9 999,97` into `9Â999.97`. Both are fixed in the build steps: type
   detection off for this source, file origin set to UTF-8, and the generator
   writes a UTF-8 byte order mark.

9. **An honest measurement needs a control.** Every recording includes three
   text boxes that query no data, so their time shows only how busy the laptop
   was. Four recordings were rejected because the control was out of range,
   among them a level 1 recording made five minutes after booting (text boxes
   255 ms against a normal 110 to 160 ms) that made level 1 look 50% slower
   than it is. One more was rejected because the file had not been reopened
   first. Reading the Performance Analyzer timeline also found a one-off
   576 ms stall in which all five queries waited together before the engine
   started; it did not repeat, so it is reported, not counted.

## Results

Measured on 6 December 2026. Machine: Dell Inspiron 5402, Intel Core i5-1135G7
(4 cores / 8 threads, 2.40 GHz base), 8 GB RAM, Windows 11 Home, Power BI
Desktop 2.160.1233.0 64-bit (November 2026).

| Level | Page ready, first refresh | Page ready, second refresh | Query engine, five questions | Model in memory |
|---|---:|---:|---:|---:|
| L0 naive flat CSV | 9,975 ms | 10,132 ms | 11,424 ms | 154.4 MB |
| L1 typed and pruned | 444 ms | 257 ms | 48.6 ms | 29.4 MB |
| L2 star schema | 364 ms | 259 ms | 70.0 ms | 20.1 MB |
| L3 integer + DAX rewrite | 383 ms | 327 ms | 62.0 ms | 20.1 MB |
| L4 daily summary table | 425 ms | 294 ms | 52.3 ms | 20.7 MB |

**Page ready** is Power BI's Performance Analyzer: time until the last visual is
drawn, for the first and the second refresh after opening the file. **Query
engine** is the sum of five median query times from `src/dax_benchmark.py`,
with the cache cleared before every run. **Model in memory** is read from the
engine's own storage tables.

Full figures, per question and per visual, are in
[`results/latency_summary.md`](results/latency_summary.md). How the numbers are
measured, and their limits, is in
[`docs/measurement-method.md`](docs/measurement-method.md).

![Query engine: the same five questions at each level](results/charts/chart_01_total_by_level.png)

![Median milliseconds per question](results/charts/chart_02_by_question.png)

![Model size inside Power BI](results/charts/chart_03_model_size.png)

## The Power BI report

All five reports are in [`powerbi/templates/`](powerbi/templates/) as Power BI
templates (`.pbit`): the page, the model, the relationships, the measures and
the Power Query steps, without any data. Each is about 30 KB.

| Template | Level |
|---|---|
| `level0_naive.pbit` | 0: one flat text table |
| `level1_typed.pbit` | 1: typed and pruned |
| `level2_star.pbit` | 2: star schema |
| `level3_dax.pbit` | 3: integer value, DAX rewritten |
| `level4_agg.pbit` | 4: daily summary table |

To open one, build the data first (step 4 below), then open the template in
Power BI Desktop. It asks for one parameter, `DataFolder`: the full path to
your `data\levels\` folder, ending with a backslash, for example
`C:\projects\powerbi-latency-lab\data\levels\`. Power BI then loads the data and
shows the same page that was measured.

The working `.pbix` files are not committed: level 0 alone is about 240 MB,
beyond GitHub's file limit. To build the reports from scratch instead,
[`powerbi/README.md`](powerbi/README.md) gives the steps for every level. Each
level is built as a copy of the one before, so the visuals and their formatting
stay identical and only the model underneath changes.

The page uses a dark theme, [`powerbi/theme/fingrid-dark.json`](powerbi/theme/fingrid-dark.json),
and the measures for each level are in [`dax/measures/`](dax/measures/). Those
are measures to paste into a report; the benchmark queries in `dax/queries/`
are full DAX queries and are not interchangeable with them.

## How it works

**Extract (Python).** `src/fingrid_fetch.py` downloads the nine series from
Fingrid's open data API. It respects the rate limit, resumes where it stopped,
and reads the API key from an environment variable, so no key is ever written
in the code.

**Level 0 (Python).** `src/generate_dataset.py` resamples every reading onto
the 3-minute grid, keeps one row per real observation, and writes the
deliberately naive file: 26 text columns, Finnish number formatting, and two
identifiers that are unique on every row. It refuses to substitute synthetic
data for real data unless asked, and records the source in
`data/levels/_provenance.json`.

**Levels 1 to 4 (Python).** `src/build_levels.py` builds the typed Parquet
file, the star schema (`fact_reading` plus `dim_date` with Finnish holidays,
`dim_time`, `dim_series`, `dim_quality`) and the daily and hourly summaries, and
writes a cardinality profile of every level 0 column. The profile predicts the
level 1 result before any DAX runs.

**Proving the answers match (Python).** `src/check_levels.py` reads every
level's files and checks them against level 0's answers. It computes the answer
to all five questions from the data itself, and proves its own arithmetic by
reproducing level 0's DAX results to the cent first.

**Measuring the engine (Python and DAX).** `src/pbi_connect.py` finds the
engine that Power BI Desktop runs on the laptop, including the Microsoft Store
version, and connects to it. `src/dax_benchmark.py` then runs each level's five
queries from [`dax/queries/`](dax/queries/) five times, clearing the cache
before every run and discarding the first. It records a fingerprint of every
answer next to its timing, and reads the model size from the engine.

**Measuring the page (Performance Analyzer).** Each level is recorded in Power
BI's Performance Analyzer: reopen the file, refresh twice, export.
`src/parse_performance_analyzer.py` reads the export, splits each visual into
DAX, render and other time, separates the first and second refresh, and works
out when the page was ready.

**Reporting.** `src/report.py` turns the raw results into
`results/latency_summary.md` and four charts, light and dark.

**Tested automatically (GitHub Actions).** `.github/workflows/ci.yml` runs on
every push: `ruff` checks the code, and `pytest` runs the whole pipeline end to
end on synthetic data, tests the Performance Analyzer parser against a trimmed
real export, and builds the report.

```mermaid
flowchart LR
  A["Fingrid open data API<br/>9 series, 3 min resolution"] --> B["fingrid_fetch.py"]
  B --> C["generate_dataset.py<br/>level0_naive.csv, 4.29M rows"]
  C --> D["build_levels.py"]
  D --> E["level1_typed.parquet"]
  D --> F["star/ fact + 4 dims"]
  D --> G["agg_daily, agg_hourly"]
  E & F & G --> X["check_levels.py<br/>same answers as level 0"]
  X --> H["Power BI Desktop<br/>5 .pbix files"]
  H --> I["dax_benchmark.py<br/>cache cleared each run"]
  H --> J["parse_performance_analyzer.py<br/>exported JSON"]
  I & J --> K["report.py<br/>tables and charts"]
```

## Datasets

All nine are active 3-minute series in MW, with ids verified against
data.fingrid.fi on 4 December 2026. January 2024 to the end of November 2026
gives 4,289,261 observations across the nine.

| ID | Series | Code |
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

The battery series starts in July 2025. The `quality_flag` column is not from
Fingrid: the generator adds it, at random, to imitate the status column a real
source system export carries. See
[`docs/data-quality-notes.md`](docs/data-quality-notes.md).

## The five questions

Every level answers exactly these, with the same grain and the same filters.

1. Total consumption energy (GWh) for the whole period
2. Average MW per day for consumption
3. Peak MW by series (final readings only)
4. Average MW by month and series
5. Consumption GWh this year against the whole previous year

From level 2 on, the report's card shows the same period last year instead,
which is the honest comparison for a part year like 2026. The benchmark keeps
the whole-year definition so all five levels answer the identical question.

## Project structure

```
powerbi-latency-lab/
├── README.md
├── LICENSE                          # MIT
├── requirements.txt
├── ruff.toml                        # lint rules
├── config/
│   └── config.json                  # dataset ids, start date, benchmark settings
├── src/
│   ├── fingrid_fetch.py             # Fingrid API client, rate-limit aware, resumable
│   ├── generate_dataset.py          # resamples the source, writes the level 0 file
│   ├── build_levels.py              # levels 1 to 4 and the cardinality profile
│   ├── check_levels.py              # proves every level gives level 0's answers
│   ├── diagnose_raw.py              # explains row counts in the raw Fingrid files
│   ├── pbi_connect.py               # finds and connects to the Power BI Desktop engine
│   ├── dax_benchmark.py             # times the queries, checks answers, reads model size
│   ├── parse_performance_analyzer.py  # Performance Analyzer export to tidy CSV
│   ├── report.py                    # summary table and charts
│   └── common.py                    # shared paths and helpers
├── dax/
│   ├── queries/                     # 25 benchmark queries: five questions, five levels
│   └── measures/                    # the six measures for each level's report
├── powerbi/
│   ├── README.md                    # how to build each level, step by step
│   ├── templates/                   # the five reports as .pbit templates, no data
│   └── theme/fingrid-dark.json      # the report theme
├── docs/
│   ├── optimization-levels.md       # what each level changes and why
│   ├── measurement-method.md        # how the numbers are measured, and their limits
│   └── data-quality-notes.md        # the source data's quirks and how they are handled
├── results/
│   ├── latency_summary.md           # the full results
│   ├── charts/                      # four charts, light and dark
│   └── raw/                         # every timing and every recording, unfiltered
├── tests/
│   ├── test_pipeline.py             # end-to-end pipeline and parser tests
│   └── sample_performance_analyzer.json  # a trimmed real recording
├── data/                            # created locally, not committed
└── .github/workflows/ci.yml         # lint and tests on every push
```

## Roadmap

- [x] Download nine real-time series from the Fingrid API, rate-limit aware and resumable
- [x] Build a deliberately naive level 0 file, and fix the pipeline bug that invented rows
- [x] Handle Fingrid's change to 3-minute records in April 2024 by resampling, and reconcile to Finland's published consumption
- [x] Build levels 1 to 4 and a cardinality profile
- [x] Prove every level returns level 0's answers, before and after building it in Power BI
- [x] Time five questions at every level against the Power BI Desktop engine, cache cleared each run
- [x] Record every level in Performance Analyzer, with a control for machine noise
- [x] Publish the results, charts and method
- [x] Publish the five reports as Power BI templates, with the data folder as a parameter
- [x] Lint and test in GitHub Actions on every push

## Setup and run, step by step

### Try it without an API key

The pipeline has a synthetic mode for anyone without a Fingrid key. It has to be
asked for, it writes `source_system = SYNTHETIC` into every row, and the report
prints that under every chart, so generated numbers can never pass as real
ones. This is what CI runs:

```bash
python -m pip install -r requirements.txt pytest ruff
ruff check src tests
python -m pytest tests -q
python src/generate_dataset.py --synthetic
python src/build_levels.py
```

The templates in `powerbi/templates/` open on synthetic data too. Point
`DataFolder` at your `data\levels\` folder.

`src/check_levels.py` is written for the real data period and will report
mismatches on synthetic data; that is expected. Everything below is only
needed for real Fingrid data and for measuring in Power BI.

### 1. Generate a Fingrid API key

1.1 Register with your email on Fingrid's open data website for API access.
1.2 Sign in to the Open Data portal.
1.3 Go to the Developer portal via the Control panel.
1.4 Sign in there again, separately.
1.5 Go to Products, then subscribe to Open Data Starter. You need to give the subscription a name.
1.6 Go to your Profile page to find your API keys.

### 2. Save your key as an environment variable

The scripts read the key from `FINGRID_API_KEY`, so it is never written in the
code.

Windows, permanently (open a new terminal afterwards):

```
setx FINGRID_API_KEY "your-key"
```

macOS or Linux, for the current terminal:

```bash
export FINGRID_API_KEY="your-key"
```

### 3. Install Python and the packages

3.1 Install Python 3.11 or later from python.org. On Windows, tick **Add Python
to PATH** during installation.
3.2 Clone this repository and open a terminal in its folder.
3.3 Install the packages:

```
python -m pip install -r requirements.txt
```

3.4 Optional but recommended: a virtual environment keeps this project's
packages separate. `python -m venv .venv`, then activate it with
`.venv\Scripts\activate` on Windows or `source .venv/bin/activate` on macOS or
Linux.

### 4. Fetch the data and build the levels

```
python src/fingrid_fetch.py --list
python src/fingrid_fetch.py --start 2024-01-01 --end 2026-12-01
python src/generate_dataset.py
python src/build_levels.py
python src/check_levels.py
```

The fetch takes several minutes because of Fingrid's rate limit, and resumes if
interrupted. `check_levels.py` should end with **ALL LEVELS MATCH LEVEL 0**. Its
expected answers are for January 2024 to November 2026; a different period
needs new expected values in the script.

### 5. Open the five Power BI reports

The quickest way: open each template in `powerbi/templates/` and give it your
`data\levels\` folder as `DataFolder`, ending with a backslash. Save each one as
a `.pbix` to keep the loaded data.

To build them from scratch instead, follow [`powerbi/README.md`](powerbi/README.md):
level 0 from the CSV, then each level as a copy of the one before. Two settings
matter at level 0: turn off automatic type detection before loading, and set
the file origin to UTF-8 (65001).

### 6. Connect Python to Power BI Desktop (Windows only)

6.1 Install the **MSOLAP (amd64)** OLE DB provider from Microsoft's
[Analysis Services client libraries](https://learn.microsoft.com/en-us/analysis-services/client-libraries)
page. It is a separate install from Power BI Desktop.
6.2 `python -m pip install pywin32`
6.3 With a `.pbix` open, check the connection:

```
python src/pbi_connect.py
```

It should print the engine's port and one catalog. Both the Microsoft Store and
the downloaded version of Power BI Desktop are found automatically.

### 7. Measure each level

Measure every level under the same conditions: restart the laptop, plug in the
charger, set the power mode to Best performance, wait about ten minutes, and
open only that level's file.

7.1 Time the queries, twice:

```
python src/dax_benchmark.py --level 2 --label L2_run1
python src/dax_benchmark.py --level 2 --label L2_run2
```

Every answer must match the key that `check_levels.py` prints. If one does
not, that level is answering a different question and its timing does not
count.

7.2 Record the page: close and reopen the file, wait a minute, then
Performance Analyzer > Start recording > Refresh visuals > Refresh visuals >
Stop > Export, to `results/raw/level2.json`. Before exporting, check the
control: the three text boxes should take about 110 to 160 ms on the first
refresh. If they take longer, the laptop was busy; record again.

### 8. Check the results

```
python src/parse_performance_analyzer.py results/raw/level0.json results/raw/level1.json results/raw/level2.json results/raw/level3.json results/raw/level4.json
python src/report.py --dark
```

The results are in `results/latency_summary.md` and the charts in
`results/charts/`. The raw timings stay in `results/raw/`, unfiltered, so any
run can be checked.

## Data source and licence

Data: Fingrid open data, [data.fingrid.fi](https://data.fingrid.fi), licensed
under Creative Commons Attribution 4.0 (CC BY 4.0). This project is independent
and not affiliated with Fingrid Oyj.

The `quality_flag` column is added by this project, not by Fingrid, and
synthetic mode is labelled as such wherever it appears. Neither is ever
presented as a measurement of real grid behaviour.

Code: [MIT licence](LICENSE).
