"""Page 5: Human Handoff & Safety Escalation Queue."""

from __future__ import annotations

import streamlit as st

from database import mongodb, postgres
from ui_cache import cached_handoff_cases, invalidate_data_caches
from ui_styles import render_kpi_card, render_page_header


def render() -> None:
    render_page_header(
        "Human Handoff Queue",
        "Priority safety escalations, ambiguous appointment preferences, and unquoted pricing inquiries.",
        badge_text="MongoDB Escalation Desk",
    )

    cases = cached_handoff_cases()
    open_cases = [c for c in cases if not c.get("resolved")]
    urgent_cases = [c for c in open_cases if (c.get("priority") or "").lower() in ("high", "urgent")]

    c1, c2, c3 = st.columns(3)
    with c1:
        render_kpi_card("Open Escalations", len(open_cases), "Awaiting supervisor action", "#DC2626")
    with c2:
        render_kpi_card("Urgent Safety Cases", len(urgent_cases), "Burning smell / electrical risk", "#B91C1C")
    with c3:
        render_kpi_card("Resolved Cases", len(cases) - len(open_cases), "Completed human reviews", "#16A34A")

    show_resolved = st.checkbox("Include resolved cases", value=True)
    visible_cases = cases if show_resolved else open_cases

    if not visible_cases:
        st.info(
            "No human handoff cases currently logged in MongoDB. "
            "Simulate a burning-smell hazard, ambiguous time ('after lunch, maybe'), or unknown repair cost in the Call Simulator."
        )
    else:
        for idx, case in enumerate(visible_cases):
            priority = (case.get("priority") or "normal").lower()
            is_urgent = priority in ("high", "urgent")
            card_cls = "handoff-card-urgent" if is_urgent else "handoff-card-normal"
            badge_label = "HIGH PRIORITY · SAFETY / URGENT" if is_urgent else "REVIEW REQUIRED"
            resolved_tag = " · RESOLVED" if case.get("resolved") else ""

            st.markdown(
                f"""
                <div class="{card_cls}">
                    <div style="font-size:0.76rem;font-weight:700;letter-spacing:0.05em;color:{'#991B1B' if is_urgent else '#1E40AF'};">
                        {badge_label}{resolved_tag}
                    </div>
                    <div style="font-size:1.05rem;font-weight:700;margin:0.2rem 0;color:#0F172A;">
                        Customer: {case.get('customer_id')} · {case.get('customer_name', '')} ({case.get('appliance', 'Unknown')})
                    </div>
                    <div style="font-size:0.9rem;color:#1E293B;"><strong>Issue:</strong> {case.get('issue')}</div>
                    <div style="font-size:0.86rem;color:#475569;"><strong>Reason:</strong> {case.get('reason')}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if not case.get("resolved"):
                with st.expander(f"Inspect & Resolve {case.get('customer_id')} (Case #{idx + 1})"):
                    st.json(case.get("extracted_data", {}))
                    note = st.text_input(
                        "Supervisor Resolution Note",
                        value="Contacted customer directly and scheduled appropriate action.",
                        key=f"note_{idx}_{case.get('customer_id')}",
                    )
                    if st.button("Mark Case Resolved", key=f"resolve_{idx}_{case.get('customer_id')}"):
                        mongodb.resolve_human_handoff(case["customer_id"], note)
                        if case.get("visit_id"):
                            postgres.update_visit_status(case["visit_id"], status="confirmed", notes=f"Human resolved: {note}")
                        invalidate_data_caches()
                        st.success(f"Case {case['customer_id']} marked resolved.")
                        st.rerun()
            elif case.get("resolution_note"):
                st.caption(f"Resolution note: {case['resolution_note']}")

    with st.expander("MongoDB Human Handoff Query"):
        st.code(
            """db.human_handoffs.find(
    {"resolved": false},
    {"_id": 0}
).sort({"priority": 1, "created_at": -1});""",
            language="javascript",
        )
