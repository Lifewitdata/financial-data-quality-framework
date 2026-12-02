"""Phase 6 — Reconciliation. Primary (yfinance) vs secondary (Stooq).

SQL join on (ticker, date). Flag differences above the tolerance in
thresholds.yaml. Report match rate by ticker, by exchange, by country.
Stooq is fetched with pandas_datareader first, then plain requests to
the Stooq CSV endpoint as a fallback. If Stooq is unavailable the
function logs a warning and returns 0 rows instead of crashing the
daily run — a missing second source is reported, not hidden.
Run: python -m src.reconcile
"""
import io
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import (  # noqa: E402
    DATA_DIR, clear_issues, connect_db, insert_issues, load_thresholds, logger,
)

log = logger


def stooq_symbol(ticker):
    """Stooq uses lower-case symbols without the Yahoo suffix style."""
    return ticker.lower().replace(".ns", "").replace(".t", "")


def fetch_stooq(ticker, start, end):
    """Return a DataFrame with date and close_secondary, or empty on failure."""
    symbol = stooq_symbol(ticker)
    # Try pandas_datareader first.
    try:
        from pandas_datareader import data as web

        df = web.DataReader(symbol, "stooq", start, end)
        df = df.reset_index().rename(columns={"Date": "date", "Close": "close_secondary"})
        df["ticker"] = ticker
        return df[["ticker", "date", "close_secondary"]]
    except Exception as exc:
        log.debug("pandas_datareader Stooq failed for %s: %s", ticker, exc)
    # Fallback: plain Stooq CSV download.
    try:
        import requests

        url = f"https://stooq.com/q/d/l/?s={symbol}&i=d"
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text))
        if "Close" not in df.columns or df.empty:
            return pd.DataFrame()
        df = df.rename(columns={"Date": "date", "Close": "close_secondary"})
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df["ticker"] = ticker
        df = df[(pd.to_datetime(df["date"]) >= pd.to_datetime(start)) &
                (pd.to_datetime(df["date"]) <= pd.to_datetime(end))]
        return df[["ticker", "date", "close_secondary"]]
    except Exception as exc:
        log.warning("Stooq unavailable for %s: %s", ticker, exc)
        return pd.DataFrame()


def load_secondary(con, tickers, start, end, limit=None):
    """Fetch Stooq for each ticker and load prices_secondary (re-runnable)."""
    con.execute("DELETE FROM prices_secondary")
    total = 0
    tickers = tickers if limit is None else tickers[:limit]
    for ticker in tickers:
        df = fetch_stooq(ticker, start, end)
        if df.empty:
            continue
        df["source"] = "stooq"
        con.register("sec_df", df)
        con.execute("INSERT INTO prices_secondary SELECT ticker, date, close_secondary, source FROM sec_df")
        con.unregister("sec_df")
        total += len(df)
    log.info("Secondary rows loaded: %s", total)
    return total


def run_reconciliation(con, cfg=None, prices_table="prices"):
    """SQL join, flag breaks, write match-rate summary. Returns issue count."""
    cfg = cfg or load_thresholds()
    tol = float(cfg["recon_tolerance_pct"])
    clear_issues(con, ["recon_price_diff"])
    rows = con.execute(
        f"""
        SELECT p.ticker, p.date,
               'primary=' || CAST(p.close AS VARCHAR)
               || ' secondary=' || CAST(s.close_secondary AS VARCHAR)
               || ' diff=' || CAST(ROUND(
                   ABS(p.close - s.close_secondary) / NULLIF(p.close, 0) * 100, 2)
                   AS VARCHAR) || '%' AS details
        FROM {prices_table} p JOIN prices_secondary s
          ON s.ticker = p.ticker AND s.date = p.date
        WHERE ABS(p.close - s.close_secondary) / NULLIF(p.close, 0) * 100 > {tol}
        """
    ).fetchall()
    issues = [
        {"ticker": r[0], "date": r[1], "check_name": "recon_price_diff",
         "dimension": "Consistency", "severity": "High", "details": r[2]}
        for r in rows
    ]
    total = insert_issues(con, issues)
    # Match-rate summary by ticker, by exchange, by country.
    con.execute("DELETE FROM recon_summary")
    for group_type, group_col in [
        ("ticker", "p.ticker"), ("exchange", "c.exchange"), ("country", "c.country"),
    ]:
        summary = con.execute(
            f"""
            SELECT {group_col} AS group_value,
                   COUNT(*) AS total_rows,
                   SUM(CASE WHEN ABS(p.close - s.close_secondary)
                       / NULLIF(p.close, 0) * 100 <= {tol} THEN 1 ELSE 0 END)
                       AS matched_rows
            FROM {prices_table} p JOIN prices_secondary s
              ON s.ticker = p.ticker AND s.date = p.date
            LEFT JOIN companies c ON c.ticker = p.ticker
            GROUP BY {group_col}
            """
        ).fetchall()
        for value, tot, matched in summary:
            rate = (100.0 * matched / tot) if tot else 0.0
            con.execute(
                "INSERT INTO recon_summary VALUES (?, ?, ?, ?, ?)",
                [group_type, str(value), int(tot), int(matched), float(rate)],
            )
    con.execute(
        "SELECT * FROM recon_summary ORDER BY group_type, group_value"
    ).fetchdf().to_csv(DATA_DIR / "processed" / "recon_summary.csv", index=False)
    log.info("recon_price_diff: %s issues", total)
    return total


def main():
    con = connect_db()
    cfg = load_thresholds()
    date_min, date_max = con.execute("SELECT MIN(date), MAX(date) FROM prices").fetchone()
    tickers = [r[0] for r in con.execute("SELECT DISTINCT ticker FROM prices").fetchall()]
    if date_min:
        load_secondary(con, tickers, date_min, date_max)
    print(f"recon issues: {run_reconciliation(con, cfg)}")


if __name__ == "__main__":
    main()
