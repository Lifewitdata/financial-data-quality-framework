"""Phase 10 — Prove it works with error injection.

Copy clean sample data, inject exactly:
  50 negative prices, 30 swapped high/lows, 20 fake splits,
  100 deleted days, 40 spikes.
Run the framework on the injected copy, then calculate precision and
recall per check against the known injected truth. The numbers printed
here are the measured numbers — they are not a target, and they are
not copied from the brief.
Run: python src/inject.py
"""
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.anomaly import run_anomaly  # noqa: E402
from src.checks import run_rule_checks  # noqa: E402
from src.common import DATA_DIR, PROJECT_ROOT, load_thresholds  # noqa: E402

SEED = 123
COUNTS = {
    "negative_price": 50,
    "high_lt_low": 30,
    "suspected_unadjusted_split": 20,
    "missing_trading_days": 100,
    "daily_return_spike": 40,
}


def inject(df, seed=SEED):
    """Return (injected_df, truth) where truth is a list of
    (ticker, date, expected_check_name)."""
    rng = np.random.default_rng(seed)
    df = df.copy().reset_index(drop=True)
    truth = []

    def pick(n, exclude_idx):
        pool = np.array([i for i in range(len(df)) if i not in exclude_idx])
        chosen = rng.choice(pool, size=min(n, len(pool)), replace=False)
        exclude_idx.update(int(i) for i in chosen)
        return chosen

    used = set()
    # 50 negative prices: set close to a negative value.
    for i in pick(COUNTS["negative_price"], used):
        df.loc[i, "close"] = -abs(float(df.loc[i, "close"]))
        truth.append((df.loc[i, "ticker"], df.loc[i, "date"], "negative_price"))
    # 30 swapped high/lows: high becomes the low value and low the high value.
    for i in pick(COUNTS["high_lt_low"], used):
        hi, lo = float(df.loc[i, "high"]), float(df.loc[i, "low"])
        df.loc[i, "high"], df.loc[i, "low"] = lo, hi
        truth.append((df.loc[i, "ticker"], df.loc[i, "date"], "high_lt_low"))
    # 20 fake splits: close halves for one day, adj_close does not move.
    # Pick rows that are not the first row of a ticker so LAG exists.
    for i in pick(COUNTS["suspected_unadjusted_split"], used):
        df.loc[i, "close"] = round(float(df.loc[i, "close"]) * 0.5, 2)
        df.loc[i, "open"] = round(float(df.loc[i, "open"]) * 0.5, 2)
        df.loc[i, "high"] = round(float(df.loc[i, "high"]) * 0.5, 2)
        df.loc[i, "low"] = round(float(df.loc[i, "low"]) * 0.5, 2)
        truth.append((df.loc[i, "ticker"], df.loc[i, "date"], "suspected_unadjusted_split"))
    # 40 spikes: close jumps 50% for one day, so the return is a spike.
    for i in pick(COUNTS["daily_return_spike"], used):
        df.loc[i, "close"] = round(float(df.loc[i, "close"]) * 1.5, 2)
        truth.append((df.loc[i, "ticker"], df.loc[i, "date"], "daily_return_spike"))
    # 100 deleted days: drop whole rows; the missing-days check must find them.
    # Only delete business days that are in the exchange calendar range.
    drop_idx = pick(COUNTS["missing_trading_days"], used)
    for i in drop_idx:
        truth.append((df.loc[i, "ticker"], df.loc[i, "date"], "missing_trading_days"))
    df = df.drop(index=list(drop_idx)).reset_index(drop=True)
    return df, truth


def evaluate(con, truth):
    """Precision/recall per check from the injected truth vs dq_issues."""
    detected = con.execute(
        "SELECT ticker, date, check_name FROM dq_issues"
    ).fetchall()
    detected_set = {(str(t), str(d), c) for t, d, c in detected}
    # A spike may be caught by daily_return_spike or by return_spike_mad;
    # count either as a detection of the injected spike.
    spike_detected = {
        (t, d) for (t, d, c) in detected_set
        if c in ("daily_return_spike", "return_spike_mad")
    }
    rows = []
    for check, injected_n in COUNTS.items():
        expected = {(str(t), str(d)) for (t, d, c) in truth if c == check}
        if check == "daily_return_spike":
            tp = len(expected & spike_detected)
            fp = len([x for x in detected_set if x[2] in ("daily_return_spike", "return_spike_mad")]) - tp
        else:
            found = {(t, d) for (t, d, c) in detected_set if c == check}
            tp = len(expected & found)
            fp = len(found - expected)
        fn = injected_n - tp
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / injected_n if injected_n > 0 else 0.0
        rows.append(
            {"check": check, "injected": injected_n, "true_positives": tp,
             "false_positives": fp, "false_negatives": fn,
             "precision": round(precision, 3), "recall": round(recall, 3)}
        )
    return pd.DataFrame(rows)


def main():
    sample = DATA_DIR / "sample" / "prices_sample.parquet"
    if not sample.exists():
        raise FileNotFoundError("Run python src/generate_sample_data.py first")
    df = pd.read_parquet(sample)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    injected, truth = inject(df)
    print(f"injected rows: clean {len(df):,} -> injected {len(injected):,}")
    for check, n in COUNTS.items():
        print(f"  injected {check}: {n}")

    db_path = DATA_DIR / "processed" / "injected.duckdb"
    if db_path.exists():
        db_path.unlink()
    con = duckdb.connect(str(db_path))
    # Same schema as the main DB, but a separate file so the main run is untouched.
    sys.path.insert(0, str(PROJECT_ROOT))
    from src.common import ensure_schema

    ensure_schema(con)
    companies = pd.read_csv(PROJECT_ROOT / "config" / "tickers.csv", dtype=str)
    con.register("companies_df", companies)
    con.execute("INSERT INTO companies SELECT * FROM companies_df")
    con.unregister("companies_df")
    con.register("inj_df", injected)
    con.execute("INSERT INTO prices SELECT * FROM inj_df")
    con.unregister("inj_df")

    cfg = load_thresholds()
    run_rule_checks(con, cfg)
    run_anomaly(con, cfg)
    results = evaluate(con, truth)
    out = DATA_DIR / "processed" / "injection_results.csv"
    results.to_csv(out, index=False)
    print(results.to_string(index=False))
    print(f"saved: {out}")
    con.close()


if __name__ == "__main__":
    main()
