# Building the five .pbix files

Every level answers the same five questions with the same five visuals. Only the
model underneath changes. Keep the page layout identical or the comparison means
nothing.

Save each file in this folder as `level0_naive.pbix`, `level1_typed.pbix`,
`level2_star.pbix`, `level3_dax.pbix`, `level4_agg.pbix`. Levels 2 and 3 share a
model, so level 3 starts as a copy of level 2.

> `.pbix` files are not committed. They are large, they are binary, and git
> cannot diff them. The repo gives you the data, the DAX and the recipe; the
> file is five minutes of clicking.

## The page, identical at every level

| # | Visual | Question |
|---|--------|----------|
| 1 | Card | Total consumption energy (GWh) for the whole period |
| 2 | Line chart | Average MW per day for consumption |
| 3 | Clustered bar | Peak MW by series |
| 4 | Matrix | Average MW by month and series |
| 5 | Multi-row card | Consumption GWh this year vs the same period last year, and YoY % |
| - | Slicer | Year |
| - | Slicer | Series category |

---

## Level 0: the naive flat file

1. **Turn type detection off first.** File > Options and settings > Options >
   Global > Data Load, and under Type Detection choose **Never detect column
   types and headers for unstructured sources**. Do this before you load
   anything. If you skip it, the next step quietly ruins the lab.
2. Get data > Text/CSV > `data/levels/level0_naive.csv`. Before clicking
   anything else, check **File origin** in the import dialog. It must say
   **65001: Unicode (UTF-8)**. If it says 1252: Western European (Windows),
   change it.

   The generator writes a UTF-8 byte order mark so Power BI should pick this up
   on its own, but confirm it. Read as 1252, the non-breaking space inside
   every number arrives as the two characters `Â ` and the measures fail with
   `Cannot convert value '9Â999.97' of type Text to type Number`. Finnish
   characters in the series names and comments are mangled too.

3. Click **Transform Data**, not Load, and check the Applied Steps list on the
   right. If a **Changed Type** step is there, right-click it and Delete. Every
   column must stay text, with the ABC icon in the header.

   This matters more than it looks. Power Query reads `999,99` with the comma
   as a thousands separator and stores **99999**, so the measures return
   numbers that are a hundred times too large with the decimals gone. It also
   converts the timestamp columns to real datetimes, which hands level 0 a
   working date hierarchy it is not supposed to have. Removing the step after
   the fact means a full reload, which on three million rows takes several
   minutes, so set the option first.
4. File > Options and settings > Options > Current File > Data Load: leave
   **Auto date/time** ticked. It is on by default and it quietly builds a hidden
   date table for every date column in the model.
5. One table, no relationships.
6. Create the six measures by pasting them one at a time from
   `dax/measures/L0_measures.dax` (Modeling > New measure).

   Use `dax/measures/`, never `dax/queries/`. The files in `dax/queries/` are
   complete `EVALUATE` statements for the benchmark harness; they return tables
   and Power BI rejects them as measures with errors such as
   `The syntax for 'ORDER BY' is incorrect`.

Expect a slow refresh and a slow page. Record it. That footage is the hook for
the video.

## Level 1: types and pruning

1. Get data > `data/levels/level1_typed.parquet` (Parquet connector, or Folder
   if you prefer). Six columns, correct types already.
2. Turn **Auto date/time off** before the first refresh.
3. Still a single table, still no relationships, so time intelligence is still
   not available. That gap is what motivates level 2.
4. Measures from `dax/measures/L1_measures.dax`.

## Level 2: star schema

1. Import `data/levels/star/fact_reading.parquet` and the four dimensions:
   `dim_date`, `dim_time`, `dim_series`, `dim_quality`.
2. Relationships, all single direction, one side on the dimension:

   | From | To | Cardinality | Cross filter |
   |---|---|---|---|
   | `dim_date[date_key]` | `fact_reading[date_key]` | one to many | single |
   | `dim_time[time_key]` | `fact_reading[time_key]` | one to many | single |
   | `dim_series[series_key]` | `fact_reading[series_key]` | one to many | single |
   | `dim_quality[quality_key]` | `fact_reading[quality_key]` | one to many | single |

3. Table tools > Mark as date table on `dim_date[date]`. Without this,
   `SAMEPERIODLASTYEAR` returns blank.
4. Sort-by columns: `dim_date[month_name]` by `[month_no]`,
   `dim_time[time_label]` by `[time_key]`.
5. Hide every `*_key` column from report view. Nobody should slice on a
   surrogate key.
6. Measures from `dax/measures/L2_measures.dax`.

## Level 3: the same model, better DAX

Copy `level2_star.pbix` to `level3_dax.pbix` and replace the five measures with
`dax/measures/L3_measures.dax`. Change nothing else. Any speed-up here is DAX alone,
which is exactly the point to make on camera.

Also worth showing while you are here:

- File > Options > Current File > **Query reduction**: add an Apply button to
  slicers, so dragging a slicer fires one query instead of one per step.
- Format > Edit interactions: turn off cross-highlight between visuals that do
  not need it. Five visuals that all cross-filter each other means five queries
  per click.
- In each visual's Format pane, leave **Show items with no data** off.

## Level 4: pre-aggregation

1. Start from `level3_dax.pbix`.
2. Import `agg_daily.parquet` and `agg_hourly.parquet`.
3. Relationships: `dim_date[date_key]` to `agg_daily[date_key]` and
   `dim_series[series_key]` to `agg_daily[series_key]`, same for `agg_hourly`
   on `[date_key]`, `[hour]` and `[series_key]`.
4. Measures from `dax/measures/L4_measures.dax`. They read the aggregate and weight the
   average by `reading_count`, so partial days stay correct.
5. Optional, and a good closing beat for the video: Model view > right-click
   `agg_daily` > **Manage aggregations**, map `value_mw_avg` to
   `fact_reading[value_mw]` with summarization Average, `reading_count` to Count
   of rows, and `date_key` / `series_key` as GroupBy. The engine then redirects
   matching queries to the aggregate on its own, and the level 3 measures get
   level 4 speed with no measure changes.

---

## Capturing a measurement

1. View > Performance analyzer > Start recording.
2. Refresh visuals. Click the slicers a few times if you want slicer cost in
   the recording.
3. Export, and save the JSON into `results/raw/` as `level0.json`, `level1.json`
   and so on.
4. Parse it:

   ```bash
   python src/parse_performance_analyzer.py results/raw/level2.json --label "L2 star schema"
   ```

5. With the same .pbix still open, run the scripted benchmark, which repeats
   each query five times with the storage-engine cache cleared between runs:

   ```bash
   python src/dax_benchmark.py --level 2 --label "L2 star schema"
   ```

6. After all five levels: `python src/report.py --dark`

## Screenshots

Drop before and after screenshots in `powerbi/screenshots/`. The README links
them from the results section.
