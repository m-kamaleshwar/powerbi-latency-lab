# Latency results

_PLACEHOLDER NUMBERS, not measured. Replace by running the benchmark yourself. Data: SYNTHETIC, 4,500 rows, not real grid behaviour._

## Page total, five visuals

| Level | Page total | vs level 0 |
|---|---:|---:|
| L0 naive flat CSV | 32,742 ms | 1.0x |
| L1 typed and pruned | 5,345 ms | 6.1x |
| L2 star schema | 1,137 ms | 28.8x |
| L3 DAX rewritten | 482 ms | 67.9x |
| L4 pre-aggregated | 110 ms | 297.2x |

## Median ms per question

| question                                               |      0 |     1 |   2 |   3 |   4 |
|:-------------------------------------------------------|-------:|------:|----:|----:|----:|
| Average MW by month and series (matrix visual)         |  5,304 |   918 | 245 | 112 |  27 |
| Average MW per day for consumption                     |  4,182 |   734 | 168 |  71 |  15 |
| Consumption GWh this year vs the same period last year | 11,628 | 2,142 | 388 | 153 |  35 |
| Peak MW by series                                      |  3,672 |   551 | 122 |  49 |  11 |
| Total consumption energy (GWh) for the whole period    |  7,956 | 1,000 | 214 |  97 |  22 |

## Bytes on disk

| Level | Size |
|---|---:|
| L0 naive flat CSV | 1.1 GB |
| L1 typed and pruned | 42.0 MB |
| L2 star schema | 23.8 MB |
| L4 pre-aggregated | 1.5 MB |

## Performance Analyzer breakdown

| run_label           |   dax_query_ms |   render_ms |   other_ms |
|:--------------------|---------------:|------------:|-----------:|
| L0 naive flat CSV   |          32100 |        2400 |        900 |
| L1 typed and pruned |           5240 |        1500 |        600 |
| L2 star schema      |           1115 |         980 |        430 |
| L3 DAX rewritten    |            473 |         910 |        400 |
| L4 pre-aggregated   |            108 |         870 |        390 |
