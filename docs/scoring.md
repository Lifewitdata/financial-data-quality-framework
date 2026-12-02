# Scoring

## Formula

For each company:

```
score = 100 - (high_weight * high_count
               + medium_weight * medium_count
               + low_weight * low_count)
```

The result is floored at 0 and capped at 100. A company with no issues
scores 100.

Weights live in config/thresholds.yaml, under scoring_weights:

- High: 10 points per issue
- Medium: 5 points per issue
- Low: 2 points per issue

## Why these weights

A High issue means a number cannot be trusted as it is, so it costs
the most. A Medium issue needs a look before the data is used. A Low
issue is a small blemish. The weights are a starting point, not a law:
if the team finds that one kind of issue matters more in practice,
change the weights in thresholds.yaml and re-run scoring.

## What is counted

Counts come from dq_issues, grouped by ticker and severity. The score
is computed in SQL (src/scoring.py, sql/03_scoring.sql) and written to
dq_scores, one row per company, with high_count, medium_count,
low_count, total_issues, country, sector and as_of_date.

## Rollups

The dashboard rolls scores up by country and by sector by taking the
average score of the companies in that group. A country or sector
average is only as good as the companies in it, so always look at the
worst companies in a low group before deciding the whole group is bad.

## Example

A company with 1 High issue and 2 Medium issues:

```
score = 100 - (10 * 1 + 5 * 2 + 2 * 0) = 100 - 20 = 80
```

A company with 11 High issues scores 100 - 110 = -10, floored to 0.
