# Latency results

_Measured on this machine. Method: docs/measurement-method.md.  Data: real Fingrid open data, 4,289,261 rows._

## Page ready (Performance Analyzer)

| Level | First refresh | Second refresh | vs level 0 |
|---|---:|---:|---:|
| L0 naive flat CSV | 9,975 ms | 10,132 ms | 1.0x |
| L1 typed and pruned | 444 ms | 257 ms | 22.5x |
| L2 star schema | 364 ms | 259 ms | 27.4x |
| L3 integer + DAX rewrite | 383 ms | 327 ms | 26.0x |
| L4 daily summary table | 425 ms | 294 ms | 23.5x |

## Query engine, five questions (DAX benchmark)

| Level | Total | vs level 0 |
|---|---:|---:|
| L0 naive flat CSV | 11,424.3 ms | 1x |
| L1 typed and pruned | 48.6 ms | 235x |
| L2 star schema | 70.0 ms | 163x |
| L3 integer + DAX rewrite | 62.0 ms | 184x |
| L4 daily summary table | 52.3 ms | 218x |

## Median ms per question

| question                                            |     0 |   1 |   2 |   3 |   4 |
|:----------------------------------------------------|------:|----:|----:|----:|----:|
| Average MW by month and series (matrix visual)      | 4,177 |  13 |  25 |  17 |  12 |
| Average MW per day for consumption                  | 1,097 |  13 |  14 |  15 |  14 |
| Consumption GWh this year vs last year              | 1,834 |  11 |  17 |  16 |  12 |
| Peak MW by series                                   | 3,273 |   7 |   8 |   8 |   9 |
| Total consumption energy (GWh) for the whole period | 1,043 |   5 |   6 |   6 |   6 |

## Model size in memory (VertiPaq)

| Level | Size |
|---|---:|
| L0 naive flat CSV | 154.4 MB |
| L1 typed and pruned | 29.4 MB |
| L2 star schema | 20.1 MB |
| L3 integer + DAX rewrite | 20.1 MB |
| L4 daily summary table | 20.7 MB |

## Performance Analyzer breakdown

| run_label   |   dax_query_ms |   render_ms |   other_ms |
|:------------|---------------:|------------:|-----------:|
| level0      |         21,436 |         612 |      1,093 |
| level1      |             88 |         813 |      1,258 |
| level2      |            115 |         748 |        913 |
| level3      |            117 |         790 |        994 |
| level4      |            164 |         795 |      1,171 |
