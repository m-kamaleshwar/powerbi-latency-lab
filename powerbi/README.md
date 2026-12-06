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
| 5 | Multi-row card | Consumption GWh this year vs the previous year, and YoY % (whole previous year at levels 0 and 1; same period last year from level 2) |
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
   the fact means a full reload, which on 4.3 million rows takes several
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

1. New file. **File > Options > Current file > Data load: untick Auto date/time**
   before loading anything.
2. Get data > Parquet > `data/levels/level1_typed.parquet` > Load. Keep the
   table name `level1_typed`; the benchmark queries use it.
3. Check the types in Table view: `date` Date, `year` and `month_no` Whole
   number, `value_mw` Decimal. Set `year` and `month_no` to **Don't summarize**.
4. Measures from `dax/measures/L1_measures.dax`.
5. View > Themes > Browse > `powerbi/theme/fingrid-dark.json`.
6. Build the same page as level 0. Copy the three text boxes across from the
   level 0 file (Ctrl+C, Ctrl+V works between files), then rebuild the five
   data visuals with the same measures and these field swaps:

   | Visual | Level 0 field | Level 1 field |
   |---|---|---|
   | Peak output by series (bar) | `series_code` | `series_code` |
   | Average consumption by day (line) | `date_text` | `date` |
   | Card | Total consumption GWh, GWh prior year, YoY % | same measures |
   | Average output by month and series (matrix) | `year_text`, `month_name` | `year`, `month_no` |
   | Year slicer | `year_text` | `year` |

7. Save as `powerbi/level1_typed.pbix`.

Still a single table and still no relationships, so time intelligence is still
not available: the prior year is found by hand from the `year` column. That gap
is what motivates level 2.

## Level 2: star schema

Build it as a copy of the level 1 file so every visual keeps its formatting.
The order matters: measures and visual fields move to the new tables before
the old table is deleted, so nothing breaks on the way.

1. Open `level1_typed.pbix` > File > **Save as** > `powerbi/level2_star.pbix`.
2. Get data > Parquet, five times, from `data/levels/star/`: `fact_reading`,
   `dim_date`, `dim_time`, `dim_series`, `dim_quality`. For `fact_reading`
   choose **Transform Data** and remove the `value_cmw` column (level 3 uses
   it; level 2 must not carry it). Close & Apply.
3. Model view. Delete any relationship Power BI created on its own, then add
   these, all one to many, single direction:

   | From | To |
   |---|---|
   | `dim_date[date_key]` | `fact_reading[date_key]` |
   | `dim_time[time_key]` | `fact_reading[time_key]` |
   | `dim_series[series_key]` | `fact_reading[series_key]` |
   | `dim_quality[quality_key]` | `fact_reading[quality_key]` |

   `level1_typed` must have no relationships.
4. Select `dim_date` > Table tools > **Mark as date table** > `date`. Without
   this, `SAMEPERIODLASTYEAR` returns blank. Then select `dim_date[month_name]`
   > Column tools > **Sort by column** > `month_no`.
5. Move the six measures. For each one: select it > Measure tools >
   **Home table** > `fact_reading`. Then replace its formula with the level 2
   version from `dax/measures/L2_measures.dax`. Keep the names.
6. Swap the visual fields to the dimensions:

   | Visual | Level 1 field | Level 2 field |
   |---|---|---|
   | Peak output by series (bar) | `level1_typed[series_code]` | `dim_series[series_code]` |
   | Average consumption by day (line) | `level1_typed[date]` | `dim_date[date]` |
   | Average output by month and series (matrix) | `year`, `month_no` | `dim_date[year]`, `dim_date[month_name]` |
   | Year slicer | `level1_typed[year]` | `dim_date[year]` |

   Rename `year` to **Year** in each visual's field well, as at level 1.
7. Delete the `level1_typed` table (Model view > right-click > Delete). If any
   visual shows an error now, a field in step 6 was missed.
8. Hide every `*_key` column from report view, and set `dim_date[year]` and
   `[month_no]` to **Don't summarize**.
9. Update the scope text box, for example: "Level 2: star schema, one fact
   table and four dimensions, 4.3 million rows."
10. Save.

Check before measuring: 2024 and 2025 cards show the same values as level 1.
2026 shows a different prior year and YoY, by design. `python
src/check_levels.py` prints the values the 2026 card must show.

## Level 3: integer storage and a DAX rewrite

Same tables and relationships as level 2. Two changes: the value is stored as a
whole number (`value_cmw`, MW x 100) instead of a decimal (`value_mw`), and the
measures are rewritten for it. Visuals do not change.

1. Open `level2_star.pbix` > File > **Save as** > `powerbi/level3_dax.pbix`.
2. Home > **Transform data** > `fact_reading`. In Applied Steps, delete the
   step that removed `value_cmw`. Then right-click `value_mw` > **Remove**.
   Check `value_cmw` is **Whole number**. Close & Apply.
   The measures will show errors until step 3; that is expected.
3. Replace each of the six measure formulas with the level 3 version from
   `dax/measures/L3_measures.dax`. Keep the names, so the visuals keep working.
4. Update the scope text box, for example: "Level 3: star schema, value stored
   as a whole number, rewritten DAX, 4.3 million rows."
5. Save. Check the page shows exactly what level 2 showed, including the 2026
   card (76.17K prior year, +2.71%).

Optional, worth a mention on camera but not part of the measurement (it changes
the cost of clicking, not of loading the page):

- File > Options > Current File > **Query reduction**: an Apply button on
  slicers, so dragging a slicer fires one query instead of one per step.
- Format > **Edit interactions**: turn off cross-highlighting between visuals
  that do not need it.

## Level 4: pre-aggregation

Same model as level 3 plus one small summary table, `agg_daily`: one row per
day, series and quality flag (about 27,000 rows) with the average, minimum,
maximum and count of readings. The measures read it instead of the 4.3 million
row fact. `fact_reading` stays in the model for anyone who needs the detail.

1. Open `level3_dax.pbix` > File > **Save as** > `powerbi/level4_agg.pbix`.
2. Get data > Parquet > `data/levels/star/agg_daily.parquet` > Load. Only the
   daily table: no visual or query here uses `agg_hourly`, and importing it
   would add about 594,000 rows for nothing.
3. Model view: three relationships, one to many, single direction:
   `dim_date[date_key]` to `agg_daily[date_key]`,
   `dim_series[series_key]` to `agg_daily[series_key]`,
   `dim_quality[quality_key]` to `agg_daily[quality_key]`.
   Delete any other relationship Power BI created on `agg_daily`.
4. Replace each of the six measure formulas with the level 4 version from
   `dax/measures/L4_measures.dax`. Keep the names. Visuals do not change.
5. Hide the `*_key` columns of `agg_daily`.
6. Update the scope text box, for example: "Level 4: star schema plus a daily
   summary table that the visuals read, 4.3 million rows."
7. Save. Check the page shows exactly what level 3 showed, including the 2026
   card (76.17K prior year, +2.71%).

Not used here: Model view > **Manage aggregations**. Power BI only redirects
queries to an aggregation table automatically when the detail table is in
DirectQuery mode. Everything in this lab is import mode, so the measures read
the summary table explicitly instead.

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
