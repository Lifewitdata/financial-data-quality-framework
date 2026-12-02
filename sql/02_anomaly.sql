-- Phase 5 — Anomaly detection (reference SQL; src/anomaly.py runs these).
-- Daily return spike: rolling z-score, 60-row window (59 PRECEDING + current row).
WITH rets AS (
    SELECT ticker, date, close,
           close / LAG(close) OVER (PARTITION BY ticker ORDER BY date) - 1 AS daily_return
    FROM prices
),
rolling AS (
    SELECT ticker, date, daily_return,
           AVG(daily_return) OVER (PARTITION BY ticker ORDER BY date ROWS 59 PRECEDING) AS roll_avg,
           STDDEV(daily_return) OVER (PARTITION BY ticker ORDER BY date ROWS 59 PRECEDING) AS roll_std
    FROM rets WHERE daily_return IS NOT NULL
)
SELECT ticker, date, 'daily_return_spike' AS check_name, 'Accuracy' AS dimension,
       'Medium' AS severity, 'rolling z-score above threshold' AS details
FROM rolling
WHERE roll_std > 0 AND ABS((daily_return - roll_avg) / roll_std) > 3.0;
-- Volume spike: IQR method.
WITH stats AS (
    SELECT ticker, quantile_cont(volume, 0.25) AS q1, quantile_cont(volume, 0.75) AS q3
    FROM prices GROUP BY ticker
)
SELECT p.ticker, p.date, 'volume_spike_iqr', 'Accuracy', 'Medium', 'volume above Q3 + 1.5*IQR'
FROM prices p JOIN stats s ON s.ticker = p.ticker
WHERE p.volume > s.q3 + 1.5 * (s.q3 - s.q1);
-- Suspected unadjusted split: close falls ~50/66/75% but adj_close does not.
SELECT ticker, date, 'suspected_unadjusted_split', 'Accuracy', 'High',
       'close fell like a split, adj_close did not'
FROM (
    SELECT ticker, date,
           close / LAG(close) OVER (PARTITION BY ticker ORDER BY date) - 1 AS close_ret,
           adj_close / LAG(adj_close) OVER (PARTITION BY ticker ORDER BY date) - 1 AS adj_ret
    FROM prices
)
WHERE (close_ret BETWEEN -0.55 AND -0.45 OR close_ret BETWEEN -0.71 AND -0.61
       OR close_ret BETWEEN -0.80 AND -0.70)
  AND ABS(adj_ret) < 0.10;
