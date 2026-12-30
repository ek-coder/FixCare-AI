"""Automated tests for sequential Interactive Call flow, wrap-up, and core decision rules."""

from __future__ import annotations

import pytest

from database import postgres
from database.seed_data import reset_and_seed
from graph.workflow import (
    end_interactive_call,
    process_customer_message,
    run_customer_interaction,
    start_interactive_call,
)


@pytest.fixture(autouse=True)
def clean_db():
    reset_and_seed()
    yield


def test_interactive_confirm_multi_turn_with_wrap_up():
    state = start_interactive_call("C001")
    assert state["call_status"] == "connected"
    assert "Rahul" in state["messages"][0]["content"]

    t1 = process_customer_message(
        state, "Yes, please confirm. The refrigerator is still not cooling properly."
    )
    assert state["intent"] == "confirm"
    assert state["call_status"] == "awaiting_details"
    assert "landmark" in t1["response"].lower()

    t2 = process_customer_message(state, "Near City Mall")
    assert state["call_status"] == "wrap_up"
    assert state["final_decision"] == "confirmed"
    assert "anything else" in t2["response"].lower()
    assert state["customer_details"]["landmark"] == "City Mall"

    # Follow-up question answered seamlessly without ending the call or overwriting Refrigerator
    t3 = process_customer_message(state, "What is the AC inspection charge?")
    assert "₹499" in t3["response"]
    assert "anything else" in t3["response"].lower()
    assert state["call_status"] == "wrap_up"
    assert state["customer_details"]["appliance"] == "Refrigerator"

    # Closing reply cuts the call politely
    t4 = process_customer_message(state, "No, thank you! That's all.")
    assert state["call_status"] == "completed"
    assert "goodbye" in t4["response"].lower()

    visit = postgres.get_customer_visit("C001")
    assert visit is not None
    assert visit["status"] == "confirmed"


def test_rule_1_faq_question_never_overwrites_registered_appliance():
    state = start_interactive_call("C001")
    process_customer_message(state, "Yes, please confirm.")
    rag_turn = process_customer_message(state, "What is the AC inspection charge?")
    assert "₹499" in rag_turn["response"]
    assert state["customer_details"]["appliance"] == "Refrigerator"

    res = run_customer_interaction(
        "C001",
        call_response="1",
        detail_input="Confirm my fridge visit.",
        question_input="What is the AC inspection charge?",
    )
    assert res["extracted_details"]["appliance"] == "Refrigerator"
    assert "₹499" in res["rag_response"]["answer"]


def test_rule_2_rescheduling_requires_new_time_or_retains_existing():
    res = run_customer_interaction("C001", call_response="3", detail_input="Keep my existing slot")
    assert res["decision"] == "retained_existing_slot"
    assert res["appointment_status"] == "confirmed"
    visit = postgres.get_customer_visit("C001")
    assert visit is not None
    assert visit["status"] == "confirmed"
    assert visit["time_slot"] == "10:00 AM"

    state = start_interactive_call("C002")
    t1 = process_customer_message(state, "3")
    assert state["call_status"] == "awaiting_slot"
    assert "move" in t1["response"].lower() or "reschedule" in t1["response"].lower()

    t2 = process_customer_message(state, "Actually keep my existing slot")
    assert state["final_decision"] == "retained_existing_slot"
    assert state["call_status"] == "wrap_up"
    assert "anything else" in t2["response"].lower()

    end_interactive_call(state)
    assert state["call_status"] == "completed"


def test_rule_3_atomic_availability_prevents_double_booking():
    res = postgres.commit_schedule_assignment(
        customer_id="C010",
        visit_id="V010",
        target_slot="12:00 PM",
        appliance="Washing Machine",
        reported_issue="Door latch stuck",
        desired_status="rescheduled",
        decision_reason="Test full slot",
        booked_slot="02:00 PM",
    )
    assert res["assigned"] is False
    visit = postgres.get_customer_visit("C010")
    assert visit is not None
    assert visit["time_slot"] == "02:00 PM"


def test_interactive_vague_afternoon_then_exact_slot_and_wrap_up_question():
    state = start_interactive_call("C007")
    t1 = process_customer_message(state, "Actually, afternoon mein possible hai?")
    assert state["call_status"] == "awaiting_clarification"
    assert "exact" in t1["response"].lower() or "1-hour" in t1["response"].lower()

    t2 = process_customer_message(state, "03:00 PM")
    assert state["call_status"] == "wrap_up"
    assert state["final_decision"] == "rescheduled"
    assert "anything else" in t2["response"].lower()

    # Hinglish follow-up question + polite Hindi/Hinglish close
    t3 = process_customer_message(state, "Inspection charge kitna hai?")
    assert "₹" in t3["response"]
    assert state["call_status"] == "wrap_up"

    t4 = process_customer_message(state, "Bas itna hi, shukriya!")
    assert state["call_status"] == "completed"
    assert "shukriya" in t4["response"].lower() or "bye" in t4["response"].lower()

    visit = postgres.get_customer_visit("C007")
    assert visit is not None
    assert visit["time_slot"] == "03:00 PM"


def test_interactive_burning_smell_and_dnc():
    s_urgent = start_interactive_call("C003")
    process_customer_message(s_urgent, "AC se ajeeb burning smell aa rahi hai.")
    assert s_urgent["call_status"] == "human_handoff"
    assert s_urgent["human_handoff"] is True

    s_dnc = start_interactive_call("C008")
    process_customer_message(s_dnc, "Please don't call me again.")
    assert s_dnc["call_status"] == "dnc_blocked"
    visit = postgres.get_customer_visit("C008")
    assert visit is not None
    assert visit["do_not_call"] is True


def test_reschedule_accuracy_slot_validation_and_question_phrasing():
    # 1. Question-form reschedule ('Can I reschedule to 03:00 PM?') must NOT trigger RAG human handoff
    s_q = start_interactive_call("C006")
    r_q = process_customer_message(s_q, "Can I reschedule to 03:00 PM?")
    assert s_q["human_handoff"] is False
    assert s_q["final_decision"] == "rescheduled"
    assert s_q["assigned_slot"] == "03:00 PM"
    assert s_q["assigned_technician_name"] == "Suresh Kumar"  # Preserves T002 continuity
    assert "03:00 PM" in r_q["response"]

    # 2. Out-of-hours slot ('05:00 PM') must NOT be hallucinated or committed; preserves booked status
    s_bad = start_interactive_call("C001")
    r_bad = process_customer_message(s_bad, "Move to 05:00 PM")
    assert s_bad["call_status"] == "awaiting_slot"
    assert "10:00 AM" in r_bad["response"] or "02:00 PM" in r_bad["response"]
    v_c001 = postgres.get_customer_visit("C001")
    assert v_c001 is not None and v_c001["status"] == "booked" and v_c001["time_slot"] == "10:00 AM"

    # 3. 'Make it 04:00 PM instead of 10:00 AM' extracts 04:00 PM cleanly
    process_customer_message(s_bad, "Make it 04:00 PM instead of 10:00 AM")
    assert s_bad["final_decision"] == "rescheduled"
    assert s_bad["assigned_slot"] == "04:00 PM"
    v_c001_after = postgres.get_customer_visit("C001")
    assert v_c001_after is not None and v_c001_after["time_slot"] == "04:00 PM" and v_c001_after["status"] == "rescheduled"

