# Rules catalog

Every check this framework builds, written down before any code was written.
Columns: Rule | Dimension | Severity | Level (L1 / L2 / Escalate) | Logic.

The six data quality dimensions used here are the standard ones:
Accuracy, Completeness, Consistency, Timeliness, Validity, Uniqueness.

Severity: High means the number cannot be trusted as it is. Medium means
it needs a look before it is used. Low means it is a small blemish.

Level: L1 is safe to auto-fix and the fix is logged. L2 needs a human
to look at it. Escalate goes to Data Science.

| Rule | Dimension | Severity | Level | Logic |
|---|---|---|---|---|
| negative_price | Validity | High | Escalate | Any of open, high, low, close, adj_close < 0. A price can never be negative, so this is bad data, not a market move. |
| high_lt_low | Validity | High | Escalate | high < low on the same day. High is the highest price of the day by definition, so this cannot happen in clean data. |
| close_outside_high_low | Validity | High | Escalate | close < low or close > high. The close is one of the day's prices, so it must sit inside the high-low range. |
| duplicate_ticker_date | Uniqueness | Medium | L2 | More than one row for the same (ticker, date). Group by ticker and date, keep groups with COUNT(*) > 1. |
| null_values | Completeness | Medium | L2 | Any of open, high, low, close, adj_close, volume is NULL. One issue per null cell, naming the column. |
| missing_trading_days | Completeness | Medium | L1 | The exchange was open (real trading calendar from pandas_market_calendars, holidays included) but there is no price row for that ticker and date. Found with a SQL LEFT JOIN from the calendar to prices. |
| stale_data | Timeliness | Medium | L1 | MAX(date) for a ticker is more than stale_days (3, in thresholds.yaml) behind the latest date in the whole dataset. The feed for that ticker has stopped. |
| currency_exchange_mismatch | Consistency | Medium | L1 | The currency in companies does not match the currency expected for that exchange (NYSE/NASDAQ = USD, LSE = GBP, NSE = INR, TSE = JPY, Xetra / Euronext Paris / Euronext Amsterdam / Borsa Italiana = EUR, SIX = CHF). SQL join to companies. |
| daily_return_spike | Accuracy | Medium | L2 | Daily return's rolling z-score is above return_zscore (3.0). Rolling mean and standard deviation use LAG and AVG / STDDEV OVER (PARTITION BY ticker ORDER BY date ROWS 59 PRECEDING). Days when most stocks moved the same way are market events, not bad data, and are not flagged. |
| volume_spike_iqr | Accuracy | Medium | L2 | Volume is above Q3 + volume_iqr_multiplier (1.5) * IQR for that ticker. IQR is the middle 50% of that ticker's own volume, so a busy ticker is not flagged just for being busy. |
| return_spike_mad | Accuracy | Medium | L2 | Robust z-score with median and MAD in Python (numpy): 0.6745 * (return - median) / MAD, above mad_multiplier (5.0). Returns have fat tails, so plain z-scores over-flag; MAD is the check trusted when the two disagree. |
| suspected_unadjusted_split | Accuracy | High | Escalate | Close falls near -50%, -66% or -75% (within split_tolerance_pct, 5 points) while adj_close does not fall the same way (less than split_adj_max_pct, 10%). A real split moves both close and adj_close. If only close falls, the split was not applied to the price. |
| recon_price_diff | Consistency | High | L2 | Primary close (yfinance) and secondary close (Stooq) for the same (ticker, date) differ by more than recon_tolerance_pct (0.5%). SQL join on (ticker, date). |

## Output format

Every check writes to dq_issues in the same format, so the dashboard never
has to guess:

ticker, date, check_name, dimension, severity, details

Level is filled in later by triage (src/triage.py), from the rules in
config/thresholds.yaml.
