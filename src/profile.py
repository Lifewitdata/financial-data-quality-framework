"""Phase 3 — Profiling. SQL first, pandas only for quick plots/summaries.

Answers: rows per ticker, date ranges, null counts, min/max prices,
obvious problems. Run after ingestion:
    python src/profile.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import DATA_DIR, connect_db, logger  # noqa: E402

log = logger


def profile(con, prices_table="prices"):
    out = {}
    out["total_rows"] = con.execute(f"SELECT COUNT(*) FROM {prices_table}").fetchone()[0]
    out["tickers"] = con.execute(f"SELECT COUNT(DISTINCT ticker) FROM {prices_table}").fetchone()[0]
    out["date_min"], out["date_max"] = con.execute(
        f"SELECT MIN(date), MAX(date) FROM {prices_table}"
    ).fetchone()
    out["rows_per_ticker"] = con.execute(
        f"""SELECT ticker, COUNT(*) AS rows, MIN(date) AS first_date,
                   MAX(date) AS last_date FROM {prices_table}
            GROUP BY ticker ORDER BY rows"""
    ).fetchdf()
    out["nulls"] = con.execute(
        f"""SELECT SUM(CASE WHEN open IS NULL THEN 1 ELSE 0 END) AS null_open,
                   SUM(CASE WHEN high IS NULL THEN 1 ELSE 0 END) AS null_high,
                   SUM(CASE WHEN low IS NULL THEN 1 ELSE 0 END) AS null_low,
                   SUM(CASE WHEN close IS NULL THEN 1 ELSE 0 END) AS null_close,
                   SUM(CASE WHEN adj_close IS NULL THEN 1 ELSE 0 END) AS null_adj_close,
                   SUM(CASE WHEN volume IS NULL THEN 1 ELSE 0 END) AS null_volume
            FROM {prices_table}"""
    ).fetchdf()
    out["min_max"] = con.execute(
        f"""SELECT MIN(close) AS min_close, MAX(close) AS max_close,
                   MIN(volume) AS min_volume, MAX(volume) AS max_volume
            FROM {prices_table}"""
    ).fetchdf()
    out["duplicates"] = con.execute(
        f"""SELECT COUNT(*) FROM (
                SELECT ticker, date, COUNT(*) c FROM {prices_table}
                GROUP BY ticker, date HAVING COUNT(*) > 1)"""
    ).fetchone()[0]
    return out


def main():
    con = connect_db()
    result = profile(con)
    print(f"total rows: {result['total_rows']:,}")
    print(f"tickers: {result['tickers']}")
    print(f"date range: {result['date_min']} to {result['date_max']}")
    print(f"duplicate (ticker, date) groups: {result['duplicates']}")
    print("nulls:")
    print(result["nulls"].to_string(index=False))
    print("min / max:")
    print(result["min_max"].to_string(index=False))
    print("rows per ticker (smallest 5):")
    print(result["rows_per_ticker"].head().to_string(index=False))
    print("rows per ticker (largest 5):")
    print(result["rows_per_ticker"].tail().to_string(index=False))
    result["rows_per_ticker"].to_csv(DATA_DIR / "processed" / "profile_summary.csv", index=False)


if __name__ == "__main__":
    main()
