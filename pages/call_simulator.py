"""Page 2: Interactive Customer Call Simulator."""

from __future__ import annotations

import streamlit as st

from agents.calling_agent import GREETING_PROMPT
from graph.workflow import run_customer_interaction
from ui_cache import cached_customers_with_visits, invalidate_data_caches
from ui_styles import render_page_header, status_badge


def render() -> None:
    render_page_header(
        "Customer Call Simulator",
        "Interactive bilingual voice & DTMF simulation across Calling, Detail (RAG), and Decision agents.",
        badge_text="LangGraph Live Pipeline",
    )

    customers = cached_customers_with_visits()
    cust_map = {f"{c['customer_id']} · {c['name']} ({c['appliance']} @ {c['time_slot']})": c for c in customers}

    selected_label = st.selectbox("Select Booked Customer", list(cust_map.keys()))
    cust = cust_map[selected_label]

    # Customer appointment card
    st.markdown(
        f"""
        <div class="ops-panel" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
            <div>
                <div style="font-size:1.05rem;font-weight:700;color:#0F172A;">
                    {cust['customer_id']} · {cust['name']}
                </div>
                <div style="font-size:0.84rem;color:#475569;margin-top:2px;">
                    {cust['appliance']} · {cust['reported_issue']} · Landmark: <strong>{cust['landmark']}</strong> · Phone: {cust['phone']}
                </div>
            </div>
            <div style="display:flex;align-items:center;gap:10px;">
                <span style="background:#EFF6FF;color:#1E40AF;padding:0.25rem 0.7rem;border-radius:8px;font-weight:700;font-size:0.82rem;">
                    Slot: {cust['time_slot']}
                </span>
                {status_badge(cust['status'])}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if cust["do_not_call"]:
        st.warning("Customer opted into **Do Not Call**. Outbound call attempts will be suppressed automatically.")

    # Preset quick-test buttons
    st.markdown("**One-Click Test Scenarios:**")
    pcols = st.columns(5)
    if pcols[0].button("Confirm (Hindi)", use_container_width=True):
        st.session_state["sim_call_resp"] = "1"
        st.session_state["sim_detail"] = "Mera fridge thanda nahi kar raha hai. Ghar ke paas City Mall hai. Kal 11 baje aa jana."
        st.session_state["sim_question"] = ""
    if pcols[1].button("Cancel (2)", use_container_width=True):
        st.session_state["sim_call_resp"] = "2"
        st.session_state["sim_detail"] = ""
        st.session_state["sim_question"] = ""
    if pcols[2].button("Burning Smell", use_container_width=True):
        st.session_state["sim_call_resp"] = "1"
        st.session_state["sim_detail"] = "My fridge has a burning smell and smoke coming from the back!"
        st.session_state["sim_question"] = ""
    if pcols[3].button("Vague Time", use_container_width=True):
        st.session_state["sim_call_resp"] = "3"
        st.session_state["sim_detail"] = "Come sometime after lunch, maybe."
        st.session_state["sim_question"] = ""
    if pcols[4].button("FAQ / Price RAG", use_container_width=True):
        st.session_state["sim_call_resp"] = "1"
        st.session_state["sim_detail"] = "Please keep my booked slot."
        st.session_state["sim_question"] = "What is the AC inspection charge?"

    with st.form("call_simulator_form"):
        col_a, col_b = st.columns([1, 2])
        with col_a:
            call_response = st.text_input(
                "Step 1 · DTMF / Call Response",
                value=st.session_state.get("sim_call_resp", "1"),
                help="1 (Confirm), 2 (Cancel), 3 (Reschedule), 7 (Invalid), No answer, or Do not call again",
            )
            simulate_failure = st.checkbox(
                "Simulate validation error trace",
                value=False,
            )
        with col_b:
            detail_input = st.text_area(
                "Step 2 · Customer Appliance Details (Hindi / English / Hinglish)",
                value=st.session_state.get("sim_detail", ""),
                height=78,
                placeholder="e.g., Mera fridge thanda nahi kar raha hai. Ghar ke paas City Mall hai. Kal 03:00 PM aa jana.",
            )
            question_input = st.text_input(
                "Step 3 · Optional Customer Question (FAISS RAG)",
                value=st.session_state.get("sim_question", ""),
                placeholder="e.g., What appliances do you repair? / How much will my specific repair cost?",
            )

        submitted = st.form_submit_button("Execute Multi-Agent Call Simulation", type="primary", use_container_width=True)

    if submitted:
        with st.spinner("Running Calling → Detail (RAG) → Decision LangGraph workflow..."):
            result = run_customer_interaction(
                customer_id=cust["customer_id"],
                call_response=call_response,
                detail_input=detail_input,
                question_input=question_input,
                simulate_failure=simulate_failure,
            )
            invalidate_data_caches()
            st.session_state["last_sim_result"] = result

    result = st.session_state.get("last_sim_result")
    if result:
        st.markdown("---")
        # Visual 4-stage Agent Execution Pipeline
        is_handoff = bool(result.get("human_handoff"))
        used_detail = bool(result.get("extracted_details"))
        is_fail = result.get("execution_status") == "failed_recovered"
        nlu_engine = result.get("nlu_engine", "local-nlu-fallback")

        s1_cls = "pipe-step pipe-done"
        s2_cls = "pipe-step pipe-alert" if is_fail else ("pipe-step pipe-done" if used_detail else "pipe-step")
        s3_cls = "pipe-step pipe-active" if not is_fail else "pipe-step"
        s4_cls = "pipe-step pipe-alert" if is_handoff else "pipe-step pipe-done"

        st.markdown(
            f"""
            <div class="pipeline-wrap">
                <div class="{s1_cls}">
                    <div class="pipe-step-num">Step 1 · Agent 1</div>
                    <div class="pipe-step-title">Calling Agent</div>
                    <div class="pipe-step-meta">DTMF & DNC routing</div>
                </div>
                <div class="{s2_cls}">
                    <div class="pipe-step-num">Step 2 · Agent 2</div>
                    <div class="pipe-step-title">Detail Agent + RAG</div>
                    <div class="pipe-step-meta">Engine: <code>{nlu_engine}</code></div>
                </div>
                <div class="{s3_cls}">
                    <div class="pipe-step-num">Step 3 · Agent 3</div>
                    <div class="pipe-step-title">Decision Agent</div>
                    <div class="pipe-step-meta">Deterministic slot check</div>
                </div>
                <div class="{s4_cls}">
                    <div class="pipe-step-num">Step 4 · Persistence</div>
                    <div class="pipe-step-title">{'Human Handoff' if is_handoff else 'Schedule & Logs'}</div>
                    <div class="pipe-step-meta">PostgreSQL · MongoDB · LangSmith</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        res_left, res_right = st.columns([1.15, 1.0])
        with res_left:
            st.markdown('<div class="ops-panel-title">Interactive Call Transcript</div>', unsafe_allow_html=True)
            bubbles = []
            for line in result.get("transcript", []):
                if line.startswith("Customer"):
                    bubbles.append(f'<div class="chat-cust">{line}</div>')
                elif line.startswith("System"):
                    bubbles.append(f'<div class="chat-sys">{line}</div>')
                else:
                    bubbles.append(f'<div class="chat-ai">{line}</div>')
            st.markdown(f'<div class="chat-wrap">{"".join(bubbles)}</div>', unsafe_allow_html=True)

            if result.get("rag_response"):
                rag = result["rag_response"]
                st.write("")
                st.markdown("**FAISS Knowledge Base Response**")
                if rag.get("found"):
                    st.success(f"{rag.get('answer')} (Source: {', '.join(rag.get('sources', []))})")
                else:
                    st.warning(rag.get("answer"))

        with res_right:
            st.markdown('<div class="ops-panel-title">Decision & Extraction Output</div>', unsafe_allow_html=True)
            st.markdown(
                f"""
                <div class="ops-panel">
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.45rem;">
                        <strong>Decision: <code>{result.get('decision')}</code></strong>
                        {status_badge(result.get('appointment_status', 'booked'))}
                    </div>
                    <div style="font-size:0.88rem;color:#334155;"><strong>Reason:</strong> {result.get('reason')}</div>
                    <div style="font-size:0.82rem;color:#64748B;margin-top:0.35rem;">
                        NLU Engine: <code>{nlu_engine}</code> · Human Handoff: <code>{result.get('human_handoff')}</code>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if result.get("available_alternatives"):
                st.warning(f"**Available Alternative Slots:** {', '.join(result['available_alternatives'])}")
            if result.get("waiting_allocated"):
                w = result["waiting_allocated"]
                st.success(
                    f"**Waiting List Auto-Allocated:** {w['wait_id']} ({w['customer_name']}) → "
                    f"{w['assigned_technician_name']} at {w['assigned_slot']}"
                )
            st.markdown("**Extracted Structured JSON**")
            st.json(result.get("extracted_details") or {})
            st.caption(f"LangSmith Trace ID: `{result.get('langsmith_run_id')}`")
    else:
        st.markdown(f'<div class="chat-ai"><strong>AI Calling Agent (Ready):</strong> {GREETING_PROMPT}</div>', unsafe_allow_html=True)
