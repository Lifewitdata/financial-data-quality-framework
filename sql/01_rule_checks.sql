-- Phase 4 — Rule-based checks (reference SQL; src/checks.py runs these).
-- Every check writes to dq_issues in the standard format.
-- Negative price
SELECT ticker, date, 'negative_price' AS check_name, 'Validity' AS dimension,
       'High' AS severity, 'negative price value' AS details
FROM prices WHERE open < 0 OR high < 0 OR low < 0 OR close < 0 OR adj_close < 0;
-- High < low
SELECT ticker, date, 'high_lt_low', 'Validity', 'High', 'high < low' FROM prices WHERE high < low;
-- Close outside high-low range
SELECT ticker, date, 'close_outside_high_low', 'Validity', 'High', 'close outside high-low'
FROM prices WHERE close < low OR close > high;
-- Duplicate (ticker, date)
SELECT ticker, date, 'duplicate_ticker_date', 'Uniqueness', 'Medium', 'count > 1'
FROM (SELECT ticker, date, COUNT(*) c FROM prices GROUP BY ticker, date HAVING COUNT(*) > 1);
-- Null values per column (one row per null cell)
SELECT ticker, date, 'null_values', 'Completeness', 'Medium', 'null column: open' FROM prices WHERE open IS NULL
UNION ALL SELECT ticker, date, 'null_values', 'Completeness', 'Medium', 'null column: close' FROM prices WHERE close IS NULL;
-- Stale data: latest date per ticker is more than stale_days behind the dataset latest date
SELECT ticker, MAX(date) AS date, 'stale_data', 'Timeliness', 'Medium', 'latest date too old'
FROM prices GROUP BY ticker
HAVING MAX(date) < (SELECT MAX(date) FROM prices) - INTERVAL 3 DAY;
-- Currency vs exchange mismatch (join to companies)
SELECT c.ticker, MAX(p.date) AS date, 'currency_exchange_mismatch', 'Consistency', 'Medium',
       'currency does not match exchange'
FROM companies c JOIN prices p ON p.ticker = c.ticker
GROUP BY c.ticker, c.currency, c.exchange
HAVING c.currency <> CASE c.exchange WHEN 'NYSE' THEN 'USD' WHEN 'NASDAQ' THEN 'USD'
  WHEN 'LSE' THEN 'GBP' WHEN 'NSE' THEN 'INR' WHEN 'TSE' THEN 'JPY' ELSE c.currency END;
