"""Page 1: Operations Overview Dashboard."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import postgres
from ui_styles import (
    render_kpi_card,
    render_page_header,
    render_technician_calendar,
    status_badge,
)


def _status_chip(status: str, count: int) -> str:
    return (
        '<span style="display:inline-flex;align-items:center;gap:6px;white-space:nowrap;">'
        f'{status_badge(status)}<strong>{count}</strong>'
        "</span>"
    )


def render() -> None:
    tomorrow = postgres.get_tomorrow_date().strftime("%A, %d %b %Y")
    render_page_header(
        "Operations Overview",
        "Real-time multi-agent appointment confirmation, safety triage, and technician dispatch status.",
        badge_text=f"Dispatch: {tomorrow}",
    )

    metrics = postgres.get_overview_metrics()

    # Row 1 KPIs
    r1 = st.columns(4)
    with r1[0]:
        render_kpi_card("Total Booked Visits", metrics["total_visits"], "Tomorrow's dispatch queue", "#1D4ED8")
    with r1[1]:
        render_kpi_card("Confirmed Visits", metrics["confirmed"], "Verified & dispatch-ready", "#16A34A")
    with r1[2]:
        render_kpi_card("Cancelled Visits", metrics["cancelled"], "Freed for waiting list", "#64748B")
    with r1[3]:
        render_kpi_card("Rescheduled Visits", metrics["rescheduled"], "Moved to updated slot", "#4F46E5")

    # Row 2 KPIs
    r2 = st.columns(4)
    with r2[0]:
        render_kpi_card("Unanswered Calls", metrics["unanswered"], "Awaiting follow-up", "#D97706")
    with r2[1]:
        render_kpi_card("Human Review Cases", metrics["human_review"], "Urgent or unclear triage", "#DC2626")
    with r2[2]:
        render_kpi_card(
            "Waiting Customers",
            metrics["waiting_remaining"],
            f"{metrics['waiting_assigned']} promoted to open slots",
            "#0D9488",
        )
    with r2[3]:
        render_kpi_card(
            "Technician Utilization",
            f"{metrics['utilization_pct']}%",
            f"{metrics['scheduled_slots']} / {metrics['total_capacity']} daily slots filled",
            "#2563EB",
        )

    # Status breakdown strip with non-wrapping badge+count chips
    chips = "".join(
        [
            _status_chip("confirmed", metrics["confirmed"]),
            _status_chip("booked", metrics["booked_pending"]),
            _status_chip("rescheduled", metrics["rescheduled"]),
            _status_chip("unanswered", metrics["unanswered"]),
            _status_chip("human_handoff", metrics["human_review"]),
            _status_chip("cancelled", metrics["cancelled"]),
        ]
    )
    st.markdown(
        f"""
        <div class="ops-panel" style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px;">
            <div style="font-weight:700;color:#0F172A;">Appointment Status Mix</div>
            <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">
                {chips}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Full-width visual calendar avoids column clipping at 1280px viewports
    st.markdown('<div class="ops-panel-title">Tomorrow\'s Technician Calendar</div>', unsafe_allow_html=True)
    schedule = postgres.get_final_schedule()
    techs = postgres.get_technicians()
    render_technician_calendar(schedule, techs, postgres.STANDARD_SLOTS)

    st.markdown("---")
    st.markdown('<div class="ops-panel-title">Customer Visit Roster</div>', unsafe_allow_html=True)
    visits = postgres.get_all_customers_with_visits()
    roster_df = pd.DataFrame(
        [
            {
                "ID": v["customer_id"],
                "Customer": v["name"],
                "Appliance": v["appliance"],
                "Reported Issue": v["reported_issue"],
                "Landmark": v["landmark"],
                "Slot": v["time_slot"],
                "Status": v["status"].replace("_", " ").title(),
                "DNC": "Yes" if v["do_not_call"] else "No",
            }
            for v in visits
        ]
    )
    st.dataframe(roster_df, use_container_width=True, hide_index=True)
