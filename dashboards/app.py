"""Phase 9 — Streamlit dashboard. Reads from dq_issues and dq_scores only.

It never recalculates checks. If the database is empty, it tells you
to run the pipeline first.
Run: streamlit run dashboards/app.py
"""
import sys
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common import DB_PATH  # noqa: E402

st.set_page_config(page_title="Financial Data Quality", layout="wide")
st.title("Financial Data Quality Framework")


@st.cache_data
def load_data():
    if not DB_PATH.exists():
        return None, None, None
    con = duckdb.connect(str(DB_PATH), read_only=True)
    issues = con.execute("SELECT * FROM dq_issues").fetchdf()
    scores = con.execute("SELECT * FROM dq_scores").fetchdf()
    recon = con.execute("SELECT * FROM recon_summary").fetchdf()
    con.close()
    return issues, scores, recon


issues, scores, recon = load_data()
if issues is None or issues.empty and (scores is None or scores.empty):
    st.warning(
        "No data yet. Run the pipeline first: "
        "`python src/generate_sample_data.py` then `python run_daily.py --sample`"
    )
    st.stop()

page = st.sidebar.selectbox(
    "Page",
    ["Overview", "Dimension heatmap", "Region view", "Issue explorer", "Reconciliation"],
)

if page == "Overview":
    st.header("Overview")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Open issues", int(len(issues)) if issues is not None else 0)
    col2.metric("Tickers scored", int(len(scores)) if scores is not None else 0)
    col3.metric("Average score", f"{scores['score'].mean():.1f}" if scores is not None and len(scores) else "n/a")
    col4.metric("High severity", int((issues["severity"] == "High").sum()) if issues is not None else 0)
    if issues is not None and len(issues):
        issues["date"] = pd.to_datetime(issues["date"])
        trend = issues.groupby(issues["date"].dt.to_period("M").astype(str)).size().reset_index(name="issues")
        st.plotly_chart(px.line(trend, x="date", y="issues", title="Issues per month"), use_container_width=True)
        by_check = issues.groupby("check_name").size().reset_index(name="issues").sort_values("issues", ascending=False)
        st.plotly_chart(px.bar(by_check, x="check_name", y="issues", title="Issues by check"), use_container_width=True)
    if scores is not None and len(scores):
        st.plotly_chart(px.histogram(scores, x="score", nbins=20, title="Quality score distribution"), use_container_width=True)

elif page == "Dimension heatmap":
    st.header("Dimension heatmap")
    if issues is not None and len(issues):
        heat = issues.groupby(["dimension", "severity"]).size().reset_index(name="issues")
        pivot = heat.pivot(index="dimension", columns="severity", values="issues").fillna(0)
        st.dataframe(pivot)
        st.plotly_chart(px.imshow(pivot, text_auto=True, title="Issues by dimension and severity"), use_container_width=True)
    else:
        st.info("No issues to show.")

elif page == "Region view":
    st.header("Region view")
    if scores is not None and len(scores):
        by_country = scores.groupby("country")["score"].mean().reset_index().sort_values("score")
        st.plotly_chart(px.bar(by_country, x="country", y="score", title="Average score by country"), use_container_width=True)
        by_sector = scores.groupby("sector")["score"].mean().reset_index().sort_values("score")
        st.plotly_chart(px.bar(by_sector, x="sector", y="score", title="Average score by sector"), use_container_width=True)
        st.dataframe(scores.sort_values("score").head(20))

elif page == "Issue explorer":
    st.header("Issue explorer")
    if issues is not None and len(issues):
        check = st.multiselect("Check", sorted(issues["check_name"].unique()), default=sorted(issues["check_name"].unique()))
        severity = st.multiselect("Severity", sorted(issues["severity"].unique()), default=sorted(issues["severity"].unique()))
        level = st.multiselect("Level", sorted(issues["level"].dropna().unique()), default=sorted(issues["level"].dropna().unique()))
        filtered = issues[issues["check_name"].isin(check) & issues["severity"].isin(severity) & issues["level"].isin(level)]
        st.dataframe(filtered.sort_values("date", ascending=False), use_container_width=True)
        st.write(f"{len(filtered)} issues shown")
    else:
        st.info("No issues to show.")

elif page == "Reconciliation":
    st.header("Reconciliation")
    if recon is not None and len(recon):
        st.dataframe(recon, use_container_width=True)
        by_country = recon[recon["group_type"] == "country"]
        if len(by_country):
            st.plotly_chart(px.bar(by_country, x="group_value", y="match_rate_pct", title="Match rate by country (%)"), use_container_width=True)
    else:
        st.info("No reconciliation data yet. Run the full pipeline (not sample mode) to load Stooq data.")
