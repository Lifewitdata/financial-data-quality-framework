"""Generate realistic synthetic OHLCV sample data for offline testing.

20 tickers, 2 years of business days, fixed seed 42 so every run is the
same. This is clean data on purpose: no bad rows. The error-injection
script (src/inject.py) is what adds bad rows, on a copy, so the sample
itself stays clean and the pipeline can be tested without the internet.
Run: python src/generate_sample_data.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import PROJECT_ROOT, load_tickers  # noqa: E402

SEED = 42


def generate(n_tickers=20, years=2, seed=SEED):
    rng = np.random.default_rng(seed)
    tickers = load_tickers().head(n_tickers)
    # Business days, last 2 years ending on a fixed date so output is stable.
    dates = pd.bdate_range(end="2025-12-31", periods=int(252 * years))
    frames = []
    for _, row in tickers.iterrows():
        ticker = row["ticker"]
        start_price = float(rng.uniform(20, 400))
        # Daily returns: small drift, realistic volatility, fat-ish tails.
        rets = rng.normal(0.0004, 0.015, size=len(dates))
        close = start_price * np.exp(np.cumsum(rets))
        open_ = close * (1 + rng.normal(0, 0.003, size=len(dates)))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, size=len(dates))))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, size=len(dates))))
        volume = rng.integers(500_000, 8_000_000, size=len(dates))
        df = pd.DataFrame(
            {
                "ticker": ticker,
                "date": dates.date,
                "open": np.round(open_, 2),
                "high": np.round(high, 2),
                "low": np.round(low, 2),
                "close": np.round(close, 2),
                # Clean sample: adj_close equals close (no splits in the sample).
                "adj_close": np.round(close, 2),
                "volume": volume,
                "source": "sample",
            }
        )
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


def main():
    out = PROJECT_ROOT / "data" / "sample" / "prices_sample.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df = generate()
    df.to_parquet(out, index=False)
    print(f"tickers: {df['ticker'].nunique()}")
    print(f"rows: {len(df):,}")
    print(f"date range: {df['date'].min()} to {df['date'].max()}")
    print(f"saved: {out}")


if __name__ == "__main__":
    main()
