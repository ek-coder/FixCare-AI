"""Page 3: Tomorrow's Technician Schedule."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import postgres
from ui_styles import render_page_header


def render() -> None:
    render_page_header(
        "Tomorrow's Technician Schedule",
        "Deterministic technician slot assignments enforced by PostgreSQL uniqueness constraints.",
    )

    schedule = postgres.get_final_schedule()
    techs = postgres.get_technicians()
    slots = postgres.STANDARD_SLOTS

    # Card-based per-technician breakdown matching operational dispatch view
    cols = st.columns(len(techs))
    for idx, tech in enumerate(techs):
        with cols[idx]:
            st.markdown(f"### {tech['name']}")
            st.caption(f"ID: `{tech['technician_id']}` · Specialty: {tech['specialty']}")
            tech_rows = [r for r in schedule if r["technician_id"] == tech["technician_id"]]
            row_by_slot = {r["time_slot"]: r for r in tech_rows}
            for slot in slots:
                item = row_by_slot.get(slot)
                if item:
                    cust_label = item["customer_id"] or item["wait_id"]
                    name_label = item["customer_name"] or item["waiting_customer_name"] or ""
                    status = item["booking_status"].replace("_", " ").title()
                    st.markdown(
                        f"""
                        <div class="kpi-card" style="padding: 0.7rem 0.9rem; margin-bottom: 0.5rem;">
                            <div class="kpi-label">{slot} · {status}</div>
                            <div style="font-weight:700; color:#0F172A;">{cust_label} · {item['appliance']}</div>
                            <div class="kpi-sub">{name_label} — {item['decision_reason']}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        f"""
                        <div class="kpi-card" style="border-top-color:#CBD5E1; padding: 0.65rem 0.9rem; margin-bottom: 0.5rem; opacity:0.75;">
                            <div class="kpi-label">{slot}</div>
                            <div style="font-weight:600; color:#64748B;">Available Slot</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

    st.markdown("---")
    st.subheader("Full Schedule Table & Export")

    df = pd.DataFrame(
        [
            {
                "Technician": f"{r['technician_name']} ({r['technician_id']})",
                "Time Slot": r["time_slot"],
                "Assigned Customer": r["customer_id"] or r["wait_id"],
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
