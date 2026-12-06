# What changes at each level, and why it works

Power BI feels slow for a small number of reasons that repeat across every
report. This lab isolates them one at a time so you can attribute a speed-up to
a single cause instead of to a weekend of tinkering.

Two facts explain most of what follows.

**One. VertiPaq stores columns, not rows.** Each column is compressed on its
own. The compression depends almost entirely on how many distinct values the
column holds. A column with nine distinct values across 4.3 million rows costs
almost nothing. A column with millions of distinct values costs more than
everything else in the model put together.

**Two. A DAX query runs in two engines.** The storage engine scans compressed
columns, in parallel, very fast, and caches its results. The formula engine
does everything the storage engine cannot express, single threaded, with no
cache. Slow DAX is usually DAX that has pushed work into the formula engine.

---

## Level 0: the naive flat file

**What it is.** One table, about 4.3 million rows, 26 columns, everything text.

**Why it is slow.**

- `reading_id` and `row_hash` are unique on every row. Two columns with three
  million distinct values each. They are never used by any visual, and they can
  easily dominate the model.
- Numbers stored as text (`"9 986,72"`) cannot be aggregated. Every measure
  repairs the string per row, in the formula engine, 4.3 million times.
- Dates stored as text have no order, no hierarchy and no time intelligence.
  Sorting `date_text` sorts alphabetically.
- Auto date/time silently adds a hidden date table per date column.
- The same calendar fact is repeated in six columns (`year_text`, `month_name`,
  `hour_text`, `minute_text`, `weekday_name`, `date_text`), none of which the
  engine can relate to each other.

**The lesson.** Nothing here is exotic. This is what a source extract looks
like when nobody has owned the model.

## Level 1: types and pruning

**What changes.** Drop the two unique identifier columns and the free text
comment. Parse the Finnish decimal comma once, at load, into a real double.
Parse the timestamp once into a real datetime. Keep six columns instead of
twenty six. Store it as Parquet instead of CSV. Turn off auto date/time.

**Why it works.** The unique columns are gone, so the dictionary cost goes with
them. The value column can now be summed by the storage engine instead of
repaired by the formula engine. Parquet is already columnar and typed, so the
refresh does less work too.

**What to expect.** The largest single jump in the whole lab, usually close to
an order of magnitude, from nothing more than deleting columns and fixing types.

**What is still wrong.** It is still one flat table. There is no date table, so
no time intelligence, and the year-on-year question still has to shift dates by
hand.

## Level 2: star schema

**What changes.** Split into a narrow fact table of integer keys plus a measure,
and four small dimensions: date, time of day, series, quality. Relationships
are one to many, single direction. `dim_date` is marked as a date table.

**Why it works.**

- The fact table is now keys and a number. Integer keys with low cardinality
  compress to very little.
- Filters land on a nine-row or three-row dimension, not on 4.3 million rows,
  and propagate down the relationship. The engine filters a small table and
  intersects, instead of scanning a big one.
- A real date table unlocks time intelligence, so `SAMEPERIODLASTYEAR` replaces
  a hand-rolled filter over the whole fact.
- Single-direction relationships keep the filter paths unambiguous. Bidirectional
  filtering is the most common accidental cause of slow models.

**Also in the build.** `value_cmw` holds the same number as `value_mw`, scaled
by 100 and stored as an integer. Compare the two columns in DAX Studio's
VertiPaq Analyzer: value encoding on an integer beats dictionary encoding on a
float, and the measure is identical after a divide.

## Level 3: integer storage and a DAX rewrite

**What changes.** The fact value is stored as a whole number (`value_cmw`, MW x
100) instead of a decimal, and the measures are rewritten for it. Same tables,
same relationships, same visuals.

| Change | What it is for |
|---|---|
| decimal `value_mw` replaced by integer `value_cmw` | whole numbers often compress better in VertiPaq; measured as model size |
| `SUMX ( fact, fact[value] )` to `SUM ( fact[value_cmw] )` | readability. The engine runs a single-column SUMX as a plain scan anyway |
| unit conversion on the total, not per row | one multiplication instead of 4.3 million |
| the same expression written twice to a `VAR` | evaluated once, and easier to read |
| `KEEPFILTERS ( dim[x] = "y" )` | meaning, not speed: intersects with a slicer instead of replacing it |
| `/` to `DIVIDE` | safety: blank instead of an error on divide by zero |

**What to expect.** Probably little or no change in speed: by level 2 every
question already runs in milliseconds, and the level 2 measures were already
plain SUM and CALCULATE. That is worth showing. Most DAX performance advice is
about fixing badly written measures; it does not make good ones faster. The
measurable question here is whether integer storage makes the model smaller.

## Level 4: pre-aggregation

**What changes.** A daily summary table, `agg_daily`, sits beside the fact: one
row per day, series and quality flag, about 27,000 rows instead of 4.3 million.
The measures read the summary. The fact stays in the model for detail.

**Why it can help.** A daily trend over the whole period needs 1,065 points. At
level 3 the engine computes them from 4.3 million rows; at level 4 it reads the
summary. On a model this size the engine is already fast, so expect a small
effect: the measured question is whether a summary table still pays its way
once levels 1 to 3 are done.

**The three traps, all handled here.**

- An average of averages is wrong unless every group has the same number of
  readings. The summary carries `reading_count` and the measures weight by it.
- A maximum cannot be recovered from an average. The summary carries
  `value_mw_min` and `value_mw_max`.
- A summary only answers questions on the columns it was grouped by. The first
  version was grouped by day and series only, which silently dropped the
  quality flag the peak question filters on: it would have answered a different
  question, faster. It is now grouped by quality as well, and
  `src/check_levels.py` proves every level gives level 0's answers.

**Where to stop.** A summary table is a second copy of the truth that has to be
refreshed and reconciled. Reach for it when levels 1 to 3 are done and the
report is still slow, not before.

---

## What this lab deliberately leaves out

- DirectQuery and composite models. Everything here is import mode on one
  laptop, which is what most Power BI Desktop work actually is.
- Incremental refresh, which is a Service and Premium story rather than a
  Desktop one.
- Visual count. Fifteen visuals on a page is its own problem, and fixing it is
  not interesting to watch. The page here stays at five throughout.
