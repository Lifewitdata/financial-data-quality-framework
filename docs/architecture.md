# Architecture

## The problem in one line

Daily prices for about 500 companies arrive from more than one source,
and bad prices reach clients. This system checks the data every day,
flags what is wrong, says who should fix it, and shows the result on
a dashboard.

## How it fits together

```
yfinance (primary) ─┐
                    ├─► data/raw/*.parquet (never edited)
Stooq (secondary) ──┘        │
                             ▼
                    DuckDB: prices, prices_secondary, companies
                             │
              ┌──────────────┼──────────────┐
              ▼              ▼              ▼
        rule checks   anomaly checks   reconciliation
        (SQL)         (SQL + Python)   (SQL join)
              │              │              │
              └──────────────┼──────────────┘
                             ▼
                    dq_issues (one standard format)
                             │
              ┌──────────────┼──────────────┐
              ▼              ▼              ▼
           triage        scoring       dashboard
           (Python)      (SQL)         (Streamlit)
```

- Ingestion (src/ingest.py) downloads with yfinance, saves raw Parquet,
  and loads DuckDB. It is re-runnable: old rows for a ticker are
  deleted before new rows are inserted, so a second run never creates
  duplicates.
- Checks (src/checks.py, src/anomaly.py) do the heavy work in SQL.
  Python only does what SQL cannot: calling APIs, building exchange
  calendars, median/MAD statistics, and decisions.
- Reconciliation (src/reconcile.py) joins primary and secondary prices
  on (ticker, date) in SQL.
- Triage (src/triage.py) reads its rules from thresholds.yaml and
  writes the level (L1 / L2 / Escalate) onto each issue. L1 fixes are
  logged in dq_fixes.
- Scoring (src/scoring.py) is one SQL aggregation into dq_scores.
- The dashboard (dashboards/app.py) reads dq_issues and dq_scores
  only. It never recalculates a check.
- run_daily.py runs the whole chain in one command.
- Tests (tests/test_checks.py) use tiny in-memory tables, one known
  bad row per check.
- Error injection (src/inject.py) proves the checks work by injecting
  known errors and measuring precision and recall.

## The standard issue format

Every check writes the same columns to dq_issues:

ticker, date, check_name, dimension, severity, details

Level is added by triage. Keeping one format is what makes the
dashboard, the scoring and the runbook simple.

## How it scales to 100K companies and 100TB+

This project runs on a laptop with DuckDB standing in for a warehouse.
The design choices are the ones that carry over:

1. Push computation into SQL. A check is one query over all rows, not
   a Python loop over rows. There is no iterrows() on large data
   anywhere in this project.
2. Store as Parquet, partitioned by date. Raw files are per ticker
   and per date range; in production they would be partitioned by
   date so a daily run reads only the new partition.
3. Run incrementally. A daily run checks only new days, not the full
   5-year history. The checks are written so they can take a date
   range; the full-history run is for the first load only.
4. Select only the columns needed. Every SQL check lists its columns
   instead of SELECT *.
5. Move the same SQL to a warehouse. DuckDB SQL here is standard
   enough to move to Snowflake or BigQuery, and the window functions
   and aggregations map directly to Spark SQL for the 100TB case.
   The Python orchestration (ingest, triage, scoring driver) stays
   the same; only the connection and the storage change.
