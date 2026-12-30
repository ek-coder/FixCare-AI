"""Agent 3: Deterministic Scheduling & Decision Agent."""

from __future__ import annotations

from typing import Any, Dict, List

from langsmith import traceable

from database import postgres
from graph.state import AgentState


@traceable(name="decision_agent")
def run_decision_agent(state: AgentState) -> Dict[str, Any]:
    """Make deterministic scheduling decisions, prevent double booking, and allocate waiting list."""
    customer_id = state["customer_id"]
    visit_info = postgres.get_customer_visit(customer_id) or state.get("visit_info")
    if not visit_info:
        return {
            "decision": "error",
            "reason": f"Visit record not found for {customer_id}",
            "next_step": "record_outcome",
        }

    visit_id = visit_info["visit_id"]
    booked_slot = visit_info["time_slot"]
    booked_appliance = visit_info["appliance"]
    extracted = dict(state.get("extracted_details") or {})
    rag_response = dict(state.get("rag_response") or {})
    transcript = list(state.get("transcript") or [])
    current_status = state.get("appointment_status") or "booked"

    appliance = extracted.get("appliance") or booked_appliance
    problem = extracted.get("problem") or visit_info.get("reported_issue")

    # 1. Urgent safety escalation (e.g., burning smell / smoke / spark)
    if extracted.get("urgent"):
        postgres.update_visit_status(
            visit_id,
            status="human_handoff",
            appliance=appliance,
            reported_issue=problem,
            urgent=True,
            notes="Urgent safety hazard escalated to human review",
        )
        # Keep technician slot marked human_handoff or assign safety hold so no double booking occurs
        freed = postgres.release_customer_slots(customer_id)
        tech_id = freed[0]["technician_id"] if freed else None
        if tech_id:
            postgres.assign_schedule_slot(
                technician_id=tech_id,
                time_slot=booked_slot,
                appliance=appliance,
                booking_status="human_handoff",
                decision_reason="Urgent safety hazard reported; held for priority human review",
                customer_id=customer_id,
            )
        reason = "Burning smell or electrical hazard reported; immediate human safety review required"
        transcript.append(f"AI Decision Agent: Escalated ({reason})")
        return {
            "appointment_status": "human_handoff",
            "decision": "human_handoff",
            "reason": reason,
            "human_handoff": True,
            "handoff_priority": "high",
            "assigned_technician_id": tech_id,
            "assigned_slot": booked_slot,
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    # 2. Unknown answer / unquoted repair cost from RAG -> Human handoff (never invent price)
    if rag_response.get("human_handoff"):
        postgres.update_visit_status(
            visit_id,
            status="human_handoff",
            appliance=appliance,
            reported_issue=problem,
            notes="Escalated: question outside knowledge base (no invented pricing)",
        )
        reason = rag_response.get("reason") or "Question outside knowledge base; escalated to support"
        transcript.append(f"AI Decision Agent: Escalated ({reason})")
        return {
            "appointment_status": "human_handoff",
            "decision": "human_handoff",
            "reason": reason,
            "human_handoff": True,
            "handoff_priority": "normal",
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    # 3. Ambiguous time preference ("after lunch, maybe") -> Request clarification / human review
    if extracted.get("time_ambiguous"):
        postgres.update_visit_status(
            visit_id,
            status="clarification_needed",
            appliance=appliance,
            reported_issue=problem,
            notes="Time preference unclear; awaiting exact slot",
        )
        reason = "Time preference unclear; clarification or human review required"
        transcript.append(f"AI Decision Agent: {reason}")
        return {
            "appointment_status": "clarification_needed",
            "decision": "clarification_needed",
            "reason": reason,
            "human_handoff": True,
            "handoff_priority": "normal",
            "needs_clarification": True,
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    # 4. Cancellation -> Release slot & automatically allocate waiting list customer
    if current_status == "cancelled":
        freed_slots = postgres.release_customer_slots(customer_id)
        postgres.update_visit_status(
            visit_id,
            status="cancelled",
            notes="Cancelled by customer; slot released",
        )
        allocated_wait = None
        if freed_slots:
            for freed in freed_slots:
                allocated_wait = postgres.allocate_waiting_customer_to_slot(
                    technician_id=freed["technician_id"],
                    time_slot=freed["time_slot"],
                )
                if allocated_wait:
                    break
        if allocated_wait:
            reason = (
                f"Customer requested cancellation; freed {allocated_wait['assigned_slot']} slot "
                f"assigned to waiting customer {allocated_wait['wait_id']} ({allocated_wait['customer_name']})"
            )
        else:
            reason = "Customer requested cancellation; technician slot released"
        transcript.append(f"AI Decision Agent: {reason}")
        return {
            "appointment_status": "cancelled",
            "decision": "cancelled",
            "reason": reason,
            "human_handoff": False,
            "waiting_allocated": allocated_wait,
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    # 5. Customer confirmed earlier or now says unavailable without providing a new time
    preferred_time = extracted.get("preferred_time")
    unavailable = bool(extracted.get("unavailable_for_slot"))
    if unavailable and (not preferred_time or preferred_time == booked_slot):
        alternatives = [s for s in postgres.get_available_slots() if s != booked_slot]
        postgres.update_visit_status(
            visit_id,
            status=visit_info.get("status", "booked"),
            appliance=appliance,
            reported_issue=problem,
            notes=f"Customer unavailable at {booked_slot}; awaiting alternative slot selection",
        )
        alt_text = ", ".join(alternatives) if alternatives else "No slots remaining tomorrow"
        reason = f"Customer unavailable at {booked_slot}; offered open alternatives ({alt_text})"
        transcript.append(f"AI Decision Agent: {reason}")
        return {
            "appointment_status": visit_info.get("status", "booked"),
            "decision": "reschedule_alternatives_offered",
            "reason": reason,
            "human_handoff": False,
            "available_alternatives": alternatives,
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    # 6. Rule 2: Rescheduling requires a new time (keep existing slot -> retain booking, not rescheduled)
    preferred_time = extracted.get("preferred_time")
    unavailable = bool(extracted.get("unavailable_for_slot"))
    keep_existing = bool(extracted.get("keep_existing_slot"))

    if current_status == "rescheduling":
        if keep_existing or (preferred_time == booked_slot and not unavailable):
            res_commit = postgres.commit_schedule_assignment(
                customer_id=customer_id,
                visit_id=visit_id,
                target_slot=booked_slot,
                appliance=appliance,
                reported_issue=problem,
                desired_status="confirmed",
                decision_reason=f"Retained existing {booked_slot} booking per customer request (no new slot selected)",
                booked_slot=booked_slot,
            )
            tech = res_commit["technician"]
            reason = res_commit.get("reason") or f"Retained existing {booked_slot} booking"
            transcript.append(f"AI Decision Agent: {reason}")
            return {
                "appointment_status": "confirmed",
                "decision": "retained_existing_slot",
                "reason": reason,
                "human_handoff": False,
                "assigned_technician_id": tech["technician_id"] if tech else None,
                "assigned_technician_name": tech["name"] if tech else None,
                "assigned_slot": booked_slot,
                "transcript": transcript,
                "next_step": "record_outcome",
            }
        if (not preferred_time or preferred_time == "Unclear") and not unavailable:
            reason = f"Rescheduling requires a new time slot; retaining {booked_slot} pending slot selection"
            transcript.append(f"AI Decision Agent: {reason}")
            return {
                "appointment_status": visit_info.get("status", "booked"),
                "decision": "clarification_needed",
                "reason": reason,
                "human_handoff": False,
                "needs_clarification": True,
                "available_alternatives": postgres.get_available_slots(),
                "transcript": transcript,
                "next_step": "record_outcome",
            }

    # 7. Confirm or Reschedule to target_slot using deterministic atomic availability transaction (Rule 3)
    target_slot = preferred_time if (preferred_time and preferred_time != "Unclear") else booked_slot
    is_reschedule = (target_slot != booked_slot) or unavailable
    desired_status = "rescheduled" if is_reschedule else "confirmed"

    commit_res = postgres.commit_schedule_assignment(
        customer_id=customer_id,
        visit_id=visit_id,
        target_slot=target_slot,
        appliance=appliance,
        reported_issue=problem,
        desired_status=desired_status,
        decision_reason="",
        booked_slot=booked_slot,
    )

    if not commit_res["assigned"]:
        alternatives: List[str] = [s for s in postgres.get_available_slots() if s != target_slot]
        prev_status = visit_info.get("status", "booked")
        is_invalid_slot = bool(commit_res.get("invalid_slot"))
        postgres.update_visit_status(
            visit_id,
            status=prev_status,
            appliance=appliance,
            reported_issue=problem,
            notes=f"Requested slot {target_slot} unavailable; offered {', '.join(alternatives)}",
        )
        alt_str = ", ".join(alternatives) if alternatives else "None available tomorrow"
        reason = (
            f"{target_slot} is outside our service slot hours; offered valid slots: {alt_str}"
            if is_invalid_slot
            else f"Requested slot {target_slot} is full; offered available alternatives: {alt_str}"
        )
        transcript.append(f"AI Decision Agent: {reason}")
        return {
            "appointment_status": prev_status,
            "decision": "slot_full_alternatives_offered",
            "reason": reason,
            "human_handoff": False,
            "available_alternatives": alternatives,
            "invalid_slot": is_invalid_slot,
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    tech = commit_res["technician"]
    reason = commit_res["reason"]
    old_freed = commit_res["freed_slots"]

    allocated_wait = None
    if old_freed:
        for freed in old_freed:
            if freed["time_slot"] != target_slot:
                allocated_wait = postgres.allocate_waiting_customer_to_slot(
                    technician_id=freed["technician_id"],
                    time_slot=freed["time_slot"],
                )
                if allocated_wait:
                    reason += f"; freed {freed['time_slot']} assigned to {allocated_wait['wait_id']}"
                    break

    transcript.append(f"AI Decision Agent: {reason}")
    return {
        "appointment_status": desired_status,
        "decision": desired_status,
        "reason": reason,
        "human_handoff": False,
        "assigned_technician_id": tech["technician_id"],
        "assigned_technician_name": tech["name"],
        "assigned_slot": target_slot,
        "waiting_allocated": allocated_wait,
        "transcript": transcript,
        "next_step": "record_outcome",
    }
