"""Page 1: Overview Dashboard."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import postgres
from ui_styles import render_kpi_card, render_page_header


def render() -> None:
    render_page_header(
        "FixCare AI · Operations Overview",
        "Real-time multi-agent appointment confirmation, safety triage, and technician dispatch status for tomorrow.",
    )

    metrics = postgres.get_overview_metrics()
    tomorrow = postgres.get_tomorrow_date().strftime("%A, %d %b %Y")
    st.caption(f"Operational Dispatch Date: **{tomorrow}**")

    # 8 Core KPIs across two clean rows
    r1 = st.columns(4)
    with r1[0]:
        render_kpi_card("Total Booked Visits", metrics["total_visits"], "Tomorrow's customer queue", "#1E40AF")
    with r1[1]:
        render_kpi_card("Confirmed Visits", metrics["confirmed"], "Verified & ready for dispatch", "#16A34A")
    with r1[2]:
        render_kpi_card("Cancelled Visits", metrics["cancelled"], "Freed for waiting list", "#64748B")
    with r1[3]:
        render_kpi_card("Rescheduled Visits", metrics["rescheduled"], "Moved to new slot", "#4F46E5")

    r2 = st.columns(4)
    with r2[0]:
        render_kpi_card("Unanswered Calls", metrics["unanswered"], "Pending follow-up", "#D97706")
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

    st.markdown("---")
    left, right = st.columns([1.35, 1.0])

    with left:
        st.subheader("Tomorrow's Technician Schedule Snapshot")
        schedule = postgres.get_final_schedule()
        techs = postgres.get_technicians()
        slots = postgres.STANDARD_SLOTS

        grid = {t["name"]: {slot: "— Open —" for slot in slots} for t in techs}
        for row in schedule:
            tname = row["technician_name"]
            slot = row["time_slot"]
            if row.get("customer_id"):
                label = f"{row['customer_id']} · {row['appliance']} ({row['booking_status']})"
            elif row.get("wait_id"):
                label = f"{row['wait_id']} · {row['appliance']} (waitlist)"
            else:
                label = row["appliance"]
            if tname in grid and slot in grid[tname]:
                grid[tname][slot] = label

        matrix_df = pd.DataFrame.from_dict(grid, orient="index")[slots]
        matrix_df.index.name = "Technician"
        st.dataframe(matrix_df, use_container_width=True)

    with right:
        st.subheader("Customer Visit Roster")
        visits = postgres.get_all_customers_with_visits()
        roster_df = pd.DataFrame(
            [
                {
                    "ID": v["customer_id"],
                    "Customer": v["name"],
                    "Appliance": v["appliance"],
                    "Slot": v["time_slot"],
                    "Status": v["status"].replace("_", " ").title(),
                    "DNC": "Yes" if v["do_not_call"] else "No",
                }
                for v in visits
            ]
        )
        st.dataframe(roster_df, use_container_width=True, hide_index=True, height=340)
