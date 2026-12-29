"""Main Streamlit application for FixCare AI: Multi-Agent Voice Assistant for Intelligent Appliance Repair Scheduling."""

from __future__ import annotations

import os

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

from database import mongodb, postgres
from database.seed_data import reset_and_seed
from pages import (
    agent_logs,
    call_simulator,
    human_review,
    overview,
    schedule,
    test_results,
    waiting_list,
)
from ui_styles import inject_css

st.set_page_config(
    page_title="FixCare AI | Smart Repair Scheduling",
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

PAGES = {
    "Overview": overview.render,
    "Call Simulator": call_simulator.render,
    "Technician Schedule": schedule.render,
    "Waiting List": waiting_list.render,
    "Human Review": human_review.render,
    "Agent Logs": agent_logs.render,
    "Scenario Verification": test_results.render,
}

with st.sidebar:
    st.markdown("## FixCare AI")
    st.caption("Multi-Agent Voice Assistant for Intelligent Appliance Repair Scheduling")
    st.markdown("---")

    selected_page = st.radio("Navigation", list(PAGES.keys()), label_visibility="collapsed")

    st.markdown("---")
    pg_ok = postgres.check_connection()
    mongo_ok = mongodb.check_connection()
    gemini_ok = bool(os.getenv("GOOGLE_API_KEY", "").strip())
    ls_ok = bool(os.getenv("LANGCHAIN_API_KEY", "").strip())

    st.markdown("**System Health**")
    st.write(f"PostgreSQL: {'Connected' if pg_ok else 'Offline'}")
    st.write(f"MongoDB: {'Connected' if mongo_ok else 'Offline'}")
    st.write(f"Gemini NLU: {'Live API' if gemini_ok else 'Local NLU Fallback'}")
    st.write(f"LangSmith: {'Active' if ls_ok else 'Local Trace Log'}")

    st.markdown("---")
    if st.button("Reset Demo Data", use_container_width=True):
        reset_and_seed()
        st.session_state.pop("last_sim_result", None)
        st.session_state.pop("scenario_results", None)
        st.success("Baseline data restored.")
        st.rerun()

PAGES[selected_page]()
