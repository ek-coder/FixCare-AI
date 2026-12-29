"""Page 4: Waiting List Management."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import postgres
from ui_styles import render_page_header


def render() -> None:
    render_page_header(
        "Waiting List Management",
        "Automatic promotion of waiting customers whenever a booked appointment is cancelled or vacated.",
    )

    waiting = postgres.get_waiting_list()
    available_slots = postgres.get_available_slots()

    c1, c2, c3 = st.columns(3)
    c1.metric("Total Waiting Pool", len(waiting))
    c2.metric("Promoted / Assigned", sum(1 for w in waiting if w["status"] == "assigned"))
    c3.metric("Still Waiting", sum(1 for w in waiting if w["status"] == "waiting"))

    df = pd.DataFrame(
        [
            {
                "Wait ID": w["wait_id"],
                "Customer": w["customer_name"],
                "Appliance": w["appliance"],
                "Issue": w["reported_issue"],
                "Landmark": w["landmark"],
                "Preferred Slot": w["preferred_slot"],
                "Status": w["status"].title(),
                "Assigned Technician": w["assigned_technician_id"] or "—",
                "Assigned Slot": w["assigned_slot"] or "—",
            }
            for w in waiting
        ]
    )
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.subheader("Open Technician Slots & Manual Allocation")
    if available_slots:
        st.info(f"Currently open time slots tomorrow: **{', '.join(available_slots)}**")
        selected_slot = st.selectbox("Select an open slot to assign the next waiting customer", available_slots)
        if st.button("Assign Next Waiting Customer to Selected Slot", type="primary"):
            tech = postgres.find_available_technician_for_slot(selected_slot)
            if tech:
                assigned = postgres.allocate_waiting_customer_to_slot(tech["technician_id"], selected_slot)
                if assigned:
                    st.success(
                        f"Assigned **{assigned['wait_id']} ({assigned['customer_name']})** to "
                        f"**{tech['name']}** at **{selected_slot}**."
                    )
                    st.rerun()
                else:
                    st.warning("No waiting customers remaining in queue.")
            else:
                st.error("Selected slot is no longer available.")
    else:
        st.warning("All technician slots are currently occupied.")
