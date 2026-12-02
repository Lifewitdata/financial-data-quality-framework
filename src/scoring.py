"""Phase 8 — Scoring. 0-100 quality score per company, SQL aggregation.

Formula (documented in docs/scoring.md):
    score = 100 - (high_weight * high_count
                   + medium_weight * medium_count
                   + low_weight * low_count)
    floored at 0, capped at 100.
Weights come from thresholds.yaml, not from code.
Run: python -m src.scoring
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import connect_db, load_thresholds, logger  # noqa: E402

log = logger


def run_scoring(con, cfg=None):
    cfg = cfg or load_thresholds()
    weights = cfg["scoring_weights"]
    high_w, med_w, low_w = int(weights["high"]), int(weights["medium"]), int(weights["low"])
    con.execute("DELETE FROM dq_scores")
    con.execute(
        f"""
        INSERT INTO dq_scores
        SELECT c.ticker,
               GREATEST(0, LEAST(100, 100 - (
                   {high_w} * COALESCE(SUM(CASE WHEN i.severity = 'High' THEN 1 ELSE 0 END), 0)
                 + {med_w} * COALESCE(SUM(CASE WHEN i.severity = 'Medium' THEN 1 ELSE 0 END), 0)
                 + {low_w} * COALESCE(SUM(CASE WHEN i.severity = 'Low' THEN 1 ELSE 0 END), 0)
               ))) AS score,
               COALESCE(SUM(CASE WHEN i.severity = 'High' THEN 1 ELSE 0 END), 0) AS high_count,
               COALESCE(SUM(CASE WHEN i.severity = 'Medium' THEN 1 ELSE 0 END), 0) AS medium_count,
               COALESCE(SUM(CASE WHEN i.severity = 'Low' THEN 1 ELSE 0 END), 0) AS low_count,
               COUNT(i.ticker) AS total_issues,
               c.country, c.sector,
               (SELECT MAX(date) FROM prices) AS as_of_date
        FROM companies c
        LEFT JOIN dq_issues i ON i.ticker = c.ticker
        WHERE c.ticker IN (SELECT DISTINCT ticker FROM prices)
        GROUP BY c.ticker, c.country, c.sector
        """
    )
    rows = con.execute("SELECT COUNT(*), AVG(score), MIN(score) FROM dq_scores").fetchone()
    log.info("Scores: %s tickers, avg %.1f, min %.1f", rows[0], rows[1] or 0, rows[2] or 0)
    return rows


def rollups(con):
    """Average score by country and by sector, for the dashboard Region view."""
    by_country = con.execute(
        "SELECT country, AVG(score) AS avg_score, COUNT(*) AS tickers FROM dq_scores GROUP BY country ORDER BY avg_score"
    ).fetchdf()
    by_sector = con.execute(
        "SELECT sector, AVG(score) AS avg_score, COUNT(*) AS tickers FROM dq_scores GROUP BY sector ORDER BY avg_score"
    ).fetchdf()
    return by_country, by_sector


def main():
    con = connect_db()
    print(run_scoring(con))
    by_country, by_sector = rollups(con)
    print(by_country.to_string(index=False))
    print(by_sector.to_string(index=False))


if __name__ == "__main__":
    main()
