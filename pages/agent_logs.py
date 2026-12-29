"""Page 6: Agent Execution Logs & LangSmith Observability Traces."""

from __future__ import annotations

import streamlit as st

from graph.workflow import run_customer_interaction
from ui_cache import cached_agent_logs, invalidate_data_caches
from ui_styles import render_page_header


def render() -> None:
    render_page_header(
        "Agent Logs & Observability Traces",
        "Inspect MongoDB transcripts, structured JSON extractions, NLU engines, and LangSmith traces.",
        badge_text="LangSmith + MongoDB",
    )

    col_btn1, col_btn2 = st.columns(2)
    with col_btn1:
        if st.button("Generate Successful Trace Sample (C001)", use_container_width=True, type="primary"):
            run_customer_interaction(
                customer_id="C001",
                call_response="1",
                detail_input="Mera fridge thanda nahi kar raha hai. Ghar ke paas City Mall hai. Kal 10 AM aa jana.",
            )
            invalidate_data_caches()
            st.success("Successful execution trace logged.")
            st.rerun()
    with col_btn2:
        if st.button("Generate Controlled Failure Trace Sample (C005)", use_container_width=True):
            run_customer_interaction(
                customer_id="C005",
                call_response="1",
                detail_input="Test controlled validation error",
                simulate_failure=True,
            )
            invalidate_data_caches()
            st.warning("Controlled validation failure trace logged with safe human handoff recovery.")
            st.rerun()

    st.markdown("---")
    logs, responses = cached_agent_logs()
    if not logs:
        st.info("No agent execution logs recorded yet. Use the Call Simulator or buttons above to generate traces.")
    else:
        success_logs = [l for l in logs if l.get("execution_status") == "success"]
        failed_logs = [l for l in logs if l.get("execution_status") != "success"]

        t1, t2 = st.columns(2)
        with t1:
            st.markdown("#### Successful Execution Trace")
            if success_logs:
                s = success_logs[0]
                st.success(
                    f"**Customer:** {s.get('customer_id')} · **Decision:** `{s.get('decision')}`  \n"
                    f"**NLU Engine:** `{s.get('nlu_engine', 'local-nlu-fallback')}`  \n"
                    f"**Trace ID:** `{s.get('langsmith_run_id')}`"
                )
            else:
                st.caption("No successful trace recorded yet.")
        with t2:
            st.markdown("#### Controlled Failure & Recovery Trace")
            if failed_logs:
                f = failed_logs[0]
                st.error(
                    f"**Customer:** {f.get('customer_id')} · **Status:** `{f.get('execution_status')}`  \n"
                    f"**Error:** {f.get('error_message')}  \n"
                    f"**Trace ID:** `{f.get('langsmith_run_id')}`"
                )
            else:
                st.caption("Click 'Generate Controlled Failure Trace Sample' above to inspect error recovery.")

        st.markdown("### MongoDB Interaction Documents")
        for idx, doc in enumerate(logs):
            status_tag = doc.get("execution_status", "success")
            engine_tag = doc.get("nlu_engine", "local-nlu-fallback")
            title = (
                f"[{doc.get('created_at', '')[:19]}] {doc.get('customer_id')} · "
                f"Decision: {doc.get('decision')} · Engine: {engine_tag} · Status: {status_tag}"
            )
            with st.expander(title, expanded=(idx == 0)):
                st.markdown(f"**Reason:** {doc.get('reason')}")
                st.markdown(
                    f"**LangSmith Run ID:** `{doc.get('langsmith_run_id')}` · "
                    f"[Open Trace]({doc.get('langsmith_url')})"
                )
                if doc.get("error_message"):
                    st.error(f"Captured Error: {doc.get('error_message')}")
                c_left, c_right = st.columns(2)
                with c_left:
                    st.markdown("**Transcript**")
                    for line in doc.get("transcript", []):
                        st.write(f"- {line}")
                with c_right:
                    st.markdown("**Extracted JSON**")
                    st.json(doc.get("extracted_data") or {})

    with st.expander("PostgreSQL Call Response Audit Log"):
        if responses:
            st.dataframe(responses, use_container_width=True)
        else:
            st.caption("No call responses logged yet.")
