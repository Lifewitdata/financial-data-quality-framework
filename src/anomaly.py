"""Phase 5 — Statistical anomaly detection.

- Daily return spikes: SQL window LAG + rolling AVG/STDDEV
  OVER (PARTITION BY ticker ORDER BY date ROWS 59 PRECEDING).
- Volume spikes: IQR method, in SQL.
- Robust alternative: median/MAD in Python (numpy). Returns have fat
  tails, so plain z-scores over-flag — MAD is the check that is trusted
  when the two disagree.
- Suspected unadjusted splits: close falls ~50/66/75% but adj_close
  does not. Uses adj_close correctly — a real split moves both.
- Market-wide filter: if most stocks moved the same way that day,
  it is a market event, not bad data, and it is not flagged.
Run: python -m src.anomaly
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import (  # noqa: E402
    clear_issues, connect_db, insert_issues, load_thresholds, logger,
)

log = logger
ANOMALY_CHECKS = [
    "daily_return_spike", "volume_spike_iqr",
    "return_spike_mad", "suspected_unadjusted_split",
]


def run_return_spike_zscore(con, cfg, prices_table="prices"):
    """Rolling z-score in SQL, with the market-wide filter inside the SQL."""
    z = float(cfg["return_zscore"])
    window = int(cfg["rolling_window"])
    market_ret = float(cfg["market_wide_return_pct"])
    market_share = float(cfg["market_wide_share_pct"])
    # window is 60 in thresholds.yaml; the SQL uses ROWS 59 PRECEDING
    # (59 previous rows + the current row = 60 rows). Keep the two in sync.
    preceding = window - 1
    rows = con.execute(
        f"""
        WITH rets AS (
            SELECT ticker, date, close,
                   close / LAG(close) OVER (PARTITION BY ticker ORDER BY date) - 1
                       AS daily_return
            FROM {prices_table}
        ),
        rolling AS (
            SELECT ticker, date, daily_return,
                   AVG(daily_return) OVER (PARTITION BY ticker ORDER BY date
                       ROWS {preceding} PRECEDING) AS roll_avg,
                   STDDEV(daily_return) OVER (PARTITION BY ticker ORDER BY date
                       ROWS {preceding} PRECEDING) AS roll_std
            FROM rets WHERE daily_return IS NOT NULL
        ),
        market AS (
            SELECT date, AVG(daily_return) AS market_avg,
                   100.0 * SUM(CASE WHEN daily_return < -{market_ret / 100.0}
                       THEN 1 ELSE 0 END) / COUNT(*) AS pct_down,
                   100.0 * SUM(CASE WHEN daily_return > {market_ret / 100.0}
                       THEN 1 ELSE 0 END) / COUNT(*) AS pct_up
            FROM rets WHERE daily_return IS NOT NULL GROUP BY date
        )
        SELECT r.ticker, r.date,
               'return=' || CAST(ROUND(r.daily_return * 100, 2) AS VARCHAR)
               || '% z=' || CAST(ROUND((r.daily_return - r.roll_avg)
                   / NULLIF(r.roll_std, 0), 2) AS VARCHAR) AS details
        FROM rolling r JOIN market m ON m.date = r.date
        WHERE r.roll_std > 0
          AND ABS((r.daily_return - r.roll_avg) / r.roll_std) > {z}
          AND NOT (ABS(m.market_avg) > {market_ret / 100.0}
                   AND (m.pct_down > {market_share} OR m.pct_up > {market_share}))
        """
    ).fetchall()
    issues = [
        {"ticker": r[0], "date": r[1], "check_name": "daily_return_spike",
         "dimension": "Accuracy", "severity": "Medium", "details": r[2]}
        for r in rows
    ]
    log.info("daily_return_spike: %s issues", len(issues))
    return insert_issues(con, issues)


def run_volume_spike_iqr(con, cfg, prices_table="prices"):
    mult = float(cfg["volume_iqr_multiplier"])
    rows = con.execute(
        f"""
        WITH stats AS (
            SELECT ticker,
                   quantile_cont(volume, 0.25) AS q1,
                   quantile_cont(volume, 0.75) AS q3
            FROM {prices_table} GROUP BY ticker
        )
        SELECT p.ticker, p.date,
               'volume=' || CAST(p.volume AS VARCHAR)
               || ' q3=' || CAST(ROUND(s.q3, 0) AS VARCHAR) AS details
        FROM {prices_table} p JOIN stats s ON s.ticker = p.ticker
        WHERE p.volume > s.q3 + {mult} * (s.q3 - s.q1)
        """
    ).fetchall()
    issues = [
        {"ticker": r[0], "date": r[1], "check_name": "volume_spike_iqr",
         "dimension": "Accuracy", "severity": "Medium", "details": r[2]}
        for r in rows
    ]
    log.info("volume_spike_iqr: %s issues", len(issues))
    return insert_issues(con, issues)


def run_return_spike_mad(con, cfg, prices_table="prices"):
    """Median/MAD robust z-score in Python. One pass per ticker, no iterrows."""
    mult = float(cfg["mad_multiplier"])
    df = con.execute(
        f"SELECT ticker, date, close FROM {prices_table} ORDER BY ticker, date"
    ).fetchdf()
    if df.empty:
        return 0
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["ticker", "date"])
    df["daily_return"] = df.groupby("ticker")["close"].pct_change()
    issues = []
    for ticker, group in df.groupby("ticker"):
        rets = group["daily_return"].dropna().to_numpy(dtype=float)
        if len(rets) < 10:
            continue
        median = float(np.median(rets))
        mad = float(np.median(np.abs(rets - median)))
        if mad == 0:
            continue
        robust_z = 0.6745 * (rets - median) / mad
        flagged = group["daily_return"].dropna().index[np.abs(robust_z) > mult]
        for idx in flagged:
            row = df.loc[idx]
            issues.append(
                {"ticker": ticker, "date": row["date"].date(),
                 "check_name": "return_spike_mad", "dimension": "Accuracy",
                 "severity": "Medium",
                 "details": f"return={row['daily_return'] * 100:.2f}% robust_z="
                            f"{0.6745 * (row['daily_return'] - median) / mad:.2f}"}
            )
    log.info("return_spike_mad: %s issues", len(issues))
    return insert_issues(con, issues)


def run_suspected_splits(con, cfg, prices_table="prices"):
    """Close drops ~50/66/75% but adj_close does not: an unadjusted split."""
    drops = [float(x) / 100.0 for x in cfg["split_drops_pct"]]
    tol = float(cfg["split_tolerance_pct"]) / 100.0
    adj_max = float(cfg["split_adj_max_pct"]) / 100.0
    conditions = " OR ".join(
        f"(close_ret BETWEEN -{d + tol:.4f} AND -{d - tol:.4f})" for d in drops
    )
    rows = con.execute(
        f"""
        SELECT ticker, date,
               'close return=' || CAST(ROUND(close_ret * 100, 1) AS VARCHAR)
               || '% adj return=' || CAST(ROUND(adj_ret * 100, 1) AS VARCHAR)
               || '%' AS details
        FROM (
            SELECT ticker, date,
                   close / LAG(close) OVER (PARTITION BY ticker ORDER BY date) - 1
                       AS close_ret,
                   adj_close / LAG(adj_close) OVER (PARTITION BY ticker ORDER BY date) - 1
                       AS adj_ret
            FROM {prices_table}
        )
        WHERE ({conditions}) AND ABS(adj_ret) < {adj_max}
        """
    ).fetchall()
    issues = [
        {"ticker": r[0], "date": r[1], "check_name": "suspected_unadjusted_split",
         "dimension": "Accuracy", "severity": "High", "details": r[2]}
        for r in rows
    ]
    log.info("suspected_unadjusted_split: %s issues", len(issues))
    return insert_issues(con, issues)


def run_anomaly(con, cfg=None, prices_table="prices"):
    cfg = cfg or load_thresholds()
    clear_issues(con, ANOMALY_CHECKS)
    total = run_return_spike_zscore(con, cfg, prices_table)
    total += run_volume_spike_iqr(con, cfg, prices_table)
    total += run_return_spike_mad(con, cfg, prices_table)
    total += run_suspected_splits(con, cfg, prices_table)
    log.info("Anomaly total: %s issues", total)
    return total


def main():
    con = connect_db()
    print(f"anomaly issues: {run_anomaly(con)}")


if __name__ == "__main__":
    main()
