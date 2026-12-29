"""Page 2: Interactive Customer Call Simulator."""

from __future__ import annotations

import streamlit as st

from agents.calling_agent import GREETING_PROMPT
from database import postgres
from graph.workflow import run_customer_interaction
from ui_styles import render_page_header, status_badge


def render() -> None:
    render_page_header(
        "Customer Call Simulator",
        "Simulate bilingual Hindi & English voice/DTMF calls through the LangGraph Calling, Detail (RAG), and Decision agents.",
    )

    customers = postgres.get_all_customers_with_visits()
    cust_map = {f"{c['customer_id']} · {c['name']} ({c['appliance']} @ {c['time_slot']})": c for c in customers}

    selected_label = st.selectbox("Select Customer to Call", list(cust_map.keys()))
    cust = cust_map[selected_label]

    c1, c2, c3, c4 = st.columns(4)
    c1.markdown(f"**Appliance:** {cust['appliance']}")
    c2.markdown(f"**Booked Slot:** {cust['time_slot']}")
    c3.markdown(f"**Landmark:** {cust['landmark']}")
    c4.markdown(f"**Status:** {status_badge(cust['status'])}", unsafe_allow_html=True)

    if cust["do_not_call"]:
        st.warning("This customer has opted into **Do Not Call**. Outbound call attempts will be blocked automatically.")

    st.markdown(f'<div class="chat-ai"><strong>AI Calling Agent:</strong> {GREETING_PROMPT}</div>', unsafe_allow_html=True)

    # Preset quick-test buttons
    st.markdown("**Quick Simulation Presets:**")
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
        st.session_state["sim_detail"] = "Please keep the 10 AM slot."
        st.session_state["sim_question"] = "What is the AC inspection charge?"

    with st.form("call_simulator_form"):
        col_a, col_b = st.columns([1, 2])
        with col_a:
            call_response = st.text_input(
                "Step 1 · Customer DTMF / Initial Response",
                value=st.session_state.get("sim_call_resp", "1"),
                help="Enter 1 (Confirm), 2 (Cancel), 3 (Reschedule), 7 (Invalid), No answer, or Do not call again",
            )
            simulate_failure = st.checkbox(
                "Simulate controlled validation failure (observability test)",
                value=False,
            )
        with col_b:
            detail_input = st.text_area(
                "Step 2 · Customer Repair Details (Hindi / English / Hinglish)",
                value=st.session_state.get("sim_detail", ""),
                height=78,
                placeholder="e.g., Mera fridge thanda nahi kar raha hai. Ghar ke paas City Mall hai. Kal 03:00 PM aa jana.",
            )
            question_input = st.text_input(
                "Step 3 · Optional Customer Question (FAISS RAG)",
                value=st.session_state.get("sim_question", ""),
                placeholder="e.g., What appliances do you repair? / How much will my specific repair cost?",
            )

        submitted = st.form_submit_button("Run Multi-Agent Simulation", type="primary", use_container_width=True)

    if submitted:
        with st.spinner("Executing LangGraph multi-agent pipeline..."):
            result = run_customer_interaction(
                customer_id=cust["customer_id"],
                call_response=call_response,
                detail_input=detail_input,
                question_input=question_input,
                simulate_failure=simulate_failure,
            )
            st.session_state["last_sim_result"] = result

    result = st.session_state.get("last_sim_result")
    if result:
        st.markdown("---")
        st.subheader("Agent Execution Pipeline & Output")

        # Visual execution path
        is_handoff = bool(result.get("human_handoff"))
        used_detail = bool(result.get("extracted_details"))
        flow_html = '<span class="flow-node flow-done">1. Calling Agent</span> → '
        if used_detail:
            flow_html += '<span class="flow-node flow-done">2. Detail Agent + RAG</span> → '
        if result.get("execution_status") != "failed_recovered":
            flow_html += '<span class="flow-node flow-active">3. Decision Agent</span> → '
        if is_handoff:
            flow_html += '<span class="flow-node flow-alert">4. Human Handoff</span>'
        else:
            flow_html += '<span class="flow-node flow-done">4. Schedule & Logs Saved</span>'
        st.markdown(flow_html, unsafe_allow_html=True)
        st.write("")

        res_left, res_right = st.columns([1.15, 1.0])
        with res_left:
            st.markdown("**Simulated Call Transcript**")
            for line in result.get("transcript", []):
                if line.startswith("Customer"):
                    st.markdown(f'<div class="chat-cust">{line}</div>', unsafe_allow_html=True)
                elif line.startswith("System"):
                    st.markdown(f'<div class="chat-sys">{line}</div>', unsafe_allow_html=True)
                else:
                    st.markdown(f'<div class="chat-ai">{line}</div>', unsafe_allow_html=True)

            if result.get("rag_response"):
                rag = result["rag_response"]
                st.markdown("**RAG Knowledge Base Response**")
                if rag.get("found"):
                    st.success(f"{rag.get('answer')} (Source: {', '.join(rag.get('sources', []))})")
                else:
                    st.warning(rag.get("answer"))

        with res_right:
            st.markdown("**Decision Summary**")
            st.info(
                f"**Decision:** `{result.get('decision')}`  \n"
                f"**Status:** `{result.get('appointment_status')}`  \n"
                f"**Reason:** {result.get('reason')}  \n"
                f"**Human Handoff:** `{result.get('human_handoff')}`"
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
