"""Shared helpers: config, logging, DuckDB connection and schema.

Every module imports from here so the table names, the dq_issues format
and the threshold loading stay the same everywhere.
"""
import logging
import os
import sys
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"

DB_PATH = DATA_DIR / "processed" / "prices.duckdb"

# Exchange -> pandas_market_calendars calendar name.
EXCHANGE_CALENDAR = {
    "NYSE": "XNYS",
    "NASDAQ": "XNYS",
    "LSE": "XLON",
    "NSE": "XNSE",
    "TSE": "XTKS",
    "Xetra": "XETR",
    "Euronext Paris": "XPAR",
    "Euronext Amsterdam": "XAMS",
    "Borsa Italiana": "XMIL",
    "SIX": "XSWX",
}


def setup_logging(name="fdq"):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    return logging.getLogger(name)


logger = setup_logging()


def load_thresholds(path=None):
    """Load every threshold from config/thresholds.yaml. No thresholds in code."""
    path = Path(path) if path else CONFIG_DIR / "thresholds.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_tickers(path=None):
    import pandas as pd

    path = Path(path) if path else CONFIG_DIR / "tickers.csv"
    return pd.read_csv(path, dtype=str)


def connect_db(db_path=None):
    import duckdb

    db_path = Path(db_path) if db_path else DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    ensure_schema(con)
    return con


def ensure_schema(con):
    """Create all tables if they do not exist. Safe to call on every run."""
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS companies (
            ticker VARCHAR, company VARCHAR, exchange VARCHAR,
            country VARCHAR, sector VARCHAR, currency VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS prices (
            ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE,
            close DOUBLE, adj_close DOUBLE, volume BIGINT, source VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS prices_secondary (
            ticker VARCHAR, date DATE, close_secondary DOUBLE, source VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS dq_issues (
            ticker VARCHAR, date DATE, check_name VARCHAR, dimension VARCHAR,
            severity VARCHAR, level VARCHAR, details VARCHAR,
            created_at TIMESTAMP DEFAULT current_timestamp
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS dq_scores (
            ticker VARCHAR, score DOUBLE, high_count INTEGER, medium_count INTEGER,
            low_count INTEGER, total_issues INTEGER, country VARCHAR, sector VARCHAR,
            as_of_date DATE
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS dq_fixes (
            ticker VARCHAR, date DATE, check_name VARCHAR, fix VARCHAR,
            fixed_at TIMESTAMP DEFAULT current_timestamp
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS recon_summary (
            group_type VARCHAR, group_value VARCHAR, total_rows INTEGER,
            matched_rows INTEGER, match_rate_pct DOUBLE
        )
        """
    )


def clear_issues(con, check_names):
    """Remove old issues for these checks so a re-run does not double-count."""
    if not check_names:
        return
    placeholders = ", ".join("?" for _ in check_names)
    con.execute(
        f"DELETE FROM dq_issues WHERE check_name IN ({placeholders})", list(check_names)
    )


def insert_issues(con, rows):
    """Insert dq_issues rows. Each row is a dict with the standard columns."""
    if not rows:
        return 0
    con.executemany(
        """
        INSERT INTO dq_issues (ticker, date, check_name, dimension, severity, level, details)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                r["ticker"],
                r["date"],
                r["check_name"],
                r["dimension"],
                r["severity"],
                r.get("level", "L2"),
                str(r.get("details", "")),
            )
            for r in rows
        ],
    )
    return len(rows)


def project_root():
    return PROJECT_ROOT
