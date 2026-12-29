"""Page 3: Tomorrow's Technician Schedule."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import postgres
from ui_cache import cached_schedule_and_techs
from ui_styles import render_page_header, render_technician_calendar


def render() -> None:
    tomorrow = postgres.get_tomorrow_date().strftime("%A, %d %b %Y")
    render_page_header(
        "Tomorrow's Technician Schedule",
        "Conflict-free technician timetable enforced by PostgreSQL uniqueness constraints.",
        badge_text=f"Calendar: {tomorrow}",
    )

    schedule, techs = cached_schedule_and_techs()
    slots = postgres.STANDARD_SLOTS

    st.markdown('<div class="ops-panel-title">Visual Technician Calendar</div>', unsafe_allow_html=True)
    render_technician_calendar(schedule, techs, slots)

    st.markdown("---")
    st.markdown('<div class="ops-panel-title">Detailed Assignment Ledger & Export</div>', unsafe_allow_html=True)

    df = pd.DataFrame(
        [
            {
                "Technician": f"{r['technician_name']} ({r['technician_id']})",
                "Time Slot": r["time_slot"],
                "Assigned ID": r["customer_id"] or r["wait_id"],
                "Customer Name": r["customer_name"] or r["waiting_customer_name"] or "—",
                "Appliance": r["appliance"],
                "Booking Status": r["booking_status"].replace("_", " ").title(),
                "Decision Reason": r["decision_reason"],
            }
            for r in schedule
        ]
    )

    if not df.empty:
        st.dataframe(df, use_container_width=True, hide_index=True)
        csv_bytes = df.to_csv(index=False).encode("utf-8")
        st.download_button(
            "Download Tomorrow's Technician Schedule (CSV)",
            data=csv_bytes,
            file_name="fixcare_tomorrow_schedule.csv",
            mime="text/csv",
            type="primary",
        )
    else:
        st.info("No technician slots currently scheduled.")

    with st.expander("PostgreSQL Schedule Query & Double-Booking Constraint"):
        st.code(
            """SELECT fs.technician_id, t.name AS technician_name, fs.visit_date, fs.time_slot,
       COALESCE(fs.customer_id, fs.wait_id) AS assigned_id, fs.appliance,
       fs.booking_status, fs.decision_reason
FROM final_schedule fs
JOIN technicians t ON fs.technician_id = t.technician_id
WHERE fs.visit_date = CURRENT_DATE + INTERVAL '1 day'
ORDER BY fs.technician_id, fs.time_slot;

-- Database-level uniqueness guard preventing double booking:
-- CONSTRAINT uq_technician_date_slot UNIQUE (technician_id, visit_date, time_slot)""",
            language="sql",
        )
