# How the numbers are measured

A benchmark nobody can reproduce is an opinion. This is what the lab does and
what it does not claim.

## Two instruments, for two different questions

**Performance Analyzer** answers "what did that click cost the person looking at
the screen?" It records, per visual, the time spent in the DAX query, the time
spent rendering, and everything else. It includes the parts a scripted
benchmark cannot see: visual rendering, cross-highlighting, the slicer firing
queries at four other visuals. It is a single take, so one background process
can move it by hundreds of milliseconds.

**The scripted DAX benchmark** (`src/dax_benchmark.py`) answers "what does this
query cost the engine, repeatably?" It connects to the Analysis Services
instance that Power BI Desktop runs locally, submits the query text directly,
drains every row, and times the round trip. It repeats five times. It is blind
to rendering.

Both are reported. The gap between them is itself worth showing: at level 0 the
query is almost the whole wait, and from level 1 on the queries take
milliseconds and drawing the visuals is most of what is left, which is the
signal to stop optimizing the model.

Performance Analyzer reports per visual. Visuals load in parallel, so the page
figure used here is wall clock: from the Refresh click until the last visual is
drawn, for the first and the second refresh after opening the file. The first
refresh is not a fully cold cache (opening the file already drew the page once),
but it is measured the same way at every level.

**The control.** Every recording includes three text boxes that query no data.
Their time depends only on how busy the laptop is. A recording is accepted only
when the text boxes take roughly 110 to 160 ms on the first refresh and about
50 ms on the second; otherwise it is redone. Several recordings were rejected
this way (see `results/latency_summary.md` and the README).

## The rules the scripted benchmark follows

- **Cache cleared before every run.** Before each run the storage-engine cache is dropped
  with an XMLA `ClearCache`, then a trivial query warms the formula engine. Without
  this, run two onwards reads a cached result and every level looks instant.
- **Five iterations, first one discarded.** The first run after opening a file
  pays for memory mapping that no later run pays. The reported figure is the
  median of the remaining four, because a median survives one background
  antivirus scan and a mean does not.
- **Wall clock from the client.** The figure includes the ADOMD round trip and
  row materialisation, which is a few milliseconds. It is honest about what it
  measures and does not pretend to separate storage-engine from formula-engine
  time. For that split, run the same query in DAX Studio with Server Timings on.
  The repo prints the query id so the two line up.
- **Every level answers the same five questions, provably.** Same grain, same
  filters, same result. Each run records a fingerprint of the answer (the
  measure values), and `src/check_levels.py` computes the expected answers from
  the data itself and checks them against level 0's DAX. A faster number that
  answers an easier question is not an optimization.

## Model size

`src/dax_benchmark.py` also reads three DMVs from the live engine:
`DISCOVER_STORAGE_TABLES`, `DISCOVER_STORAGE_TABLE_COLUMNS` and
`DISCOVER_STORAGE_TABLE_COLUMN_SEGMENTS`. Summed by table, the segment sizes
give megabytes in memory per table and per column. That is the number that
explains the timings: cardinality drives size, and size drives scan time.

`src/build_levels.py` separately reports bytes on disk per level, and a
cardinality profile per column of the level 0 file. The profile is the artefact
to put on screen first, before any DAX, because it predicts the result.

## What would make these numbers not apply to you

- **Hardware.** Everything is single machine, so cores and memory bandwidth
  matter. Record yours. The repo asks for it in the results table.
- **Power BI Desktop version.** The engine changes. Record the version.
- **Row count.** 4.3 million rows on a laptop is the interesting middle: big
  enough that bad modelling hurts, small enough that good modelling makes it
  disappear. At thirty thousand rows none of this is measurable. At three
  hundred million, import mode on a laptop is the wrong tool.
- **Data shape.** These are nine smooth time series with low cardinality
  dimensions, which is a friendly case for compression. A fact table with
  genuinely high-cardinality attributes will not compress as far.

## Reporting honestly

The repo publishes the raw per-iteration timings in
`results/raw/dax_benchmark.csv`, not only the medians. If one level had a
run that was four times slower than its neighbours, it is visible in that file.
Ratios in the README are always the median of one level against the median of
level 0, on the same machine, on the same day.
