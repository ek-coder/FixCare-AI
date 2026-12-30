"""Agent 1: Calling Agent for outbound call simulation and DTMF/intent routing."""

from __future__ import annotations

import re
from typing import Any, Dict

from langsmith import traceable

from database import postgres
from graph.state import AgentState

GREETING_PROMPT = (
    "Hello! This is FixCare. Press 1 to confirm tomorrow's visit, "
    "2 to cancel, or 3 to reschedule."
)

DNC_PHRASES = (
    "do not call",
    "do not call again",
    "don't call",
    "dont call",
    "stop calling",
    "stop calls",
    "remove my number",
    "unsubscribe",
    "dnc",
    "call mat karo",
    "mat call karo",
    "dobara call mat",
    "कॉल मत",
    "फोन मत",
    "दोबारा कॉल",
    "कॉल मत करना",
)

NO_ANSWER_PHRASES = (
    "no answer",
    "no_answer",
    "unanswered",
    "didn't pick up",
    "not reachable",
    "missed",
    "voicemail",
)


@traceable(name="calling_agent")
def run_calling_agent(state: AgentState) -> Dict[str, Any]:
    """Process initial customer call response, enforce DNC, and route workflow."""
    customer_id = state["customer_id"]
    visit_info = state.get("visit_info") or postgres.get_customer_visit(customer_id)
    if not visit_info:
        return {
            "execution_status": "error",
            "error_message": f"Customer {customer_id} not found",
            "decision": "error",
            "reason": f"Customer record {customer_id} missing",
            "next_step": "record_outcome",
        }

    transcript = list(state.get("transcript") or [])
    if not transcript:
        transcript.append(f"AI Calling Agent: {GREETING_PROMPT}")

    # Enforce Do-Not-Call suppression before placing/processing any call
    if visit_info.get("do_not_call"):
        msg = "Call suppressed: customer previously requested Do Not Call."
        transcript.append(f"System: {msg}")
        return {
            "visit_info": visit_info,
            "customer_name": visit_info["name"],
            "visit_id": visit_info["visit_id"],
            "booked_appliance": visit_info["appliance"],
            "booked_time_slot": visit_info["time_slot"],
            "transcript": transcript,
            "appointment_status": "do_not_call",
            "decision": "do_not_call_blocked",
            "reason": "Future calls suppressed per customer Do-Not-Call preference",
            "human_handoff": False,
            "next_step": "record_outcome",
        }

    raw_input = (state.get("call_response") or "").strip()
    lower = raw_input.lower()
    visit_id = visit_info["visit_id"]
    retry_count = int(state.get("retry_count") or 0)

    if raw_input:
        transcript.append(f"Customer: {raw_input}")

    # 1. Check Do Not Call request
    if any(phrase in lower for phrase in DNC_PHRASES):
        reply = "Understood. We have added your number to our Do Not Call list and will stop future calls."
        transcript.append(f"AI Calling Agent: {reply}")
        postgres.set_do_not_call(customer_id, True)
        postgres.update_visit_status(visit_id, "do_not_call", notes="Customer requested Do Not Call")
        postgres.release_customer_slots(customer_id)
        postgres.log_call_response(customer_id, visit_id, raw_input, "DNC", "do_not_call", reply)
        return {
            "visit_info": visit_info,
            "customer_name": visit_info["name"],
            "visit_id": visit_id,
            "booked_appliance": visit_info["appliance"],
            "booked_time_slot": visit_info["time_slot"],
            "transcript": transcript,
            "appointment_status": "do_not_call",
            "decision": "do_not_call",
            "reason": "Customer requested Do Not Call; future calls stopped",
            "human_handoff": False,
            "next_step": "record_outcome",
        }

    # 2. Check No Answer
    if any(phrase in lower for phrase in NO_ANSWER_PHRASES) or lower == "":
        reply = "No answer from customer. Marked appointment as unanswered for follow-up."
        transcript.append(f"System: {reply}")
        postgres.update_visit_status(visit_id, "unanswered", notes="Customer did not answer outbound call")
        postgres.log_call_response(customer_id, visit_id, raw_input or "No answer", "NO_ANSWER", "unanswered", reply)
        return {
            "visit_info": visit_info,
            "customer_name": visit_info["name"],
            "visit_id": visit_id,
            "booked_appliance": visit_info["appliance"],
            "booked_time_slot": visit_info["time_slot"],
            "transcript": transcript,
            "appointment_status": "unanswered",
            "decision": "unanswered",
            "reason": "No answer; unanswered status saved",
            "human_handoff": False,
            "next_step": "record_outcome",
        }

    # 3. Press 1 -> Confirm
    if lower == "1" or re.match(r"^1\b", lower) or any(w in lower for w in ("confirm", "haan", "yes")):
        reply = "Thank you for confirming. Let me collect a few details about your appliance."
        transcript.append(f"AI Calling Agent: {reply}")
        postgres.log_call_response(customer_id, visit_id, raw_input, "1", "confirm", reply)
        return {
            "visit_info": visit_info,
            "customer_name": visit_info["name"],
            "visit_id": visit_id,
            "booked_appliance": visit_info["appliance"],
            "booked_time_slot": visit_info["time_slot"],
            "transcript": transcript,
            "appointment_status": "confirming",
            "human_handoff": False,
            "next_step": "detail_agent",
        }

    # 4. Press 2 -> Cancel
    if lower == "2" or re.match(r"^2\b", lower) or "cancel" in lower:
        reply = "We have received your cancellation request. Updating our schedule now."
        transcript.append(f"AI Calling Agent: {reply}")
        postgres.log_call_response(customer_id, visit_id, raw_input, "2", "cancel", reply)
        return {
            "visit_info": visit_info,
            "customer_name": visit_info["name"],
            "visit_id": visit_id,
            "booked_appliance": visit_info["appliance"],
            "booked_time_slot": visit_info["time_slot"],
            "transcript": transcript,
            "appointment_status": "cancelled",
            "human_handoff": False,
            "next_step": "decision_agent",
        }

    # 5. Press 3 -> Reschedule
    if lower == "3" or re.match(r"^3\b", lower) or "reschedule" in lower or "change time" in lower:
        reply = "Sure, let's reschedule your visit. Please tell me your preferred time slot tomorrow and any appliance details."
        transcript.append(f"AI Calling Agent: {reply}")
        postgres.log_call_response(customer_id, visit_id, raw_input, "3", "reschedule", reply)
        return {
            "visit_info": visit_info,
            "customer_name": visit_info["name"],
            "visit_id": visit_id,
            "booked_appliance": visit_info["appliance"],
            "booked_time_slot": visit_info["time_slot"],
            "transcript": transcript,
            "appointment_status": "rescheduling",
            "human_handoff": False,
            "next_step": "detail_agent",
        }

    # 6. Invalid input (e.g., Presses 7) -> Request retry
    retry_count += 1
    reply = (
        f"Invalid input '{raw_input}'. Please try again: "
        "Press 1 to confirm tomorrow's visit, 2 to cancel, or 3 to reschedule."
    )
    transcript.append(f"AI Calling Agent: {reply}")
    postgres.log_call_response(customer_id, visit_id, raw_input, raw_input[:20], "invalid_input", reply)
    return {
        "visit_info": visit_info,
        "customer_name": visit_info["name"],
        "visit_id": visit_id,
        "booked_appliance": visit_info["appliance"],
        "booked_time_slot": visit_info["time_slot"],
        "transcript": transcript,
        "appointment_status": "invalid_input",
        "decision": "retry_requested",
        "reason": f"Invalid DTMF input '{raw_input}'; requested retry",
        "retry_count": retry_count,
        "human_handoff": False,
        "next_step": "record_outcome",
    }
