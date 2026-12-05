# Model measures, per level

Two different things live in this repo and they are not interchangeable.

- `dax/queries/` holds **benchmark queries**: complete DAX statements starting
  with `EVALUATE`. They return tables. `src/dax_benchmark.py` sends them
  straight to the engine. They cannot be pasted into a Power BI measure.
- `dax/measures/` holds **model measures**: scalar expressions. These are what
  you paste into Power BI Desktop with Modeling > New measure.

Pasting a query into a measure gives you errors like
`The syntax for 'ORDER BY' is incorrect` or
`The expression refers to multiple columns. Multiple columns cannot be
converted to a scalar value.` That means you took the file from the wrong
folder.

Each level defines the same six measures, so the five report pages are
identical and only the model underneath changes:

| Measure | Used by |
|---|---|
| `Total consumption GWh` | card, question 1 |
| `Avg consumption MW` | line chart, question 2 |
| `Peak MW` | bar chart, question 3 |
| `Avg MW` | matrix, question 4 |
| `GWh prior year` | multi-row card, question 5 |
| `YoY %` | multi-row card, question 5 |

Paste one measure at a time. Include the name and the `=`.
