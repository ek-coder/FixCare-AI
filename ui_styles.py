"""Shared styling and visual components for the FixCare AI Operations Console."""

from __future__ import annotations

from typing import Dict, List

import streamlit as st

CUSTOM_CSS = """
<style>
    html, body, [class*="css"] {
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    }

    .stApp {
        background-color: #F1F5F9;
        color: #0F172A;
    }

    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 2.5rem;
        max-width: 1380px;
    }

    /* Deep Navy Operations Sidebar */
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0B132B 0%, #111C3A 55%, #162447 100%);
        border-right: 1px solid rgba(148, 163, 184, 0.16);
    }
    section[data-testid="stSidebar"] * {
        color: #E2E8F0;
    }
    .sidebar-brand {
        background: rgba(255, 255, 255, 0.05);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 12px;
        padding: 0.95rem 1rem;
        margin-bottom: 1rem;
    }
    .sidebar-brand-title {
        font-size: 1.15rem;
        font-weight: 800;
        color: #FFFFFF !important;
        letter-spacing: -0.01em;
        margin: 0;
    }
    .sidebar-brand-sub {
        font-size: 0.74rem;
        color: #93C5FD !important;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        font-weight: 600;
        margin-top: 0.2rem;
    }
    section[data-testid="stSidebar"] .stButton > button {
        width: 100%;
        text-align: left;
        justify-content: flex-start;
        background: rgba(255, 255, 255, 0.03);
        color: #CBD5E1;
        border: 1px solid rgba(148, 163, 184, 0.14);
        border-radius: 9px;
        padding: 0.5rem 0.85rem;
        font-weight: 500;
        font-size: 0.88rem;
        transition: all 0.15s ease;
    }
    section[data-testid="stSidebar"] .stButton > button:hover {
        background: rgba(59, 130, 246, 0.2);
        border-color: #60A5FA;
        color: #FFFFFF;
    }
    section[data-testid="stSidebar"] .stButton > button[kind="primary"] {
        background: linear-gradient(90deg, #1D4ED8 0%, #2563EB 100%);
        border-color: #60A5FA;
        color: #FFFFFF;
        font-weight: 700;
        box-shadow: 0 4px 12px rgba(37, 99, 235, 0.35);
    }

    .health-panel {
        background: rgba(15, 23, 42, 0.55);
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 10px;
        padding: 0.75rem 0.85rem;
        margin-top: 0.5rem;
    }
    .health-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        font-size: 0.8rem;
        padding: 0.24rem 0;
    }
    .dot {
        display: inline-block;
        width: 8px;
        height: 8px;
        border-radius: 50%;
        margin-right: 6px;
    }
    .dot-green { background: #22C55E; box-shadow: 0 0 6px #22C55E; }
    .dot-amber { background: #F59E0B; box-shadow: 0 0 6px #F59E0B; }
    .dot-red { background: #EF4444; box-shadow: 0 0 6px #EF4444; }

    /* Hero Header */
    .fixcare-header {
        background: linear-gradient(135deg, #0B132B 0%, #1E3A8A 62%, #2563EB 100%);
        color: #FFFFFF;
        padding: 1.35rem 1.75rem;
        border-radius: 16px;
        margin-bottom: 1.25rem;
        box-shadow: 0 8px 24px rgba(15, 23, 42, 0.12);
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 1rem;
    }
    .fixcare-header h1 {
        color: #FFFFFF !important;
        font-size: 1.55rem;
        font-weight: 800;
        letter-spacing: -0.02em;
        margin: 0 0 0.25rem 0;
    }
    .fixcare-header p {
        color: #DBEAFE !important;
        margin: 0;
        font-size: 0.92rem;
    }
    .header-pill {
        background: rgba(255, 255, 255, 0.14);
        border: 1px solid rgba(255, 255, 255, 0.28);
        color: #FFFFFF;
        padding: 0.4rem 0.85rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        white-space: nowrap;
    }

    /* Executive KPI Cards */
    .kpi-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-top: 4px solid #2563EB;
        border-radius: 14px;
        padding: 1rem 1.15rem;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05), 0 4px 12px rgba(15, 23, 42, 0.03);
        margin-bottom: 0.85rem;
        transition: transform 0.16s ease, box-shadow 0.16s ease;
    }
    .kpi-card:hover {
        transform: translateY(-1px);
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.08);
    }
    .kpi-label {
        font-size: 0.73rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: #64748B;
        margin-bottom: 0.35rem;
    }
    .kpi-value {
        font-size: 1.85rem;
        font-weight: 800;
        color: #0F172A;
        font-variant-numeric: tabular-nums;
        line-height: 1.1;
    }
    .kpi-sub {
        font-size: 0.78rem;
        color: #475569;
        margin-top: 0.3rem;
    }

    /* Panel Cards */
    .ops-panel {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 14px;
        padding: 1.1rem 1.25rem;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
        margin-bottom: 1rem;
    }
    .ops-panel-title {
        font-size: 0.98rem;
        font-weight: 700;
        color: #0F172A;
        margin-bottom: 0.65rem;
    }

    /* Status Badges */
    .badge {
        display: inline-block;
        padding: 0.2rem 0.62rem;
        border-radius: 999px;
        font-size: 0.73rem;
        font-weight: 700;
        letter-spacing: 0.02em;
        white-space: nowrap;
    }
    .badge-confirmed { background: #DCFCE7; color: #166534; border: 1px solid #86EFAC; }
    .badge-booked { background: #DBEAFE; color: #1E40AF; border: 1px solid #93C5FD; }
    .badge-rescheduled { background: #E0E7FF; color: #3730A3; border: 1px solid #A5B4FC; }
    .badge-assigned { background: #CCFBF1; color: #0F766E; border: 1px solid #5EEAD4; }
    .badge-cancelled { background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; }
    .badge-unanswered { background: #FEF3C7; color: #92400E; border: 1px solid #FCD34D; }
    .badge-handoff { background: #FEE2E2; color: #991B1B; border: 1px solid #FCA5A5; }

    /* Technician Calendar Grid */
    .cal-scroll {
        width: 100%;
        overflow-x: auto;
        padding-bottom: 4px;
    }
    .cal-table {
        width: 100%;
        table-layout: fixed;
        border-collapse: separate;
        border-spacing: 8px;
        margin-top: 0.15rem;
    }
    .cal-th {
        background: #0F172A;
        color: #FFFFFF;
        padding: 0.65rem 0.8rem;
        border-radius: 10px;
        text-align: left;
        font-size: 0.82rem;
        font-weight: 700;
    }
    .cal-time {
        background: #E2E8F0;
        color: #1E293B;
        padding: 0.65rem 0.7rem;
        border-radius: 10px;
        font-weight: 700;
        font-size: 0.8rem;
        text-align: center;
        white-space: nowrap;
        width: 96px;
    }
    .cal-slot {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-left: 5px solid #2563EB;
        border-radius: 10px;
        padding: 0.55rem 0.75rem;
        vertical-align: top;
        min-height: 62px;
    }
    .cal-slot-confirmed { border-left-color: #16A34A; background: #F0FDF4; }
    .cal-slot-booked { border-left-color: #2563EB; background: #EFF6FF; }
    .cal-slot-rescheduled { border-left-color: #4F46E5; background: #EEF2FF; }
    .cal-slot-assigned { border-left-color: #0D9488; background: #F0FDFA; }
    .cal-slot-handoff { border-left-color: #DC2626; background: #FEF2F2; }
    .cal-slot-open {
        background: #F8FAFC;
        border: 1px dashed #CBD5E1;
        border-radius: 10px;
        padding: 0.65rem 0.75rem;
        color: #94A3B8;
        font-size: 0.78rem;
        text-align: center;
    }

    /* Visual Agent Pipeline Stepper */
    .pipeline-wrap {
        display: grid;
        grid-template-columns: repeat(4, 1fr);
        gap: 10px;
        margin: 0.75rem 0 1rem 0;
    }
    .pipe-step {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-top: 4px solid #CBD5E1;
        border-radius: 12px;
        padding: 0.75rem 0.9rem;
    }
    .pipe-done { border-top-color: #16A34A; background: #F0FDF4; }
    .pipe-active { border-top-color: #2563EB; background: #EFF6FF; }
    .pipe-alert { border-top-color: #DC2626; background: #FEF2F2; }
    .pipe-step-num { font-size: 0.7rem; font-weight: 700; text-transform: uppercase; color: #64748B; }
    .pipe-step-title { font-size: 0.9rem; font-weight: 700; color: #0F172A; margin: 0.15rem 0; }
    .pipe-step-meta { font-size: 0.76rem; color: #475569; }

    /* Conversation Chat Bubbles */
    .chat-wrap {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 14px;
        padding: 1rem;
        max-height: 410px;
        overflow-y: auto;
    }
    .chat-ai {
        background: #EFF6FF;
        border: 1px solid #BFDBFE;
        border-left: 4px solid #2563EB;
        padding: 0.7rem 0.95rem;
        border-radius: 10px;
        margin-bottom: 0.55rem;
        color: #0F172A;
        font-size: 0.88rem;
    }
    .chat-cust {
        background: #F8FAFC;
        border: 1px solid #CBD5E1;
        border-right: 4px solid #0F172A;
        padding: 0.7rem 0.95rem;
        border-radius: 10px;
        margin-bottom: 0.55rem;
        color: #0F172A;
        font-size: 0.88rem;
    }
    .chat-sys {
        background: #FEF3C7;
        border: 1px solid #FCD34D;
        border-left: 4px solid #D97706;
        padding: 0.65rem 0.9rem;
        border-radius: 10px;
        margin-bottom: 0.55rem;
        color: #78350F;
        font-size: 0.85rem;
    }

    /* Handoff Cards */
    .handoff-card-urgent {
        background: #FEF2F2;
        border: 1px solid #FECACA;
        border-left: 6px solid #DC2626;
        border-radius: 12px;
        padding: 1rem 1.2rem;
        margin-bottom: 0.85rem;
    }
    .handoff-card-normal {
        background: #EFF6FF;
        border: 1px solid #BFDBFE;
        border-left: 6px solid #2563EB;
        border-radius: 12px;
        padding: 1rem 1.2rem;
        margin-bottom: 0.85rem;
    }
</style>
"""


