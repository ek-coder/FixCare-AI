"""Automated tests for sequential Interactive Call flow and core decision rules."""

from __future__ import annotations

import pytest

from database import postgres
from database.seed_data import reset_and_seed
from graph.workflow import (
    process_customer_message,
    run_customer_interaction,
    start_interactive_call,
)


@pytest.fixture(autouse=True)
def clean_db():
    reset_and_seed()
    yield


def test_interactive_confirm_multi_turn():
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
    assert state["call_status"] == "completed"
    assert state["final_decision"] == "confirmed"
    assert state["customer_details"]["landmark"] == "City Mall"

    visit = postgres.get_customer_visit("C001")
    assert visit is not None
    assert visit["status"] == "confirmed"


def test_rule_1_faq_question_never_overwrites_registered_appliance():
    # Interactive multi-turn test
    state = start_interactive_call("C001")
    process_customer_message(state, "Yes, please confirm.")
    rag_turn = process_customer_message(state, "What is the AC inspection charge?")
    assert "₹499" in rag_turn["response"]
    assert state["customer_details"]["appliance"] == "Refrigerator"

    # Direct workflow test
    res = run_customer_interaction(
        "C001",
        call_response="1",
        detail_input="Confirm my fridge visit.",
        question_input="What is the AC inspection charge?",
    )
    assert res["extracted_details"]["appliance"] == "Refrigerator"
    assert "₹499" in res["rag_response"]["answer"]


def test_rule_2_rescheduling_requires_new_time_or_retains_existing():
    # Pressing 3 and asking to keep existing slot must NOT mark as rescheduled
    res = run_customer_interaction("C001", call_response="3", detail_input="Keep my existing slot")
    assert res["decision"] == "retained_existing_slot"
    assert res["appointment_status"] == "confirmed"
    visit = postgres.get_customer_visit("C001")
    assert visit is not None
    assert visit["status"] == "confirmed"
    assert visit["time_slot"] == "10:00 AM"

    # Interactive test: vague/empty reschedule asks for new time, then keeping existing slot retains it
    state = start_interactive_call("C002")
    t1 = process_customer_message(state, "3")
    assert state["call_status"] == "awaiting_slot"
    assert "reschedule" in t1["response"].lower()

    process_customer_message(state, "Actually keep my existing slot")
    assert state["final_decision"] == "retained_existing_slot"
    assert state["call_status"] == "completed"


def test_rule_3_atomic_availability_prevents_double_booking():
    # 12:00 PM is full across all 3 technicians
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


def test_interactive_vague_afternoon_then_exact_slot():
    state = start_interactive_call("C007")
    t1 = process_customer_message(state, "Actually, afternoon mein possible hai?")
    assert state["call_status"] == "awaiting_clarification"
    assert "exact" in t1["response"].lower() or "1-hour" in t1["response"].lower()

    process_customer_message(state, "03:00 PM")
    assert state["call_status"] == "completed"
    assert state["final_decision"] == "rescheduled"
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
