-- Phase 8 — Scoring (reference SQL; src/scoring.py runs this).
-- score = 100 - (10 * high + 5 * medium + 2 * low), floored at 0, capped at 100.
-- Weights are in config/thresholds.yaml (scoring_weights).
INSERT INTO dq_scores
SELECT c.ticker,
       GREATEST(0, LEAST(100, 100 - (
           10 * COALESCE(SUM(CASE WHEN i.severity = 'High' THEN 1 ELSE 0 END), 0)
         + 5 * COALESCE(SUM(CASE WHEN i.severity = 'Medium' THEN 1 ELSE 0 END), 0)
         + 2 * COALESCE(SUM(CASE WHEN i.severity = 'Low' THEN 1 ELSE 0 END), 0)
       ))) AS score,
       COALESCE(SUM(CASE WHEN i.severity = 'High' THEN 1 ELSE 0 END), 0) AS high_count,
       COALESCE(SUM(CASE WHEN i.severity = 'Medium' THEN 1 ELSE 0 END), 0) AS medium_count,
       COALESCE(SUM(CASE WHEN i.severity = 'Low' THEN 1 ELSE 0 END), 0) AS low_count,
       COUNT(i.ticker) AS total_issues,
       c.country, c.sector, (SELECT MAX(date) FROM prices) AS as_of_date
FROM companies c
LEFT JOIN dq_issues i ON i.ticker = c.ticker
WHERE c.ticker IN (SELECT DISTINCT ticker FROM prices)
GROUP BY c.ticker, c.country, c.sector;
-- Rollups for the dashboard Region view.
SELECT country, AVG(score) AS avg_score, COUNT(*) AS tickers FROM dq_scores GROUP BY country ORDER BY avg_score;
SELECT sector, AVG(score) AS avg_score, COUNT(*) AS tickers FROM dq_scores GROUP BY sector ORDER BY avg_score;
