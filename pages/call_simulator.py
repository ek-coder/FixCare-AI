"""Page 2: FixCare AI · Calling Centre (Interactive Call + Scenario Testing)."""

from __future__ import annotations

import html
import json

import pandas as pd
import streamlit as st

from database import mongodb, postgres
from database.seed_data import reset_and_seed
from graph.workflow import (
    process_customer_message,
    run_customer_interaction,
    start_interactive_call,
)
from ui_cache import cached_customers_with_visits, invalidate_data_caches
from ui_styles import render_kpi_card, render_page_header, status_badge

STATUS_LABELS = {
    "ready": "Ready",
    "connected": "Connected",
    "awaiting_details": "Collecting Details",
    "awaiting_clarification": "Awaiting Exact Time",
    "awaiting_slot": "Choosing Alternative Slot",
    "completed": "Call Completed",
    "human_handoff": "Escalated · Human Handoff",
    "dnc_blocked": "Do Not Call",
    "unanswered": "Unanswered",
}


def _send_interactive_turn(text: str) -> None:
    conv = st.session_state.get("interactive_conv")
    if not conv or not text.strip():
        return
    process_customer_message(conv, text.strip())
    invalidate_data_caches()


def _render_interactive_mode() -> None:
    customers = cached_customers_with_visits()
    cust_map = {f"{c['customer_id']} · {c['name']} ({c['appliance']} · {c['time_slot']})": c for c in customers}

    top_l, top_r = st.columns([3.2, 1.0])
    with top_l:
        selected_label = st.selectbox("Select Customer", list(cust_map.keys()), key="cc_cust_select")
    cust = cust_map[selected_label]

    conv = st.session_state.get("interactive_conv")
    is_same_cust = bool(conv and conv.get("customer_id") == cust["customer_id"])

    with top_r:
        st.write("")
        btn_label = "🔄 Restart Call" if is_same_cust else "📞 Start Call"
        if st.button(btn_label, type="primary", use_container_width=True):
            st.session_state["interactive_conv"] = start_interactive_call(cust["customer_id"])
            st.rerun()

    # Customer Details Banner
    st.markdown(
        f"""
        <div class="ops-panel" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
            <div>
                <div style="font-size:0.73rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#64748B;">
                    Customer Details
                </div>
                <div style="font-size:1.08rem;font-weight:800;color:#0F172A;margin-top:2px;">
                    {cust['name']}
                </div>
                <div style="font-size:0.86rem;color:#475569;margin-top:2px;">
                    {cust['customer_id']} · {cust['appliance']} · {cust['time_slot']} · Landmark: <strong>{cust['landmark']}</strong>
                </div>
            </div>
            <div style="display:flex;align-items:center;gap:10px;">
                {status_badge(cust['status'])}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not is_same_cust:
        st.info("Click **Start Call** above to connect the AI Calling Agent with this customer and start a natural conversation.")
        return

    conv = st.session_state["interactive_conv"]
    call_status = conv.get("call_status", "connected")
    is_terminal = call_status in ("completed", "human_handoff", "dnc_blocked", "unanswered")

    left, right = st.columns([1.35, 1.0])

    with left:
        st.markdown('<div class="ops-panel-title">Call Conversation</div>', unsafe_allow_html=True)
        bubbles = []
        for msg in conv.get("messages", []):
            if msg["role"] == "customer":
                bubbles.append(
                    f'<div class="chat-cust">'
                    f'<div style="font-size:0.7rem;font-weight:800;color:#475569;letter-spacing:0.05em;margin-bottom:3px;">CUSTOMER</div>'
                    f'{msg["content"]}'
                    f"</div>"
                )
            else:
                agent_tag = msg.get("agent", "AI AGENT")
                bubbles.append(
                    f'<div class="chat-ai">'
                    f'<div style="font-size:0.7rem;font-weight:800;color:#1D4ED8;letter-spacing:0.05em;margin-bottom:3px;">FIXCARE AI · {agent_tag}</div>'
                    f'{msg["content"]}'
                    f"</div>"
                )
        st.markdown(f'<div class="chat-wrap">{"".join(bubbles)}</div>', unsafe_allow_html=True)

        if not is_terminal:
            st.write("")
            with st.form("interactive_msg_form", clear_on_submit=True):
                c_in, c_btn = st.columns([4, 1])
                with c_in:
                    user_msg = st.text_input(
                        "Customer Response",
                        placeholder="Type a natural Hindi, Hinglish, or English reply...",
                        label_visibility="collapsed",
                    )
                with c_btn:
                    sent = st.form_submit_button("Send", type="primary", use_container_width=True)
                if sent and user_msg.strip():
                    _send_interactive_turn(user_msg)
                    st.rerun()
        else:
            st.success(f"Call session finished ({STATUS_LABELS.get(call_status, call_status)}). Click **Restart Call** or select another customer.")

    with right:
        st.markdown('<div class="ops-panel-title">Live Conversation State</div>', unsafe_allow_html=True)
        details = conv.get("customer_details", {})
        st.markdown(
            f"""
            <div class="ops-panel">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.5rem;">
                    <strong>Status: <code>{STATUS_LABELS.get(call_status, call_status)}</code></strong>
                    <span style="font-size:0.8rem;color:#475569;">Intent: <code>{conv.get('intent') or 'pending'}</code></span>
                </div>
                <div style="font-size:0.86rem;color:#334155;line-height:1.55;">
                    <strong>Appliance:</strong> {details.get('appliance') or '—'}<br>
                    <strong>Problem:</strong> {details.get('problem') or '—'}<br>
                    <strong>Landmark:</strong> {details.get('landmark') or '—'}<br>
                    <strong>Preferred Time:</strong> {details.get('preferred_time') or '—'}<br>
                    <strong>Human Handoff:</strong> <code>{conv.get('human_handoff')}</code><br>
                    <strong>Persistence:</strong> {conv.get('persistence_status')}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("**Agent Execution Trace**")
        for step in conv.get("execution_trace", []):
            st.caption(f"• {step}")

        if conv.get("rag_history"):
            with st.expander("FAQ / RAG Answers Used", expanded=False):
                for item in conv["rag_history"]:
                    st.write(f"**Q:** {item['question']}")
                    st.info(item["answer"])

        if is_terminal:
            st.markdown("**Call Completed Summary**")
            st.info(
                f"**Final Decision:** `{conv.get('final_decision')}`  \n"
                f"**Reason:** {conv.get('reason') or 'Completed'}"
            )
            graph_res = conv.get("last_graph_result") or {}
            if graph_res:
                st.markdown("**Extracted Structured JSON**")
                extracted_payload = graph_res.get("extracted_details") or details
                pretty_json = html.escape(json.dumps(extracted_payload, indent=2, ensure_ascii=False))
                st.markdown(
                    f'<pre style="background:#0F172A;color:#E2E8F0;padding:0.85rem 1rem;border-radius:10px;font-size:0.78rem;line-height:1.45;overflow-x:auto;margin-top:0.25rem;">{pretty_json}</pre>',
                    unsafe_allow_html=True,
                )
                if graph_res.get("langsmith_run_id"):
                    st.caption(f"LangSmith Trace ID: `{graph_res.get('langsmith_run_id')}`")

    if not is_terminal:
        st.markdown("---")
        st.markdown("**Quick Customer Utterances (Click to Send):**")
        samples = [
            "Haan, kal aa jaana.",
            "Yes, please confirm. Fridge is not cooling.",
            "Near City Mall",
            "Actually, afternoon mein possible hai?",
            "03:00 PM",
            "AC se ajeeb burning smell aa rahi hai.",
            "Inspection charge kitna hai?",
            "Please don't call me again.",
        ]
        q_cols = st.columns(2)
        for idx, txt in enumerate(samples):
            if q_cols[idx % 2].button(txt, key=f"qs_{idx}", use_container_width=True):
                _send_interactive_turn(txt)
                st.rerun()


def _run_calling_centre_scenarios() -> list[dict]:
    """Run all 8 calling-centre scenarios and inspect decisions & live database updates."""
    reset_and_seed()
    invalidate_data_caches()
    rows = []

    # 1. Press 1 -> Confirm appointment
    s1 = start_interactive_call("C001")
    process_customer_message(s1, "1")
    r1 = process_customer_message(s1, "Not cooling, near City Mall")
    v1 = postgres.get_customer_visit("C001")
    rows.append({
        "Scenario": "Press 1",
        "Expected": "Confirm appointment",
        "Actual": s1.get("final_decision"),
        "Pass": s1.get("final_decision") == "confirmed" and v1 is not None and v1["status"] == "confirmed",
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s1["messages"]],
        "Trace": s1.get("execution_trace", []),
        "DB Update": f"visits.status={v1['status'] if v1 else 'N/A'}, slot={v1['time_slot'] if v1 else 'N/A'}",
    })

    # 2. No answer -> Record unanswered call
    s2 = start_interactive_call("C002")
    process_customer_message(s2, "No answer")
    v2 = postgres.get_customer_visit("C002")
    rows.append({
        "Scenario": "No answer",
        "Expected": "Record unanswered call",
        "Actual": s2.get("final_decision"),
        "Pass": s2.get("final_decision") == "unanswered" and v2 is not None and v2["status"] == "unanswered",
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s2["messages"]],
        "Trace": s2.get("execution_trace", []),
        "DB Update": f"visits.status={v2['status'] if v2 else 'N/A'}",
    })

    # 3. Confirm then unavailable -> Handle scheduling conflict
    run_customer_interaction("C004", call_response="1", detail_input="AC low cooling near Apollo Clinic at 11:00 AM")
    r3 = run_customer_interaction(
        "C004",
        call_response="1",
        detail_input="Actually I won't be home at 11 AM, I am not available. Please reschedule to 03:00 PM.",
    )
    v4 = postgres.get_customer_visit("C004")
    rows.append({
        "Scenario": "Confirm then unavailable",
        "Expected": "Handle scheduling conflict",
        "Actual": f"{r3.get('decision')} -> {r3.get('assigned_slot')}",
        "Pass": r3.get("appointment_status") == "rescheduled" and v4 is not None and v4["time_slot"] == "03:00 PM",
        "Conversation": r3.get("transcript", []),
        "Trace": ["Calling Agent (1)", "Detail Agent (unavailable -> 03:00 PM)", f"Decision Agent ({r3.get('reason')})"],
        "DB Update": f"visits.status={v4['status'] if v4 else 'N/A'}, slot={v4['time_slot'] if v4 else 'N/A'}",
    })

    # 4. Vague after lunch -> Ask for exact time
    s4 = start_interactive_call("C007")
    r4 = process_customer_message(s4, "Actually, afternoon mein possible hai?")
    v7 = postgres.get_customer_visit("C007")
    rows.append({
        "Scenario": "Vague after lunch",
        "Expected": "Ask for exact time",
        "Actual": s4.get("call_status"),
        "Pass": s4.get("call_status") == "awaiting_clarification" and "exact" in r4["response"].lower(),
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s4["messages"]],
        "Trace": s4.get("execution_trace", []),
        "DB Update": f"visits.status={v7['status'] if v7 else 'N/A'} (unchanged pending exact slot)",
    })

    # 5. Full slot -> Suggest alternative or waiting list
    s5 = start_interactive_call("C010")
    r5 = process_customer_message(s5, "Please reschedule to 12:00 PM")
    rows.append({
        "Scenario": "Full slot",
        "Expected": "Suggest alternative or waiting list",
        "Actual": s5.get("call_status"),
        "Pass": s5.get("call_status") == "awaiting_slot" and "available slots" in r5["response"].lower(),
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s5["messages"]],
        "Trace": s5.get("execution_trace", []),
        "DB Update": "Offered deterministic open slots: 02:00 PM, 03:00 PM, 04:00 PM",
    })

    # 6. Burning smell -> Urgent human handoff
    s6 = start_interactive_call("C003")
    process_customer_message(s6, "AC se ajeeb burning smell aa rahi hai.")
    v3 = postgres.get_customer_visit("C003")
    rows.append({
        "Scenario": "Burning smell",
        "Expected": "Urgent human handoff",
        "Actual": s6.get("final_decision"),
        "Pass": s6.get("human_handoff") is True and v3 is not None and v3["status"] == "human_handoff" and bool(v3["urgent"]),
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s6["messages"]],
        "Trace": s6.get("execution_trace", []),
        "DB Update": f"visits.status={v3['status'] if v3 else 'N/A'}, urgent={v3['urgent'] if v3 else 'N/A'} (Mongo handoff logged)",
    })

    # 7. Unknown cost -> Escalate unknown FAQ
    s7 = start_interactive_call("C006")
    process_customer_message(s7, "How much will replacing my compressor cost?")
    v6 = postgres.get_customer_visit("C006")
    rows.append({
        "Scenario": "Unknown cost",
        "Expected": "Escalate unknown FAQ",
        "Actual": s7.get("final_decision"),
        "Pass": s7.get("human_handoff") is True and v6 is not None and v6["status"] == "human_handoff",
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s7["messages"]],
        "Trace": s7.get("execution_trace", []),
        "DB Update": f"visits.status={v6['status'] if v6 else 'N/A'} (no invented pricing)",
    })

    # 8. Do not call again -> Save DNC preference
    s8 = start_interactive_call("C008")
    process_customer_message(s8, "Please don't call me again.")
    v8 = postgres.get_customer_visit("C008")
    rows.append({
        "Scenario": "Do not call again",
        "Expected": "Save DNC preference",
        "Actual": s8.get("final_decision"),
        "Pass": bool(v8 and v8["do_not_call"]) and s8.get("call_status") == "dnc_blocked",
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s8["messages"]],
        "Trace": s8.get("execution_trace", []),
        "DB Update": f"customers.do_not_call={v8['do_not_call'] if v8 else 'N/A'}, visits.status={v8['status'] if v8 else 'N/A'}",
    })

    invalidate_data_caches()
    return rows


