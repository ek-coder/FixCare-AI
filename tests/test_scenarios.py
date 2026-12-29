"""Automated verification suite for FixCare AI multi-agent scheduling and edge cases."""

from __future__ import annotations

import pytest

from database import mongodb, postgres
from database.seed_data import reset_and_seed
from graph.workflow import run_customer_interaction
from rag.retriever import get_retriever


@pytest.fixture(autouse=True)
def clean_db():
    """Reset PostgreSQL and MongoDB to clean baseline before each test."""
    reset_and_seed()
    yield


def test_scenario_1_presses_7_invalid_input_requests_retry():
    res = run_customer_interaction("C001", call_response="7")
    assert res["appointment_status"] == "invalid_input"
    assert res["decision"] == "retry_requested"
    assert res["retry_count"] == 1
    assert "Press 1 to confirm" in res["transcript"][-1]
    responses = postgres.get_call_responses("C001")
    assert len(responses) == 1
    assert responses[0]["parsed_action"] == "invalid_input"


def test_scenario_2_no_answer_saves_unanswered_status():
    res = run_customer_interaction("C002", call_response="No answer")
    assert res["appointment_status"] == "unanswered"
    assert res["decision"] == "unanswered"
    visit = postgres.get_customer_visit("C002")
    assert visit is not None
    assert visit["status"] == "unanswered"


def test_scenario_3_confirms_then_unavailable_handles_rescheduling():
    first = run_customer_interaction("C004", call_response="1", detail_input="AC low cooling at 11 AM")
    assert first["appointment_status"] == "confirmed"

    second = run_customer_interaction(
        "C004",
        call_response="1",
        detail_input="Actually I won't be home at 11 AM, I am not available. Please reschedule to 03:00 PM.",
    )
    assert second["appointment_status"] == "rescheduled"
    assert second["assigned_slot"] == "03:00 PM"
    visit = postgres.get_customer_visit("C004")
    assert visit is not None
    assert visit["status"] == "rescheduled"
    assert visit["time_slot"] == "03:00 PM"


def test_scenario_4_after_lunch_maybe_requests_clarification():
    res = run_customer_interaction(
        "C007",
        call_response="3",
        detail_input="Come sometime after lunch, maybe.",
    )
    assert res["needs_clarification"] is True
    assert res["extracted_details"]["time_ambiguous"] is True
    assert res["extracted_details"]["preferred_time"] == "Unclear"
    assert res["appointment_status"] == "clarification_needed"
    assert res["human_handoff"] is True


def test_scenario_5_requested_slot_full_offers_alternatives():
    # 12:00 PM is fully booked across all 3 technicians (C007, C008, C009)
    res = run_customer_interaction(
        "C010",
        call_response="3",
        detail_input="Please reschedule my washing machine to 12:00 PM.",
    )
    assert res["decision"] == "slot_full_alternatives_offered"
    assert len(res["available_alternatives"]) > 0
    assert "12:00 PM" not in res["available_alternatives"]
    assert "03:00 PM" in res["available_alternatives"]


def test_scenario_6_burning_smell_triggers_urgent_human_handoff():
    res = run_customer_interaction(
        "C003",
        call_response="1",
        detail_input="Mera fridge mein se burning smell aa rahi hai and sparks!",
    )
    assert res["extracted_details"]["urgent"] is True
    assert res["human_handoff"] is True
    assert res["handoff_priority"] == "high"
    assert res["decision"] == "human_handoff"

    if mongodb.check_connection():
        handoffs = mongodb.get_human_handoff_cases()
        assert any(h["customer_id"] == "C003" and h["priority"] == "high" for h in handoffs)


def test_scenario_7_unknown_repair_cost_no_invented_price_human_handoff():
    res = run_customer_interaction(
        "C006",
        call_response="1",
        detail_input="Keep 11:00 AM.",
        question_input="How much will my specific compressor repair cost?",
    )
    rag = res["rag_response"]
    assert rag["found"] is False
    assert "don't have that information" in rag["answer"].lower()
    assert res["human_handoff"] is True
    assert res["decision"] == "human_handoff"


def test_scenario_8_do_not_call_again_stops_future_calls():
    first = run_customer_interaction("C008", call_response="Do not call again")
    assert first["appointment_status"] == "do_not_call"

    visit = postgres.get_customer_visit("C008")
    assert visit is not None
    assert visit["do_not_call"] is True

    second = run_customer_interaction("C008", call_response="1")
    assert second["decision"] == "do_not_call_blocked"


def test_bilingual_hindi_extraction_and_rag_pricing():
    res = run_customer_interaction(
        "C001",
        call_response="1",
        detail_input="Mera fridge thanda nahi kar raha hai. Ghar ke paas City Mall hai. Kal 10 baje aa jana.",
        question_input="What is the AC inspection charge?",
    )
    ext = res["extracted_details"]
    assert ext["appliance"] == "Refrigerator"
    assert ext["problem"] == "Not cooling"
    assert ext["landmark"] == "City Mall"
    assert ext["preferred_time"] == "10:00 AM"
    assert ext["language"] in ("Hindi", "Hinglish")
    assert "₹499" in res["rag_response"]["answer"]


def test_cancellation_allocates_waiting_list_and_db_prevents_double_booking():
    res = run_customer_interaction("C002", call_response="2")
    assert res["decision"] == "cancelled"
    assert res["waiting_allocated"] is not None
    assert res["waiting_allocated"]["wait_id"] == "W001"
    assert res["waiting_allocated"]["assigned_slot"] == "10:00 AM"

    # Attempt to double-book the exact same technician+date+slot directly in PostgreSQL
    conflict = postgres.assign_schedule_slot(
        technician_id=res["waiting_allocated"]["assigned_technician_id"],
        time_slot="10:00 AM",
        appliance="Television",
        booking_status="confirmed",
        decision_reason="Conflict test",
        customer_id="C009",
    )
    assert conflict is False


def test_controlled_failure_trace_recovery():
    res = run_customer_interaction(
        "C005",
        call_response="1",
        detail_input="Simulated invalid schema check",
        simulate_failure=True,
    )
    assert res["execution_status"] == "failed_recovered"
    assert res["human_handoff"] is True
    assert res["decision"] == "human_handoff"
    assert "ValidationError" in (res.get("error_message") or "")
