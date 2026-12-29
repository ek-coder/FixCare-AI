"""Main Streamlit application for FixCare AI: Multi-Agent Voice Assistant for Intelligent Appliance Repair Scheduling."""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env", override=True)


def _sync_streamlit_secrets() -> None:
    """Copy Streamlit Cloud Secrets into os.environ when deployed without a .env file."""
    secret_keys = (
        "DATABASE_URL",
        "MONGODB_URI",
        "MONGODB_DB",
        "GOOGLE_API_KEY",
        "GEMINI_MODEL",
        "LANGCHAIN_API_KEY",
        "LANGCHAIN_TRACING_V2",
        "LANGCHAIN_PROJECT",
        "LANGCHAIN_ENDPOINT",
    )
    try:
        for key in secret_keys:
            if key in st.secrets and str(st.secrets[key]).strip():
                os.environ[key] = str(st.secrets[key]).strip()
    except Exception:
        # Running locally without .streamlit/secrets.toml
        pass


_sync_streamlit_secrets()

from database import mongodb, postgres
from database.seed_data import reset_and_seed

postgres.reset_engine()
mongodb.reset_client()
from pages import (
    agent_logs,
    call_simulator,
    human_review,
    overview,
    schedule,
    test_results,
    waiting_list,
)
from ui_styles import inject_css, render_page_header

st.set_page_config(
    page_title="FixCare AI | Multi-Agent Repair Operations",
    page_icon="🔧",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_css()


def _ensure_initialized() -> None:
    if not st.session_state.get("db_initialized"):
        if postgres.check_connection():
            try:
                visits = postgres.get_all_customers_with_visits()
                if not visits:
                    reset_and_seed()
            except Exception:
                reset_and_seed()
            st.session_state["db_initialized"] = True


_ensure_initialized()

PAGES = [
    ("Overview", "📊", overview.render),
    ("Call Simulator", "📞", call_simulator.render),
    ("Technician Schedule", "🗓️", schedule.render),
    ("Waiting List", "⏳", waiting_list.render),
    ("Human Review", "🚨", human_review.render),
    ("Agent Logs", "🧾", agent_logs.render),
    ("Scenario Verification", "✅", test_results.render),
]

if "active_page" not in st.session_state:
    st.session_state["active_page"] = "Overview"

with st.sidebar:
    st.markdown(
        """
        <div class="sidebar-brand">
            <div class="sidebar-brand-title">🔧 FixCare AI</div>
            <div class="sidebar-brand-sub">Smart Repair Dispatch Ops</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    for page_name, icon, _ in PAGES:
        is_active = st.session_state["active_page"] == page_name
        if st.button(
            f"{icon}  {page_name}",
            key=f"nav_{page_name}",
            type="primary" if is_active else "secondary",
            use_container_width=True,
        ):
            st.session_state["active_page"] = page_name
            st.rerun()

    st.markdown("---")
    pg_ok = postgres.check_connection()
    mongo_ok = mongodb.check_connection()
    gemini_ok = bool(os.getenv("GOOGLE_API_KEY", "").strip())
    ls_ok = bool(os.getenv("LANGCHAIN_API_KEY", "").strip())

    def _dot(ok: bool, warn: bool = False) -> str:
        cls = "dot-green" if ok else ("dot-amber" if warn else "dot-red")
        return f'<span class="dot {cls}"></span>'

    st.markdown(
        f"""
        <div class="health-panel">
            <div style="font-size:0.72rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#93C5FD;margin-bottom:0.35rem;">
                Live System Health
            </div>
            <div class="health-row">
                <span>{_dot(pg_ok)}PostgreSQL</span>
                <span style="color:#CBD5E1;">{'Connected' if pg_ok else 'Offline'}</span>
            </div>
            <div class="health-row">
                <span>{_dot(mongo_ok)}MongoDB</span>
                <span style="color:#CBD5E1;">{'Connected' if mongo_ok else 'Offline'}</span>
            </div>
            <div class="health-row">
                <span>{_dot(gemini_ok, warn=True)}Gemini NLU</span>
                <span style="color:#CBD5E1;">{'Live API' if gemini_ok else 'Fallback'}</span>
            </div>
            <div class="health-row">
                <span>{_dot(ls_ok, warn=True)}LangSmith</span>
                <span style="color:#CBD5E1;">{'Live Trace' if ls_ok else 'Local Log'}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.write("")
    if st.button("🔄  Reset Demo Data", use_container_width=True):
        if pg_ok:
            reset_and_seed()
            st.session_state.pop("last_sim_result", None)
            st.session_state.pop("scenario_results", None)
            st.success("Baseline data restored.")
            st.rerun()
        else:
            st.error("PostgreSQL is offline. Configure DATABASE_URL first.")

if not pg_ok:
    render_page_header(
        "Database Configuration Required",
        "Connect hosted PostgreSQL and MongoDB services in Streamlit Secrets to initialize FixCare AI.",
        badge_text="Cloud Setup",
    )
    st.error("PostgreSQL connection is not reachable yet (`DATABASE_URL` is missing or unreachable).")
    if postgres.get_last_error():
        st.code(f"PostgreSQL diagnostic: {postgres.get_last_error()}", language="text")
    if not mongo_ok and mongodb.get_last_error():
        st.code(f"MongoDB diagnostic: {mongodb.get_last_error()}", language="text")
    st.markdown("### Streamlit Community Cloud Secrets Template")
    st.code(
        """DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require"
MONGODB_URI = "mongodb+srv://USER:PASSWORD@CLUSTER.mongodb.net/?retryWrites=true&w=majority"
MONGODB_DB = "fixcare_logs"

GOOGLE_API_KEY = "your-gemini-api-key"
GEMINI_MODEL = "gemini-3.1-flash-lite"

LANGCHAIN_TRACING_V2 = "true"
LANGCHAIN_API_KEY = "your-langsmith-api-key"
LANGCHAIN_PROJECT = "fixcare-ai-scheduling"
LANGCHAIN_ENDPOINT = "https://api.smith.langchain.com"
""",
        language="toml",
    )
else:
    if not mongo_ok and mongodb.get_last_error():
        st.warning(f"MongoDB Atlas is currently unreachable (`{mongodb.get_last_error()}`). Ensure `0.0.0.0/0` is allowed in MongoDB Atlas Network Access.")
    page_lookup = {name: fn for name, _, fn in PAGES}
    page_lookup[st.session_state["active_page"]]()
