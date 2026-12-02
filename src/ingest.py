"""Phase 2 — Ingestion. Download 5 years of prices with yfinance.

Rules from the brief: never edit raw data, make the script re-runnable
without duplicates (old rows for a ticker are deleted before its new
rows are inserted), log failures per ticker and keep going.
Run: python src/ingest.py --full        (all 500 tickers, 5 years)
     python src/ingest.py --limit 5     (first 5 tickers, for a quick test)
     python src/ingest.py --sample      (load the offline sample instead)
"""
import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import (  # noqa: E402
    DATA_DIR, PROJECT_ROOT, connect_db, load_tickers, logger, setup_logging,
)

setup_logging()
log = logging.getLogger("fdq.ingest")


def normalise(df, ticker, source="yfinance"):
    """Put a yfinance download into the standard prices shape."""
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    df = df.reset_index()
    date_col = "Date" if "Date" in df.columns else "index"
    df = df.rename(
        columns={
            date_col: "date",
            "Open": "open", "High": "high", "Low": "low",
            "Close": "close", "Adj Close": "adj_close", "Volume": "volume",
        }
    )
    # yfinance sometimes has no Adj Close column; fall back to Close.
    if "adj_close" not in df.columns:
        df["adj_close"] = df["close"]
    df["ticker"] = ticker
    df["source"] = source
    df["date"] = pd.to_datetime(df["date"]).dt.date
    cols = ["ticker", "date", "open", "high", "low", "close", "adj_close", "volume", "source"]
    return df[cols].dropna(subset=["close"])


def download_ticker(ticker, period="5y"):
    import yfinance as yf

    df = yf.Ticker(ticker).history(period=period, auto_adjust=False)
    return normalise(df, ticker)


def load_into_db(con, df):
    """Re-runnable load: delete this ticker+source first, then insert."""
    if df.empty:
        return 0
    ticker = str(df["ticker"].iloc[0])
    source = str(df["source"].iloc[0])
    con.execute("DELETE FROM prices WHERE ticker = ? AND source = ?", [ticker, source])
    con.register("df_new", df)
    con.execute("INSERT INTO prices SELECT * FROM df_new")
    con.unregister("df_new")
    return len(df)


def ingest_sample(con):
    """Offline path: load data/sample/prices_sample.parquet into prices."""
    sample = DATA_DIR / "sample" / "prices_sample.parquet"
    if not sample.exists():
        raise FileNotFoundError(
            f"{sample} not found. Run: python src/generate_sample_data.py"
        )
    df = pd.read_parquet(sample)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    total = 0
    for ticker, group in df.groupby("ticker"):
        total += load_into_db(con, group)
    log.info("Sample loaded: %s rows, %s tickers", total, df["ticker"].nunique())
    return total


def ingest_all(con, tickers_df, period="5y", limit=None):
    raw_dir = DATA_DIR / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    log_rows, ok, failed = [], 0, 0
    tickers = tickers_df if limit is None else tickers_df.head(limit)
    for _, row in tickers.iterrows():
        ticker = row["ticker"]
        try:
            df = download_ticker(ticker, period=period)
            if df.empty:
                raise ValueError("no rows returned")
            safe = ticker.replace(".", "_").replace("-", "_")
            df.to_parquet(raw_dir / f"{safe}.parquet", index=False)
            load_into_db(con, df)
            ok += 1
            log_rows.append({"ticker": ticker, "status": "ok", "rows": len(df), "error": ""})
            log.info("%s: %s rows", ticker, len(df))
        except Exception as exc:  # keep going, log the failure
            failed += 1
            log_rows.append({"ticker": ticker, "status": "failed", "rows": 0, "error": str(exc)})
            log.warning("%s failed: %s", ticker, exc)
    pd.DataFrame(log_rows).to_csv(DATA_DIR / "processed" / "ingest_log.csv", index=False)
    log.info("Ingestion done: %s ok, %s failed", ok, failed)
    return ok, failed


def load_companies(con):
    companies = load_tickers()
    con.execute("DELETE FROM companies")
    con.register("companies_df", companies)
    con.execute("INSERT INTO companies SELECT * FROM companies_df")
    con.unregister("companies_df")
    return len(companies)


def main():
    parser = argparse.ArgumentParser(description="Ingest prices into DuckDB")
    parser.add_argument("--full", action="store_true", help="download all 500 tickers, 5y")
    parser.add_argument("--sample", action="store_true", help="load offline sample data")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--period", default="5y")
    args = parser.parse_args()
    con = connect_db()
    load_companies(con)
    if args.sample:
        ingest_sample(con)
    elif args.full or args.limit:
        ingest_all(con, load_tickers(), period=args.period, limit=args.limit)
    else:
        parser.error("use --sample, --full, or --limit N")
    print(con.execute("SELECT COUNT(*) FROM prices").fetchone())


if __name__ == "__main__":
    main()
