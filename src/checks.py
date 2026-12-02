"""Phase 4 — Rule-based checks, in SQL wherever the brief says SQL.

Every check writes to dq_issues in the standard format:
ticker, date, check_name, dimension, severity, details.
Heavy lifting is SQL; Python only builds the exchange calendar
(missing trading days) and passes the calendar dates to SQL.
Run: python -m src.checks
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import (  # noqa: E402
    EXCHANGE_CALENDAR, clear_issues, connect_db, insert_issues,
    load_thresholds, logger,
)

log = logger

RULE_CHECKS = [
    "negative_price", "high_lt_low", "close_outside_high_low",
    "duplicate_ticker_date", "null_values", "missing_trading_days",
    "stale_data", "currency_exchange_mismatch",
]

# (check_name, dimension, severity, SQL) — SQL returns ticker, date, details.
# The SQL uses only the columns it needs, never SELECT *.
RULE_SQL = {
    "negative_price": (
        "Validity", "High",
        """SELECT ticker, date,
                  'open=' || COALESCE(CAST(open AS VARCHAR), 'NULL')
                  || ' high=' || COALESCE(CAST(high AS VARCHAR), 'NULL')
                  || ' low=' || COALESCE(CAST(low AS VARCHAR), 'NULL')
                  || ' close=' || COALESCE(CAST(close AS VARCHAR), 'NULL') AS details
           FROM {t} WHERE open < 0 OR high < 0 OR low < 0 OR close < 0 OR adj_close < 0""",
    ),
    "high_lt_low": (
        "Validity", "High",
        """SELECT ticker, date,
                  'high=' || CAST(high AS VARCHAR) || ' low=' || CAST(low AS VARCHAR) AS details
           FROM {t} WHERE high < low""",
    ),
    "close_outside_high_low": (
        "Validity", "High",
        """SELECT ticker, date,
                  'close=' || CAST(close AS VARCHAR) || ' low=' || CAST(low AS VARCHAR)
                  || ' high=' || CAST(high AS VARCHAR) AS details
           FROM {t} WHERE close < low OR close > high""",
    ),
    "duplicate_ticker_date": (
        "Uniqueness", "Medium",
        """SELECT ticker, date, 'count=' || CAST(cnt AS VARCHAR) AS details
           FROM (SELECT ticker, date, COUNT(*) AS cnt FROM {t}
                 GROUP BY ticker, date HAVING COUNT(*) > 1)""",
    ),
    "null_values": (
        "Completeness", "Medium",
        """SELECT ticker, date, 'null column: ' || col AS details FROM (
            SELECT ticker, date, 'open' AS col FROM {t} WHERE open IS NULL
            UNION ALL SELECT ticker, date, 'high' FROM {t} WHERE high IS NULL
            UNION ALL SELECT ticker, date, 'low' FROM {t} WHERE low IS NULL
            UNION ALL SELECT ticker, date, 'close' FROM {t} WHERE close IS NULL
            UNION ALL SELECT ticker, date, 'adj_close' FROM {t} WHERE adj_close IS NULL
            UNION ALL SELECT ticker, date, 'volume' FROM {t} WHERE volume IS NULL
        )""",
    ),
    "stale_data": (
        "Timeliness", "Medium",
        """SELECT ticker, max_date AS date,
                  'latest date=' || CAST(max_date AS VARCHAR)
                  || ', dataset latest=' || CAST(ref_date AS VARCHAR) AS details
           FROM (SELECT ticker, MAX(date) AS max_date,
                        (SELECT MAX(date) FROM {t}) AS ref_date FROM {t} GROUP BY ticker)
           WHERE max_date < ref_date - INTERVAL {stale} DAY""",
    ),
}


def run_sql_rule_checks(con, cfg, prices_table="prices"):
    """Run the pure-SQL rule checks and insert their issues."""
    stale = int(cfg["stale_days"])
    total = 0
    for name, (dimension, severity, sql) in RULE_SQL.items():
        query = sql.format(t=prices_table, stale=stale)
        rows = con.execute(query).fetchall()
        issues = [
            {"ticker": r[0], "date": r[1], "check_name": name,
             "dimension": dimension, "severity": severity, "details": r[2]}
            for r in rows
        ]
        total += insert_issues(con, issues)
        log.info("%s: %s issues", name, len(issues))
    return total


def run_missing_trading_days(con, cfg, prices_table="prices"):
    """Python builds the real exchange calendar, SQL LEFT JOIN finds gaps.

    Holidays are real trading holidays, so they are never flagged.
    A missing day is a day the exchange was open but we have no price.
    """
    import pandas_market_calendars as mcal

    total = 0
    companies = con.execute("SELECT ticker, exchange FROM companies").fetchall()
    date_min, date_max = con.execute(
        f"SELECT MIN(date), MAX(date) FROM {prices_table}"
    ).fetchone()
    if date_min is None:
        return 0
    for ticker, exchange in companies:
        cal_name = EXCHANGE_CALENDAR.get(exchange, "XNYS")
        try:
            cal = mcal.get_calendar(cal_name)
            valid = cal.valid_days(start_date=str(date_min), end_date=str(date_max))
        except Exception:
            valid = pd.bdate_range(date_min, date_max)
        if len(valid) == 0:
            continue
        # Only tickers actually present in prices get a missing-days check.
        present = con.execute(
            f"SELECT COUNT(*) FROM {prices_table} WHERE ticker = ?", [ticker]
        ).fetchone()[0]
        if present == 0:
            continue
        # Calendar into a temp table, then SQL LEFT JOIN finds the gaps.
        valid_dates = [pd.to_datetime(d).date() for d in valid]
        con.execute("CREATE OR REPLACE TEMP TABLE cal_dates (date DATE)")
        con.executemany(
            "INSERT INTO cal_dates VALUES (?)", [(d,) for d in valid_dates]
        )
        missing = con.execute(
            f"""SELECT c.date FROM cal_dates c
                LEFT JOIN {prices_table} p
                  ON p.ticker = ? AND p.date = c.date
                WHERE p.date IS NULL""",
            [ticker],
        ).fetchall()
        issues = [
            {"ticker": ticker, "date": m[0], "check_name": "missing_trading_days",
             "dimension": "Completeness", "severity": "Medium",
             "details": f"exchange {exchange} was open, no price row"}
            for m in missing
        ]
        total += insert_issues(con, issues)
    log.info("missing_trading_days: %s issues", total)
    return total


def run_currency_mismatch(con, cfg, prices_table="prices"):
    """SQL join to companies: currency must match the exchange's currency."""
    expected = cfg.get("expected_currency", {})
    cases = " ".join(
        f"WHEN '{ex}' THEN '{cur}'" for ex, cur in expected.items()
    )
    if not cases:
        return 0
    rows = con.execute(
        f"""SELECT c.ticker, MAX(p.date) AS date,
                   'currency=' || c.currency || ' expected=' ||
                   (CASE c.exchange {cases} ELSE c.currency END) AS details
            FROM companies c JOIN {prices_table} p ON p.ticker = c.ticker
            WHERE c.currency <> (CASE c.exchange {cases} ELSE c.currency END)
            GROUP BY c.ticker, c.currency, c.exchange"""
    ).fetchall()
    issues = [
        {"ticker": r[0], "date": r[1], "check_name": "currency_exchange_mismatch",
         "dimension": "Consistency", "severity": "Medium", "details": r[2]}
        for r in rows
    ]
    total = insert_issues(con, issues)
    log.info("currency_exchange_mismatch: %s issues", total)
    return total


def run_rule_checks(con, cfg=None, prices_table="prices"):
    cfg = cfg or load_thresholds()
    clear_issues(con, RULE_CHECKS)
    total = run_sql_rule_checks(con, cfg, prices_table)
    total += run_missing_trading_days(con, cfg, prices_table)
    total += run_currency_mismatch(con, cfg, prices_table)
    log.info("Rule checks total: %s issues", total)
    return total


def main():
    con = connect_db()
    print(f"rule issues: {run_rule_checks(con)}")


if __name__ == "__main__":
    main()
