"""Shared LangGraph AgentState schema for FixCare AI."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from typing_extensions import TypedDict


class AgentState(TypedDict, total=False):
    customer_id: str
    visit_info: Dict[str, Any]
    customer_name: str
    visit_id: str
    booked_appliance: str
    booked_time_slot: str
    call_response: str
    detail_input: str
    question_input: str
    transcript: List[str]
    extracted_details: Dict[str, Any]
    rag_response: Dict[str, Any]
    appointment_status: str
    decision: str
    reason: str
    human_handoff: bool
    handoff_priority: str
    assigned_technician_id: Optional[str]
    assigned_technician_name: Optional[str]
    assigned_slot: Optional[str]
    available_alternatives: List[str]
    waiting_allocated: Optional[Dict[str, Any]]
    retry_count: int
    needs_clarification: bool
    needs_detail_input: bool
    simulate_failure: bool
    nlu_engine: str
    execution_status: str
    error_message: Optional[str]
    langsmith_run_id: Optional[str]
    langsmith_url: Optional[str]
    async_mongo: bool
    next_step: str