def inject_css() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str, badge_text: str = "FixCare AI Operations") -> None:
    st.markdown(
        f"""
        <div class="fixcare-header">
            <div>
                <h1>{title}</h1>
                <p>{subtitle}</p>
            </div>
            <div class="header-pill">{badge_text}</div>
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
    elif s == "rescheduled":
        cls = "badge-rescheduled"
    elif s == "assigned":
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


def render_technician_calendar(schedule: List[Dict], techs: List[Dict], slots: List[str]) -> None:
    """Render a color-coded HTML technician appointment calendar timetable."""
    lookup: Dict[tuple, Dict] = {}
    for row in schedule:
        lookup[(row["technician_id"], row["time_slot"])] = row

    headers = "".join(
        f'<th class="cal-th">{t["name"]}<br><span style="font-weight:400;color:#93C5FD;font-size:0.72rem;">{t["technician_id"]} · {t["specialty"]}</span></th>'
        for t in techs
    )
    rows_html = []
    for slot in slots:
        cells = [f'<td class="cal-time">{slot}</td>']
        for tech in techs:
            item = lookup.get((tech["technician_id"], slot))
            if item:
                st_key = (item["booking_status"] or "booked").lower()
                if st_key == "confirmed":
                    cls = "cal-slot cal-slot-confirmed"
                elif st_key == "rescheduled":
                    cls = "cal-slot cal-slot-rescheduled"
                elif st_key == "assigned":
                    cls = "cal-slot cal-slot-assigned"
                elif st_key in ("human_handoff", "clarification_needed"):
                    cls = "cal-slot cal-slot-handoff"
                else:
                    cls = "cal-slot cal-slot-booked"
                cid = item.get("customer_id") or item.get("wait_id") or "—"
                cname = item.get("customer_name") or item.get("waiting_customer_name") or ""
                badge = status_badge(st_key)
                cells.append(
                    f'<td class="{cls}">'
                    f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:2px;">'
                    f'<strong style="font-size:0.84rem;color:#0F172A;">{cid} · {item["appliance"]}</strong>{badge}'
                    f'</div>'
                    f'<div style="font-size:0.75rem;color:#475569;">{cname}</div>'
                    f'</td>'
                )
            else:
                cells.append('<td class="cal-slot-open">Open Slot</td>')
        rows_html.append(f"<tr>{''.join(cells)}</tr>")

    table_html = (
        '<div class="cal-scroll"><table class="cal-table">'
        f'<thead><tr><th class="cal-th" style="width:96px;text-align:center;">Slot</th>{headers}</tr></thead>'
        f'<tbody>{"".join(rows_html)}</tbody>'
        "</table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)
