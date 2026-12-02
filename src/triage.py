"""Phase 7 — Triage. Decision logic in Python, rules in YAML.

L1: safe to auto-fix, and the fix is logged in dq_fixes.
L2: needs human investigation.
Escalate: hand to Data Science — suspected splits, repeating or
systematic problems (same ticker + same check 3+ times, per thresholds).
Run: python -m src.triage
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import connect_db, load_thresholds, logger  # noqa: E402

log = logger


def run_triage(con, cfg=None):
    cfg = cfg or load_thresholds()
    triage = cfg.get("triage", {})
    repeat_n = int(cfg.get("repeat_escalate_count", 3))
    # Start from the YAML mapping: check -> level.
    for level, checks in triage.items():
        for check in checks:
            con.execute(
                "UPDATE dq_issues SET level = ? WHERE check_name = ?", [level, check]
            )
    # Repeat rule: same ticker + same check, at least repeat_n times -> Escalate.
    repeats = con.execute(
        f"""SELECT ticker, check_name FROM dq_issues
            GROUP BY ticker, check_name HAVING COUNT(*) >= {repeat_n}"""
    ).fetchall()
    for ticker, check in repeats:
        con.execute(
            "UPDATE dq_issues SET level = 'Escalate' WHERE ticker = ? AND check_name = ?",
            [ticker, check],
        )
    # L1 auto-fix log: record what would be fixed, do not mutate raw prices.
    con.execute("DELETE FROM dq_fixes")
    l1_rows = con.execute(
        "SELECT ticker, date, check_name FROM dq_issues WHERE level = 'L1'"
    ).fetchall()
    for ticker, date, check in l1_rows:
        fix = {
            "missing_trading_days": "fill from secondary source if available, else mark as exchange data gap",
            "stale_data": "re-run ingestion for this ticker and check the source feed",
            "currency_exchange_mismatch": "correct the currency code in companies from the exchange reference",
        }.get(check, "auto-fix logged for review")
        con.execute(
            "INSERT INTO dq_fixes (ticker, date, check_name, fix) VALUES (?, ?, ?, ?)",
            [ticker, date, check, fix],
        )
    counts = con.execute(
        "SELECT level, COUNT(*) FROM dq_issues GROUP BY level"
    ).fetchall()
    log.info("Triage counts: %s", dict(counts))
    return dict(counts)


def main():
    con = connect_db()
    print(run_triage(con))


if __name__ == "__main__":
    main()
