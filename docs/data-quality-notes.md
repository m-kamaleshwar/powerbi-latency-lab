# What is actually in the Fingrid files, and what the pipeline does about it

The source is not a tidy 3-minute feed. Everything below was found by
reconciling the Power BI totals against Finland's published annual electricity
consumption, which is around 82 TWh. Run `python src/diagnose_raw.py` to
reproduce any of it against your own pull.

## The cadence changed on 2024-04-16

Eight of the nine series carry no 3-minute records at all before that date.
For 2024-01-01 to 2024-04-15, exactly 106 days, the only record is a
zero-length reading where `startTime` equals `endTime`, at roughly 3-minute
spacing. From 2024-04-16 the series switch to proper 3-minute records, offset
to :01, :04, :07 rather than sitting on the hour.

Around the changeover both forms exist for the same instants, and there is a
band of 1-minute records as well.

`BATTERY_FI` (dataset 398) begins on 2025-07-31, after the switch, so its odd
rows are purely duplicates. Expect it to be absent from any 2024 view. That is
the series, not a gap.

A pull from January 2024 to the end of November 2026 therefore contains:

| Slot length | Rows | What it is |
|---:|---:|---|
| 0 min | 401,405 | point readings, the pre-April-2024 format |
| 1 min | 281,943 | the changeover band |
| 3 min | 3,882,892 | the main feed |
| 4 to 285 min | 1,055 | gaps and irregularities |

## Why the obvious handlings are all wrong

**Keep everything.** The overlap is counted twice. This inflated 2024 by about
17 TWh, reading 101 TWh against 2025's 84.

**Drop everything that is not 3 minutes.** This deletes 106 days of 2024,
roughly 50,880 slots per series, and understates the year by about 10 percent.

**Reindex onto a union of all timestamps and forward-fill.** This was the
original bug. The nine feeds do not share a clock, so the union is larger than
any single series and every series gets padded with repeated values. The
giveaway was all nine coming out at exactly 545,448 rows, which cannot happen
with independent feeds.

## What the pipeline does

`_load_raw` floors every observation onto the slot grid and averages within
the slot. Each series ends with at most one row per slot, every row really is
`interval_minutes` long, and a slot with no observation stays absent rather
than being filled in. Observations longer than one slot are excluded rather
than smeared across several.

Averaging the 1-minute records into their 3-minute slot is a judgement, not a
fact. It is right for an energy sum, since mean power over the slot times the
slot length is the energy, but it is a transformation and should be declared.

## Completeness, and why the report should show it

The run prints completeness per series against that series' own span:

```
CONS_FI    505,864 of 511,200 slots  99.0%   2024-01-01 to 2026-11-30
```

The eight older series land between 98.9 and 99.6 percent. That is normal for
a live TSO feed. Put the figure on the report page rather than implying the
data is complete.

## Totals to check against

After resampling, consumption reads 81.57 TWh for 2024, 84.39 TWh for 2025,
and 78.23 TWh for the eleven months of 2026. Finland's actual 2024 consumption
is near 82 TWh. If a change to this pipeline moves those numbers, something
has broken.
