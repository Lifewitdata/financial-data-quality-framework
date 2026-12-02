"""Phase 11 — Daily pipeline in one command.

    python run_daily.py --sample    # offline sample (20 tickers, 2 years)
    python run_daily.py --full      # all 500 tickers, 5 years from yfinance
    python run_daily.py --limit 5   # first 5 tickers, quick live test

Steps: ingest -> rule checks -> anomaly detection -> reconciliation
(only when secondary data exists) -> triage -> scoring.
Prints the counts at the end so the run can be checked in one look.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.anomaly import run_anomaly  # noqa: E402
from src.checks import run_rule_checks  # noqa: E402
from src.common import connect_db, load_thresholds, logger  # noqa: E402
from src.ingest import ingest_all, ingest_sample, load_companies, load_tickers  # noqa: E402
from src.reconcile import load_secondary, run_reconciliation  # noqa: E402
from src.scoring import run_scoring  # noqa: E402
from src.triage import run_triage  # noqa: E402

log = logger


def main():
    parser = argparse.ArgumentParser(description="Run the daily DQ pipeline")
    parser.add_argument("--sample", action="store_true", help="offline sample mode")
    parser.add_argument("--full", action="store_true", help="all 500 tickers from yfinance")
    parser.add_argument("--limit", type=int, default=None, help="first N tickers from yfinance")
    parser.add_argument("--skip-ingest", action="store_true", help="use data already in DuckDB")
    parser.add_argument("--skip-reconcile", action="store_true", help="skip Stooq reconciliation")
    args = parser.parse_args()

    con = connect_db()
    cfg = load_thresholds()
    load_companies(con)

    if not args.skip_ingest:
        if args.sample:
            ingest_sample(con)
        elif args.full:
            ingest_all(con, load_tickers(), period="5y")
        elif args.limit:
            ingest_all(con, load_tickers(), period="5y", limit=args.limit)
        else:
            parser.error("use --sample, --full, or --limit N (or --skip-ingest)")

    rule_n = run_rule_checks(con, cfg)
    anomaly_n = run_anomaly(con, cfg)

    recon_n = 0
    if not args.skip_reconcile:
        date_min, date_max = con.execute("SELECT MIN(date), MAX(date) FROM prices").fetchone()
        tickers = [r[0] for r in con.execute("SELECT DISTINCT ticker FROM prices").fetchall()]
        if date_min and not args.sample:
            # Full mode only: Stooq download is slow, skip it in sample mode.
            load_secondary(con, tickers, date_min, date_max)
            recon_n = run_reconciliation(con, cfg)
        else:
            log.info("Sample mode: reconciliation skipped (no secondary data loaded)")

    triage_counts = run_triage(con, cfg)
    run_scoring(con, cfg)

    prices_n = con.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    issues_n = con.execute("SELECT COUNT(*) FROM dq_issues").fetchone()[0]
    scores_n = con.execute("SELECT COUNT(*) FROM dq_scores").fetchone()[0]
    avg_score = con.execute("SELECT AVG(score) FROM dq_scores").fetchone()[0]
    print("---- daily run done ----")
    print(f"prices rows: {prices_n:,}")
    print(f"rule issues: {rule_n}")
    print(f"anomaly issues: {anomaly_n}")
    print(f"recon issues: {recon_n}")
    print(f"total dq_issues: {issues_n}")
    print(f"dq_scores rows: {scores_n}")
    print(f"average quality score: {avg_score:.1f}" if avg_score is not None else "average quality score: n/a")
    print(f"triage: {triage_counts}")


if __name__ == "__main__":
    main()
