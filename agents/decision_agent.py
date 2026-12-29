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
    visit_info = state.get("visit_info") or postgres.get_customer_visit(customer_id)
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
        alternatives = postgres.get_available_slots()
        postgres.release_customer_slots(customer_id)
        postgres.update_visit_status(
            visit_id,
            status="rescheduled",
            appliance=appliance,
            reported_issue=problem,
            notes="Customer unavailable for original slot; alternatives offered",
        )
        alt_text = ", ".join(alternatives) if alternatives else "No slots remaining tomorrow"
        reason = f"Customer unavailable at {booked_slot}; released slot and offered alternatives ({alt_text})"
        transcript.append(f"AI Decision Agent: {reason}")
        return {
            "appointment_status": "rescheduled",
            "decision": "reschedule_alternatives_offered",
            "reason": reason,
            "human_handoff": False,
            "available_alternatives": alternatives,
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    # 6. Confirm or Reschedule to target_slot using deterministic technician availability
    target_slot = preferred_time if (preferred_time and preferred_time != "Unclear") else booked_slot
    is_reschedule = (current_status == "rescheduling") or (target_slot != booked_slot) or unavailable
    desired_status = "rescheduled" if is_reschedule else "confirmed"

    tech = postgres.find_available_technician_for_slot(
        time_slot=target_slot,
        appliance=appliance,
        exclude_customer_id=customer_id,
    )

    if tech is None:
        # Requested slot is full across all technicians -> offer deterministic alternatives
        alternatives: List[str] = [s for s in postgres.get_available_slots() if s != target_slot]
        if current_status == "confirming" and unavailable:
            postgres.release_customer_slots(customer_id)
        postgres.update_visit_status(
            visit_id,
            status="rescheduled",
            appliance=appliance,
            reported_issue=problem,
            notes=f"Requested slot {target_slot} full; offered {', '.join(alternatives)}",
        )
        alt_str = ", ".join(alternatives) if alternatives else "None available tomorrow"
        reason = f"Requested slot {target_slot} is full; offered available alternatives: {alt_str}"
        transcript.append(f"AI Decision Agent: {reason}")
        return {
            "appointment_status": "rescheduled",
            "decision": "slot_full_alternatives_offered",
            "reason": reason,
            "human_handoff": False,
            "available_alternatives": alternatives,
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    # Check if moving away from an earlier slot frees it up for waiting list
    old_freed = []
    if target_slot != booked_slot:
        old_freed = postgres.release_customer_slots(customer_id)

    reason = (
        f"Rescheduled to {target_slot} with {tech['name']} ({tech['technician_id']})"
        if is_reschedule
        else f"Customer available; confirmed {target_slot} with {tech['name']} ({tech['technician_id']})"
    )

    assigned = postgres.assign_schedule_slot(
        technician_id=tech["technician_id"],
        time_slot=target_slot,
        appliance=appliance,
        booking_status=desired_status,
        decision_reason=reason,
        customer_id=customer_id,
    )

    if not assigned:
        alternatives = [s for s in postgres.get_available_slots() if s != target_slot]
        reason = f"Slot {target_slot} lock conflict prevented double booking; alternatives: {', '.join(alternatives)}"
        transcript.append(f"AI Decision Agent: {reason}")
        return {
            "appointment_status": "rescheduled",
            "decision": "slot_full_alternatives_offered",
            "reason": reason,
            "human_handoff": False,
            "available_alternatives": alternatives,
            "transcript": transcript,
            "next_step": "record_outcome",
        }

    postgres.update_visit_status(
        visit_id,
        status=desired_status,
        time_slot=target_slot,
        appliance=appliance,
        reported_issue=problem,
        notes=reason,
    )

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
