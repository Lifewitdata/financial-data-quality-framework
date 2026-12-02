# Financial Data Quality Framework

Daily prices for about 500 companies arrive from more than one source,
and bad prices reach clients. This system checks the data every day,
flags what is wrong, says who should fix it, and shows the result on
a dashboard.

## The problem in plain words

We get a price for every company, every trading day. Sometimes the
price is wrong: negative, higher than the day's high, missing, or
from a split that was never applied. Sometimes a whole day is missing,
or two sources disagree. If nobody checks, clients see the wrong
number and lose trust. This project is the checker.

## Architecture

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

- **Ingestion** (`src/ingest.py`): downloads 5 years for 500 tickers
  with yfinance, saves raw Parquet, loads DuckDB. Re-runnable: old
  rows for a ticker are deleted before new rows are inserted.
- **Rule checks** (`src/checks.py`, `sql/01_rule_checks.sql`): negative
  price, high < low, close outside high-low, duplicates, nulls,
  missing trading days (real exchange calendars), stale data,
  currency vs exchange mismatch. All in SQL, except the calendar.
- **Anomaly detection** (`src/anomaly.py`, `sql/02_anomaly.sql`):
  rolling z-score on daily returns (60-day window), volume spikes
  by IQR, median/MAD robust check in Python, suspected unadjusted
  splits (close falls ~50/66/75% but adj_close does not), and a
  market-wide filter so a market crash is not flagged as bad data.
- **Reconciliation** (`src/reconcile.py`, `sql/04_reconciliation.sql`):
  yfinance vs Stooq on (ticker, date), flag above 0.5%, match rate
  by ticker, exchange and country.
- **Triage** (`src/triage.py`): L1 auto-fix (logged in dq_fixes),
  L2 human investigation, Escalate to Data Science. Rules are in
  `config/thresholds.yaml`.
- **Scoring** (`src/scoring.py`, `sql/03_scoring.sql`, `docs/scoring.md`):
  0-100 per company, `100 - (10*high + 5*medium + 2*low)`, floored at 0.
- **Dashboard** (`dashboards/app.py`): Streamlit + Plotly, reads
  dq_issues and dq_scores only. Pages: Overview, Dimension heatmap,
  Region view, Issue explorer, Reconciliation.
- **Tests** (`tests/test_checks.py`): one pytest per check, each with
  a tiny table containing one known bad row.
- **Error injection** (`src/inject.py`): injects known errors and
  measures precision and recall per check. See below.

Every check writes to `dq_issues` in the same format:
`ticker, date, check_name, dimension, severity, details`.
Level is added by triage. All thresholds live in
`config/thresholds.yaml` — no threshold number is hard-coded in code.

## How to run it in VS Code

Unzip the project, open the folder in VS Code, then run these in the
VS Code terminal:

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

On Mac or Linux, activate with `source venv/bin/activate` instead
of the second line.

Then, sample mode first (no internet needed after install):

```
python src/generate_sample_data.py
python run_daily.py --sample
streamlit run dashboards/app.py
```

Sample mode uses 20 tickers over 2 years of clean synthetic data
(seed 42, so it is the same every run). It proves the whole pipeline
works offline.

Then, full mode (needs internet, downloads 500 tickers x 5 years):

```
python run_daily.py --full
```

Or a quick live test with 5 tickers:

```
python run_daily.py --limit 5
```

Other useful commands:

```
python -m pytest -q          # tests
python src/profile.py        # profiling summary
python src/inject.py         # error injection, precision/recall
```

## Injection results (measured, not claimed)

Run `python src/inject.py` to generate these. It injects exactly
50 negative prices, 30 swapped high/lows, 20 fake splits,
100 deleted days and 40 spikes into a copy of the clean sample,
runs the framework, and reports precision and recall per check.

Measured on 2026-12-02 in the build environment (sample data, seed 123):

| Check | Injected | True positives | False positives | Precision | Recall |
|---|---|---|---|---|---|
| negative_price | 50 | 50 | 0 | 1.000 | 1.000 |
| high_lt_low | 30 | 30 | 0 | 1.000 | 1.000 |
| suspected_unadjusted_split | 20 | 20 | 0 | 1.000 | 1.000 |
| missing_trading_days | 100 | 97 | 0 | 1.000 | 0.970 |
| daily_return_spike | 40 | 39 | 371 | 0.095 | 0.975 |

Read the last row honestly: recall is 0.975 — 39 of the 40 injected
spikes were found. Precision is 0.095 because the other injected
errors (negative prices, swapped high/lows, fake splits) each create
a return spike on the day itself and a rebound spike the next day,
and clean random-walk data also produces a few natural z-score
outliers above 3.0. Those extra flags are real anomalies, not a
broken check — but they are not the injected spikes, so they count
as false positives here. Missing-days recall is 0.970 because 3 of
the 100 deleted days were exchange holidays for that ticker's
exchange, so the calendar correctly said the exchange was closed
and they were not flagged.

The numbers are also in `data/processed/injection_results.csv`.
Re-run `python src/inject.py` any time to regenerate them.

## How it scales to 100K companies / 100TB+

1. Push computation into SQL — every check is one query, never a
   Python loop over rows. No `iterrows()` on large data.
2. Store as Parquet, partitioned by date.
3. Run incrementally — a daily run checks only new days, not the
   full history.
4. Select only the columns needed — no `SELECT *` in checks.
5. Move the same SQL to Snowflake, BigQuery or Spark. The Python
   orchestration stays the same; only the connection changes.

Full detail: `docs/architecture.md`. Rules: `docs/rules_catalog.md`.
What to do for each issue: `docs/runbook.md`. Scoring formula:
`docs/scoring.md`.

## Project layout

```
config/            thresholds.yaml, tickers.csv (500 tickers)
src/               common, ingest, profile, checks, anomaly, reconcile, triage, scoring, inject, generate_sample_data
sql/               reference SQL for rule checks, anomaly, scoring, reconciliation
docs/              rules_catalog, scoring, runbook, architecture
notebooks/         01_profiling.ipynb
dashboards/        app.py (Streamlit)
tests/             test_checks.py
data/raw/          downloaded Parquet (gitignored, never edited)
data/processed/    DuckDB database, summaries, injection results
data/sample/       clean synthetic sample Parquet
.github/workflows/ daily.yml (06:00 UTC daily run)
run_daily.py       ingest + check + triage + score in one command
```
