# Runbook — what to do for each issue type

Open the dashboard Issue explorer, filter by check_name, and work
through the list. Fix the data, not just the flag: every fix is logged
in dq_fixes.

## negative_price — Escalate

A price is below zero. This is never real. Check the raw Parquet file
for that ticker and date first. If the raw file is also negative, the
source sent bad data: raise it with the data provider and exclude the
row from client data until it is corrected. If the raw file is fine,
the bug is in ingestion — check the download and load code.

## high_lt_low — Escalate

High is below low for the same day. Same as above: check raw first,
then ingestion. Do not "fix" it by swapping the two values unless the
raw file proves they were swapped.

## close_outside_high_low — Escalate

Close is outside the high-low range. Check raw, then ingestion.
If only one column is wrong, correct that column from the secondary
source and log the fix.

## duplicate_ticker_date — L2

More than one row for the same ticker and date. Look at the duplicate
rows: if they are identical, keep one and delete the rest. If they
differ, keep the row that matches the secondary source, or the latest
one if the source cannot decide. Then find why the duplicate happened
— usually a re-run that did not delete old rows first.

## null_values — L2

A price or volume cell is empty. Check whether the source had the
value: if yes, re-download that ticker and date. If the source is also
empty, leave it null and note it — do not fill a price with a guess.
A null close means that day cannot be used for returns.

## missing_trading_days — L1

The exchange was open but there is no price row. First check the
exchange calendar: if it was actually a holiday, the calendar is
wrong and the calendar needs fixing, not the data. Otherwise re-run
ingestion for that ticker. If the secondary source has the day, fill
from there and log the fix in dq_fixes.

## stale_data — L1

A ticker's latest date is days behind the rest. Re-run ingestion for
that ticker. If it still does not update, check whether the ticker was
delisted, renamed, or suspended — a delisted ticker is not a data
error, it needs to be removed from the active list.

## currency_exchange_mismatch — L1

The currency in companies does not match the exchange. Correct the
currency code in config/tickers.csv from the exchange reference and
reload companies. This is a reference-data fix, not a price fix.

## daily_return_spike / return_spike_mad — L2

A one-day return is far from that ticker's usual range. Check the
news for that day: an earnings surprise or a real market move explains
a spike. Check adj_close too: if adj_close shows the same move, it
was real. If close moved but adj_close did not, treat it as a
suspected split (see below). If neither explains it, check the raw
file — a misplaced decimal point is the usual cause.

## volume_spike_iqr — L2

Volume is far above that ticker's usual range. Same as a return spike:
check news and earnings first. High volume on a real news day is
normal. High volume with no news and no price move is worth a closer
look at the raw file.

## suspected_unadjusted_split — Escalate

Close fell about 50%, 66% or 75% in a day but adj_close did not.
This is almost always a split that was not applied to the price.
Confirm the split from the company's corporate actions, then apply
the split adjustment to the prices before that date and re-run the
checks. Do not just delete the row — the history before the split
would still be wrong.

## recon_price_diff — L2

yfinance and Stooq disagree by more than 0.5% for the same ticker
and date. Check both raw values. If one source is consistently off
for a whole exchange or country, that is a systematic problem — say
so in the report, and escalate it. Single-day breaks are usually a
late correction in one source: take the corrected value and log it.
