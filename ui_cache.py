"""Streamlit read-through cache with explicit invalidation on writes for snappy page navigation."""

from __future__ import annotations

from typing import Any, Dict, List

import streamlit as st

from database import mongodb, postgres


@st.cache_data(ttl=30, show_spinner=False)
def cached_overview_bundle() -> Dict[str, Any]:
    return postgres.get_overview_bundle()


@st.cache_data(ttl=30, show_spinner=False)
def cached_customers_with_visits() -> List[Dict[str, Any]]:
    return postgres.get_all_customers_with_visits()


@st.cache_data(ttl=30, show_spinner=False)
def cached_schedule_and_techs() -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    return postgres.get_final_schedule(), postgres.get_technicians()


@st.cache_data(ttl=30, show_spinner=False)
def cached_waiting_and_slots() -> tuple[List[Dict[str, Any]], List[str]]:
    return postgres.get_waiting_list(), postgres.get_available_slots()


@st.cache_data(ttl=30, show_spinner=False)
def cached_handoff_cases() -> List[Dict[str, Any]]:
    try:
        return mongodb.get_human_handoff_cases(include_resolved=True)
    except Exception:
        return []


@st.cache_data(ttl=30, show_spinner=False)
def cached_agent_logs() -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    try:
        logs = mongodb.get_all_transcripts(limit=50)
    except Exception:
        logs = []
    try:
        responses = postgres.get_call_responses()
    except Exception:
        responses = []
    return logs, responses


def invalidate_data_caches() -> None:
    """Clear cached read views immediately after any state-mutating action."""
    cached_overview_bundle.clear()
    cached_customers_with_visits.clear()
    cached_schedule_and_techs.clear()
    cached_waiting_and_slots.clear()
    cached_handoff_cases.clear()
    cached_agent_logs.clear()