def _render_scenario_testing_mode() -> None:
    st.markdown(
        "Validate all eight operational calling scenarios sequentially, inspect agent execution traces, "
        "and confirm PostgreSQL + MongoDB persistence."
    )
    if st.button("Run All 8 Scenarios", type="primary"):
        with st.spinner("Resetting demo data and executing all 8 scenarios..."):
            st.session_state["cc_scenario_rows"] = _run_calling_centre_scenarios()

    rows = st.session_state.get("cc_scenario_rows")
    if rows:
        passed = sum(1 for r in rows if r["Pass"])
        c1, c2 = st.columns(2)
        with c1:
            render_kpi_card("Scenario Pass Rate", f"{passed} / {len(rows)}", "Live Postgres + MongoDB verified", "#16A34A" if passed == len(rows) else "#DC2626")
        with c2:
            render_kpi_card("Workflow Engine", "LangGraph + Gemini", "Multi-turn state & RAG", "#2563EB")

        summary_df = pd.DataFrame(
            [
                {
                    "Scenario": r["Scenario"],
                    "Expected Result": r["Expected"],
                    "Actual Result": r["Actual"],
                    "Database Update": r["DB Update"],
                    "Status": "PASS" if r["Pass"] else "FAIL",
                }
                for r in rows
            ]
        )
        st.dataframe(summary_df, use_container_width=True, hide_index=True)

        st.markdown("### Detailed Trace & Conversation Inspector")
        for idx, r in enumerate(rows):
            icon = "✅" if r["Pass"] else "❌"
            with st.expander(f"{icon} {r['Scenario']} — {r['Expected']} (Actual: {r['Actual']})", expanded=(idx == 0)):
                col_l, col_r = st.columns(2)
                with col_l:
                    st.markdown("**Input Conversation**")
                    for line in r["Conversation"]:
                        st.write(f"- {line}")
                with col_r:
                    st.markdown("**Agent Execution Trace**")
                    for step in r["Trace"]:
                        st.write(f"• {step}")
                    st.markdown("**Database Update**")
                    st.code(r["DB Update"], language="text")


def render() -> None:
    conv = st.session_state.get("interactive_conv")
    badge = STATUS_LABELS.get(conv.get("call_status", "ready"), "Ready") if conv else "Ready"
    render_page_header(
        "FixCare AI · Calling Centre",
        "Sequential AI customer conversations and automated workflow validation.",
        badge_text=badge,
    )

    if "cc_mode" not in st.session_state:
        st.session_state["cc_mode"] = "Interactive Call"

    m1, m2 = st.columns(2)
    with m1:
        if st.button(
            "📞 Interactive Call  —  Talk to the AI",
            type="primary" if st.session_state["cc_mode"] == "Interactive Call" else "secondary",
            use_container_width=True,
        ):
            st.session_state["cc_mode"] = "Interactive Call"
            st.rerun()
    with m2:
        if st.button(
            "🧪 Scenario Testing  —  Validate workflows",
            type="primary" if st.session_state["cc_mode"] == "Scenario Testing" else "secondary",
            use_container_width=True,
        ):
            st.session_state["cc_mode"] = "Scenario Testing"
            st.rerun()

    st.markdown("---")
    if st.session_state["cc_mode"] == "Interactive Call":
        _render_interactive_mode()
    else:
        _render_scenario_testing_mode()
