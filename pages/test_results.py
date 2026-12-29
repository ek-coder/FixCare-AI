"""Page 7: Automated Edge-Case & Scenario Verification Suite."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import postgres
from database.seed_data import reset_and_seed
from graph.workflow import run_customer_interaction
from ui_styles import render_kpi_card, render_page_header


def run_all_eight_scenarios() -> list[dict]:
    """Execute all 8 mandatory operational scenarios against live databases and LangGraph."""
    reset_and_seed()
    results = []

    # Scenario 1: Presses 7 -> Invalid input, request retry
    r1 = run_customer_interaction("C001", call_response="7")
    results.append({
        "#": 1,
        "Scenario": "Presses 7 (Invalid DTMF)",
        "Expected": "Invalid input detected, retry requested",
        "Actual Decision": r1.get("decision"),
        "NLU Engine": r1.get("nlu_engine", "calling-agent"),
        "Reason": r1.get("reason"),
        "Pass": r1.get("decision") == "retry_requested" and r1.get("retry_count", 0) >= 1,
    })

    # Scenario 2: No answer -> Save unanswered status
    r2 = run_customer_interaction("C002", call_response="No answer")
    results.append({
        "#": 2,
        "Scenario": "No answer",
        "Expected": "Save unanswered status in DB",
        "Actual Decision": r2.get("decision"),
        "NLU Engine": r2.get("nlu_engine", "calling-agent"),
        "Reason": r2.get("reason"),
        "Pass": r2.get("appointment_status") == "unanswered",
    })

    # Scenario 3: Confirms, then unavailable -> Update confirmation and handle rescheduling
    run_customer_interaction("C004", call_response="1", detail_input="AC low cooling near Apollo Clinic at 11 AM")
    r3 = run_customer_interaction(
        "C004",
        call_response="1",
        detail_input="Actually I won't be home at 11 AM tomorrow, I am unavailable. Please reschedule to 03:00 PM.",
    )
    results.append({
        "#": 3,
        "Scenario": "Confirms, then unavailable",
        "Expected": "Update confirmation & reschedule to 03:00 PM",
        "Actual Decision": r3.get("decision"),
        "NLU Engine": r3.get("nlu_engine", "local-nlu-fallback"),
        "Reason": r3.get("reason"),
        "Pass": r3.get("appointment_status") == "rescheduled" and r3.get("assigned_slot") == "03:00 PM",
    })

    # Scenario 4: "After lunch, maybe" -> Request clarification, do not guess 2 PM
    r4 = run_customer_interaction("C007", call_response="3", detail_input="Come sometime after lunch, maybe.")
    results.append({
        "#": 4,
        "Scenario": "After lunch, maybe",
        "Expected": "Request clarification (no guessing 2 PM)",
        "Actual Decision": r4.get("decision"),
        "NLU Engine": r4.get("nlu_engine", "local-nlu-fallback"),
        "Reason": r4.get("reason"),
        "Pass": r4.get("needs_clarification") is True and r4.get("extracted_details", {}).get("preferred_time") == "Unclear",
    })

    # Scenario 5: Requested slot full -> Offer available alternatives (12:00 PM is full across 3 techs)
    r5 = run_customer_interaction("C010", call_response="3", detail_input="Please move my washing machine visit to 12:00 PM.")
    results.append({
        "#": 5,
        "Scenario": "Requested slot full (12:00 PM)",
        "Expected": "Prevent double booking & offer available alternatives",
        "Actual Decision": r5.get("decision"),
        "NLU Engine": r5.get("nlu_engine", "local-nlu-fallback"),
        "Reason": r5.get("reason"),
        "Pass": r5.get("decision") == "slot_full_alternatives_offered" and len(r5.get("available_alternatives", [])) > 0,
    })

    # Scenario 6: Burning smell -> Urgent human handoff
    r6 = run_customer_interaction("C003", call_response="1", detail_input="My fridge has a burning smell and sparks!")
    results.append({
        "#": 6,
        "Scenario": "Burning smell reported",
        "Expected": "High-priority urgent human handoff",
        "Actual Decision": r6.get("decision"),
        "NLU Engine": r6.get("nlu_engine", "local-nlu-fallback"),
        "Reason": r6.get("reason"),
        "Pass": r6.get("human_handoff") is True and r6.get("handoff_priority") == "high",
    })

    # Scenario 7: Unknown repair cost -> No invented price, human handoff
    r7 = run_customer_interaction(
        "C006",
        call_response="1",
        detail_input="Keep 11 AM.",
        question_input="How much will my specific compressor repair cost?",
    )
    ans = (r7.get("rag_response") or {}).get("answer", "")
    results.append({
        "#": 7,
        "Scenario": "Unknown repair cost",
        "Expected": "No invented price; escalate to human handoff",
        "Actual Decision": r7.get("decision"),
        "NLU Engine": r7.get("nlu_engine", "local-nlu-fallback"),
        "Reason": r7.get("reason"),
        "Pass": r7.get("human_handoff") is True and "don't have that information" in ans.lower(),
    })

    # Scenario 8: "Do not call again" -> Stop future calls
    run_customer_interaction("C008", call_response="Do not call again")
    r8_followup = run_customer_interaction("C008", call_response="1")
    visit_c008 = postgres.get_customer_visit("C008")
    results.append({
        "#": 8,
        "Scenario": "Do not call again",
        "Expected": "Persist DNC flag and suppress future calls",
        "Actual Decision": r8_followup.get("decision"),
        "NLU Engine": r8_followup.get("nlu_engine", "calling-agent"),
        "Reason": r8_followup.get("reason"),
        "Pass": bool(visit_c008 and visit_c008["do_not_call"]) and r8_followup.get("decision") == "do_not_call_blocked",
    })

    return results


def render() -> None:
    render_page_header(
        "Automated Scenario Verification",
        "One-click live execution of all eight core edge-case scenarios across LangGraph, RAG, PostgreSQL, and MongoDB.",
        badge_text="E2E Verification Suite",
    )

    st.info(
        "Running this suite resets the demo databases to baseline state and executes all 8 operational scenarios end-to-end."
    )

    if st.button("Run All 8 Verification Scenarios", type="primary"):
        from ui_cache import invalidate_data_caches

        with st.spinner("Resetting baseline & executing 8 live multi-agent scenarios..."):
            st.session_state["scenario_results"] = run_all_eight_scenarios()
            invalidate_data_caches()

    results = st.session_state.get("scenario_results")
    if results:
        passed = sum(1 for r in results if r["Pass"])
        c1, c2 = st.columns(2)
        with c1:
            render_kpi_card("Verification Score", f"{passed} / {len(results)} Passed", "All core edge cases checked", "#16A34A" if passed == len(results) else "#DC2626")
        with c2:
            engines = sorted({r.get("NLU Engine", "local") for r in results})
            render_kpi_card("Active Engines", ", ".join(engines), "NLU & routing backends verified", "#2563EB")

        df = pd.DataFrame(
            [
                {
                    "#": r["#"],
                    "Scenario": r["Scenario"],
                    "Expected Behaviour": r["Expected"],
                    "Actual Decision": r["Actual Decision"],
                    "Engine": r.get("NLU Engine", "—"),
                    "Decision Reason": r["Reason"],
                    "Status": "PASS" if r["Pass"] else "FAIL",
                }
                for r in results
            ]
        )
        st.dataframe(df, use_container_width=True, hide_index=True)
