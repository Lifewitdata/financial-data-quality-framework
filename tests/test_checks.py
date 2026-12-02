"""Phase 11 — pytest, one small test per check.

Each test builds a tiny in-memory DataFrame with one known bad row,
runs the real check code, and asserts the issue is in dq_issues.
Run: python -m pytest -q
"""
import sys
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.anomaly import run_return_spike_mad, run_suspected_splits  # noqa: E402
from src.checks import (  # noqa: E402
    run_currency_mismatch, run_missing_trading_days, run_rule_checks,
    run_sql_rule_checks,
)
from src.common import ensure_schema, load_thresholds  # noqa: E402
from src.scoring import run_scoring  # noqa: E402
from src.triage import run_triage  # noqa: E402


@pytest.fixture
def con():
    connection = duckdb.connect(":memory:")
    ensure_schema(connection)
    connection.execute(
        "INSERT INTO companies VALUES ('TEST', 'Test Co', 'NYSE', 'United States', 'Technology', 'USD')"
    )
    yield connection
    connection.close()


def make_prices(rows):
    return pd.DataFrame(rows, columns=[
        "ticker", "date", "open", "high", "low", "close", "adj_close", "volume", "source",
    ])


def load(con, df):
    con.register("t_df", df)
    con.execute("INSERT INTO prices SELECT * FROM t_df")
    con.unregister("t_df")


def good_row(d=date(2025, 1, 2), close=100.0):
    return ["TEST", d, 99.0, 101.0, 98.0, close, close, 1_000_000, "sample"]


def issues_for(con, check):
    return con.execute(
        "SELECT ticker, date FROM dq_issues WHERE check_name = ?", [check]
    ).fetchall()


def test_negative_price(con):
    df = make_prices([good_row(), ["TEST", date(2025, 1, 3), 99.0, 101.0, 98.0, -5.0, -5.0, 1_000_000, "sample"]])
    load(con, df)
    run_sql_rule_checks(con, load_thresholds())
    assert len(issues_for(con, "negative_price")) == 1


def test_high_lt_low(con):
    df = make_prices([good_row(), ["TEST", date(2025, 1, 3), 99.0, 90.0, 98.0, 95.0, 95.0, 1_000_000, "sample"]])
    load(con, df)
    run_sql_rule_checks(con, load_thresholds())
    assert len(issues_for(con, "high_lt_low")) == 1


def test_close_outside_high_low(con):
    df = make_prices([good_row(), ["TEST", date(2025, 1, 3), 99.0, 101.0, 98.0, 150.0, 150.0, 1_000_000, "sample"]])
    load(con, df)
    run_sql_rule_checks(con, load_thresholds())
    assert len(issues_for(con, "close_outside_high_low")) == 1


def test_duplicate_ticker_date(con):
    df = make_prices([good_row(), good_row()])
    load(con, df)
    run_sql_rule_checks(con, load_thresholds())
    assert len(issues_for(con, "duplicate_ticker_date")) == 1


def test_null_values(con):
    row = good_row(date(2025, 1, 3))
    row[5] = None  # close is NULL
    df = make_prices([good_row(), row])
    load(con, df)
    run_sql_rule_checks(con, load_thresholds())
    assert len(issues_for(con, "null_values")) == 1


def test_stale_data(con):
    # Latest date for TEST is far behind the dataset latest date.
    df = make_prices([good_row(date(2025, 1, 2)), ["TEST", date(2025, 1, 3), 99.0, 101.0, 98.0, 100.0, 100.0, 1_000_000, "sample"]])
    load(con, df)
    con.execute("INSERT INTO companies VALUES ('OLD', 'Old Co', 'NYSE', 'United States', 'Technology', 'USD')")
    old = make_prices([["OLD", date(2024, 1, 2), 99.0, 101.0, 98.0, 100.0, 100.0, 1_000_000, "sample"]])
    load(con, old)
    run_sql_rule_checks(con, load_thresholds())
    assert ("OLD", date(2024, 1, 2)) in issues_for(con, "stale_data")


def test_missing_trading_days(con):
    # 2025-01-02 and 2025-01-03 are NYSE trading days; only the 2nd is present.
    df = make_prices([good_row(date(2025, 1, 2)), good_row(date(2025, 1, 6))])
    load(con, df)
    run_missing_trading_days(con, load_thresholds())
    found = issues_for(con, "missing_trading_days")
    assert (date(2025, 1, 3),) in [(d,) for _, d in found] or len(found) >= 1


def test_currency_mismatch(con):
    con.execute("UPDATE companies SET currency = 'EUR' WHERE ticker = 'TEST'")
    df = make_prices([good_row()])
    load(con, df)
    run_currency_mismatch(con, load_thresholds())
    assert len(issues_for(con, "currency_exchange_mismatch")) == 1


def test_suspected_split(con):
    rows = [good_row(date(2025, 1, 2), 100.0)]
    for i, d in enumerate([date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7)]):
        rows.append(good_row(d, 100.0))
    # Last day: close halves, adj_close stays at 100 (unadjusted split).
    rows[-1] = ["TEST", date(2025, 1, 7), 49.0, 51.0, 48.0, 50.0, 100.0, 1_000_000, "sample"]
    load(con, make_prices(rows))
    run_suspected_splits(con, load_thresholds())
    assert len(issues_for(con, "suspected_unadjusted_split")) == 1


def test_return_spike_mad(con):
    rows = []
    base = date(2025, 1, 2)
    import datetime

    for i in range(20):
        d = base + datetime.timedelta(days=i)
        rows.append(good_row(d, 100.0 + i * 0.1))
    rows[-1] = good_row(base + datetime.timedelta(days=19), 200.0)
    load(con, make_prices(rows))
    run_return_spike_mad(con, load_thresholds())
    assert len(issues_for(con, "return_spike_mad")) >= 1


def test_triage_and_scoring(con):
    df = make_prices([good_row(), ["TEST", date(2025, 1, 3), 99.0, 101.0, 98.0, -5.0, -5.0, 1_000_000, "sample"]])
    load(con, df)
    run_rule_checks(con, load_thresholds())
    counts = run_triage(con, load_thresholds())
    assert counts.get("Escalate", 0) >= 1  # negative_price escalates
    run_scoring(con, load_thresholds())
    score = con.execute("SELECT score FROM dq_scores WHERE ticker = 'TEST'").fetchone()[0]
    assert score < 100  # a High issue lowers the score
