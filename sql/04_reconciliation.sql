-- Phase 6 — Reconciliation (reference SQL; src/reconcile.py runs this).
-- Tolerance is in config/thresholds.yaml (recon_tolerance_pct = 0.5%).
SELECT p.ticker, p.date, 'recon_price_diff' AS check_name, 'Consistency' AS dimension,
       'High' AS severity, 'primary vs secondary close differs above tolerance' AS details
FROM prices p JOIN prices_secondary s
  ON s.ticker = p.ticker AND s.date = p.date
WHERE ABS(p.close - s.close_secondary) / NULLIF(p.close, 0) * 100 > 0.5;
-- Match rate by country.
SELECT c.country, COUNT(*) AS total_rows,
       SUM(CASE WHEN ABS(p.close - s.close_secondary) / NULLIF(p.close, 0) * 100 <= 0.5 THEN 1 ELSE 0 END) AS matched_rows,
       100.0 * SUM(CASE WHEN ABS(p.close - s.close_secondary) / NULLIF(p.close, 0) * 100 <= 0.5 THEN 1 ELSE 0 END) / COUNT(*) AS match_rate_pct
FROM prices p JOIN prices_secondary s ON s.ticker = p.ticker AND s.date = p.date
LEFT JOIN companies c ON c.ticker = p.ticker
GROUP BY c.country;
