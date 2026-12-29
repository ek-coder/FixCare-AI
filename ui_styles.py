"""Shared styling and visual components for FixCare AI Streamlit dashboard."""

from __future__ import annotations

import streamlit as st

CUSTOM_CSS = """
<style>
    .stApp {
        background-color: #F8FAFC;
        color: #0F172A;
    }
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0F172A 0%, #1E293B 100%);
        color: #F8FAFC;
    }
    section[data-testid="stSidebar"] * {
        color: #F8FAFC;
    }
    section[data-testid="stSidebar"] .stButton > button {
        background-color: #1E40AF;
        color: #FFFFFF;
        border: 1px solid #3B82F6;
        border-radius: 8px;
        font-weight: 600;
    }
    section[data-testid="stSidebar"] .stButton > button:hover {
        background-color: #2563EB;
        border-color: #60A5FA;
    }
    .fixcare-header {
        background: linear-gradient(135deg, #0F172A 0%, #1E3A8A 65%, #2563EB 100%);
        color: #FFFFFF;
        padding: 1.4rem 1.8rem;
        border-radius: 14px;
        margin-bottom: 1.25rem;
        box-shadow: 0 4px 16px rgba(15, 23, 42, 0.12);
    }
    .fixcare-header h1 {
        color: #FFFFFF !important;
        font-size: 1.65rem;
        margin: 0 0 0.25rem 0;
        font-weight: 700;
    }
    .fixcare-header p {
        color: #DBEAFE !important;
        margin: 0;
        font-size: 0.95rem;
    }
    .kpi-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-top: 4px solid #2563EB;
        border-radius: 12px;
        padding: 1rem 1.1rem;
        box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
        margin-bottom: 0.75rem;
    }
    .kpi-label {
        font-size: 0.78rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: #64748B;
        margin-bottom: 0.25rem;
    }
    .kpi-value {
        font-size: 1.7rem;
        font-weight: 700;
        color: #0F172A;
        line-height: 1.15;
    }
    .kpi-sub {
        font-size: 0.78rem;
        color: #475569;
        margin-top: 0.2rem;
    }
    .badge {
        display: inline-block;
        padding: 0.2rem 0.6rem;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 600;
    }
    .badge-confirmed { background: #DCFCE7; color: #166534; }
    .badge-booked { background: #DBEAFE; color: #1E40AF; }
    .badge-rescheduled { background: #E0E7FF; color: #3730A3; }
    .badge-assigned { background: #CCFBF1; color: #0F766E; }
    .badge-cancelled { background: #F1F5F9; color: #475569; }
    .badge-unanswered { background: #FEF3C7; color: #92400E; }
    .badge-handoff { background: #FEE2E2; color: #991B1B; }
    .handoff-card-urgent {
        background: #FEF2F2;
        border: 1px solid #FECACA;
        border-left: 6px solid #DC2626;
        border-radius: 10px;
        padding: 1rem 1.2rem;
        margin-bottom: 0.85rem;
    }
    .handoff-card-normal {
        background: #EFF6FF;
        border: 1px solid #BFDBFE;
        border-left: 6px solid #2563EB;
        border-radius: 10px;
        padding: 1rem 1.2rem;
        margin-bottom: 0.85rem;
    }
    .chat-ai {
        background: #EFF6FF;
        border-left: 4px solid #2563EB;
        padding: 0.65rem 0.9rem;
        border-radius: 8px;
        margin-bottom: 0.5rem;
        color: #0F172A;
    }
    .chat-cust {
        background: #FFFFFF;
        border: 1px solid #CBD5E1;
        border-left: 4px solid #0F172A;
        padding: 0.65rem 0.9rem;
        border-radius: 8px;
        margin-bottom: 0.5rem;
        color: #0F172A;
    }
    .chat-sys {
        background: #FEF3C7;
        border-left: 4px solid #D97706;
        padding: 0.65rem 0.9rem;
        border-radius: 8px;
        margin-bottom: 0.5rem;
        color: #78350F;
    }
    .flow-node {
        display: inline-block;
        padding: 0.45rem 0.85rem;
        border-radius: 8px;
        font-weight: 600;
        font-size: 0.85rem;
        margin-right: 0.35rem;
    }
    .flow-active { background: #1D4ED8; color: #FFFFFF; }
    .flow-done { background: #DBEAFE; color: #1E40AF; border: 1px solid #93C5FD; }
    .flow-alert { background: #FEE2E2; color: #991B1B; border: 1px solid #FCA5A5; }
</style>
"""


def inject_css() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str) -> None:
    st.markdown(
        f"""
        <div class="fixcare-header">
            <h1>{title}</h1>
            <p>{subtitle}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(label: str, value: object, sub: str = "", accent: str = "#2563EB") -> None:
    st.markdown(
        f"""
        <div class="kpi-card" style="border-top-color: {accent};">
            <div class="kpi-label">{label}</div>
            <div class="kpi-value">{value}</div>
            <div class="kpi-sub">{sub}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def status_badge(status: str) -> str:
    s = (status or "booked").lower()
    if s == "confirmed":
        cls = "badge-confirmed"
    elif s in ("rescheduled",):
        cls = "badge-rescheduled"
    elif s in ("assigned",):
        cls = "badge-assigned"
    elif s in ("cancelled", "do_not_call"):
        cls = "badge-cancelled"
    elif s in ("unanswered", "invalid_input"):
        cls = "badge-unanswered"
    elif s in ("human_handoff", "clarification_needed"):
        cls = "badge-handoff"
    else:
        cls = "badge-booked"
    return f'<span class="badge {cls}">{status.replace("_", " ").title()}</span>'
