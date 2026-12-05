# Video plan: 3 million rows, one laptop, five levels of Power BI tuning

Target length 15 to 18 minutes. The whole video is one continuous story: a
dashboard that takes half a minute to answer a question, taken apart and fixed
on camera, with a number at every step.

Record the level 0 footage first, before you have optimized anything, and record
it honestly. You cannot fake the first impression later.

## Working titles

- Why your Power BI dashboard is slow, measured on 3 million rows
- I made Power BI 100x faster on the same laptop. Here is every step
- 3 million rows of Finnish grid data, and five ways to make Power BI survive it

Pick the one that matches the number you actually measure. Do not promise 100x
if you get 40x.

## Thumbnail

Split frame. Left: the Performance Analyzer pane at level 0 with a visible
multi-second number. Right: the same pane at level 4. One word across the
middle. No face needed, the two numbers carry it.

## Beat sheet

**0:00 to 0:40 Cold open.** No intro, no channel logo. Click a slicer on the
level 0 report and let the viewer sit in the wait. Say the row count and the
machine spec. "Same data, same laptop, same five visuals. By the end of this
video this page answers in well under a second."

**0:40 to 2:00 The data and why it is real.** Fingrid open data, Finland's grid
operator. Nine series, three minute resolution, two years, 3.15 million rows.
Show `src/fingrid_fetch.py` running against the live API for a few seconds.
Mention that everything is reproducible with a free API key, and that there is a
synthetic mode for anyone who does not want to register.

**2:00 to 3:30 How we are going to measure.** This is the part most Power BI
videos skip and it is the reason to trust the rest. Show Performance Analyzer.
Then show the scripted benchmark finding the local engine port and running the
same query five times with the cache cleared. One sentence on why a warm cache
makes every optimization look like a miracle.

**3:30 to 5:30 Level 0, and reading the evidence before touching anything.**
Run `python src/build_levels.py --profile-only` and put the cardinality table on
screen. Point at `reading_id` and `row_hash`: three million distinct values
each, used by nothing. Explain column store compression in two sentences, no
more. The viewer should be able to predict the fix before you make it.

**5:30 to 7:30 Level 1, types and pruning.** Delete the columns. Fix the Finnish
decimal comma once at load instead of three million times at query time. Turn
off auto date/time and show what it was building. Re-measure. This is the
biggest single jump and it arrives early, which keeps people watching.

**7:30 to 10:30 Level 2, star schema.** Build the fact and four dimensions live,
or paste them in if the build is slow, but show the relationship view and say
out loud why every relationship is single direction. Mark the date table.
Re-measure. Then show the two value columns, float against scaled integer, in
DAX Studio's VertiPaq Analyzer.

**10:30 to 13:00 Level 3, DAX only.** Same file, same data, measures rewritten.
Put the before and after measure side by side on screen for the year-on-year
card: iterator and manual date shift, against VAR, KEEPFILTERS and
SAMEPERIODLASTYEAR. Re-measure. Land the point: no new data, no new hardware,
no new licence.

**13:00 to 15:00 Level 4, pre-aggregation, and where to stop.** Daily aggregate,
weighted average, min and max preserved. Show Manage aggregations redirecting
queries on its own. Then the honest caveat: this one adds something to maintain,
so it is last for a reason.

**15:00 to 16:30 The results table.** One chart, all five levels, your real
numbers. Say the machine spec again. Say which level gave the best return for
the least work, because that is the answer most viewers actually need.

**16:30 to end Close.** Repo link. One sentence on what the next video covers.

## What to say about yourself, once, briefly

Somewhere around the measurement section, not at the start: thirteen years in
banking data, validation and reconciliation, now working through the same
problems on open energy data. One sentence. Then back to the work.

## Description template

```
3 million rows of Finnish grid data in Power BI Desktop on one laptop, and five
levels of optimization, each one measured.

Repo, with the data pipeline, the DAX, and the benchmark harness:
https://github.com/<user>/fingrid-powerbi-latency-lab

00:00 The dashboard nobody wants to use
00:40 The data: Fingrid open data
02:00 How to measure latency properly
03:30 Level 0: reading the evidence first
05:30 Level 1: types and pruning
07:30 Level 2: star schema
10:30 Level 3: DAX only
13:00 Level 4: pre-aggregation
15:00 Results
```

## Things to have ready before you hit record

- Level 0 .pbix open and already refreshed once, so the first click is
  representative and not a cold file open.
- A terminal with the repo, font size large enough to read on a phone.
- DAX Studio connected, VertiPaq Analyzer tab already loaded.
- Notifications off. Power BI Desktop in a clean theme.
- Your machine spec written down: CPU, cores, RAM, Power BI Desktop version.
