"""LangGraph workflow orchestrating Calling, Detail, and Decision agents."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)

from agents.calling_agent import run_calling_agent
from agents.decision_agent import run_decision_agent
from agents.detail_agent import run_detail_agent
from database import mongodb
from graph.state import AgentState

if os.getenv("LANGCHAIN_API_KEY", "").strip():
    os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
    os.environ.setdefault("LANGCHAIN_PROJECT", "fixcare-ai-scheduling")


def _route_after_calling(state: AgentState) -> str:
    step = state.get("next_step", "record_outcome")
    if step == "detail_agent":
        return "detail_agent"
    if step == "decision_agent":
        return "decision_agent"
    return "record_outcome"


def _route_after_detail(state: AgentState) -> str:
    if state.get("execution_status") == "failed_recovered":
        return "record_outcome"
    return "decision_agent"


@traceable(name="record_outcome")
def record_outcome_node(state: AgentState) -> Dict[str, Any]:
    """Persist transcripts, extracted JSON, decision, and trace metadata into MongoDB."""
    customer_id = state["customer_id"]
    visit_id = state.get("visit_id")
    run_id = state.get("langsmith_run_id") or f"ls-run-{uuid.uuid4().hex[:12]}"
    project_name = os.getenv("LANGCHAIN_PROJECT", "fixcare-ai-scheduling")
    langsmith_url = state.get("langsmith_url") or (
        f"https://smith.langchain.com/o/default/projects/p/{project_name}/r/{run_id}"
    )

    rt = get_current_run_tree()
    if rt is not None and os.getenv("LANGCHAIN_API_KEY", "").strip():
        root_id = str(getattr(rt, "trace_id", None) or rt.id)
        run_id = root_id
        try:
            langsmith_url = rt.get_url() or langsmith_url
        except Exception:
            pass

    try:
        mongodb.save_interaction_log(
            customer_id=customer_id,
            visit_id=visit_id,
            transcript=state.get("transcript") or [],
            extracted_data=state.get("extracted_details") or {},
            decision=state.get("decision") or state.get("appointment_status") or "recorded",
            reason=state.get("reason") or "Interaction recorded",
            human_handoff=bool(state.get("human_handoff")),
            handoff_priority=state.get("handoff_priority")
            or ("high" if (state.get("extracted_details") or {}).get("urgent") else "normal"),
            execution_status=state.get("execution_status") or "success",
            langsmith_run_id=run_id,
            langsmith_url=langsmith_url,
            rag_response=(state.get("rag_response") or {}).get("answer"),
            error_message=state.get("error_message"),
            customer_name=state.get("customer_name"),
            appliance=(state.get("extracted_details") or {}).get("appliance") or state.get("booked_appliance"),
            nlu_engine=state.get("nlu_engine") or "local-nlu-fallback",
        )
    except Exception:
        pass

    return {
        "execution_status": state.get("execution_status") or "success",
        "nlu_engine": state.get("nlu_engine") or "local-nlu-fallback",
        "langsmith_run_id": run_id,
        "langsmith_url": langsmith_url,
    }


def build_workflow():
    """Compile and return the FixCare AI LangGraph state machine."""
    graph = StateGraph(AgentState)

    graph.add_node("calling_agent", run_calling_agent)
    graph.add_node("detail_agent", run_detail_agent)
    graph.add_node("decision_agent", run_decision_agent)
    graph.add_node("record_outcome", record_outcome_node)

    graph.add_edge(START, "calling_agent")
    graph.add_conditional_edges(
        "calling_agent",
        _route_after_calling,
        {
            "detail_agent": "detail_agent",
            "decision_agent": "decision_agent",
            "record_outcome": "record_outcome",
        },
    )
    graph.add_conditional_edges(
        "detail_agent",
        _route_after_detail,
        {
            "decision_agent": "decision_agent",
            "record_outcome": "record_outcome",
        },
    )
    graph.add_edge("decision_agent", "record_outcome")
    graph.add_edge("record_outcome", END)

    return graph.compile()


_compiled_workflow = None


def get_workflow():
    global _compiled_workflow
    if _compiled_workflow is None:
        _compiled_workflow = build_workflow()
    return _compiled_workflow


@traceable(name="fixcare_run_interaction")
def run_customer_interaction(
    customer_id: str,
    call_response: str,
    detail_input: str = "",
    question_input: str = "",
    simulate_failure: bool = False,
) -> AgentState:
    """Execute one end-to-end multi-agent interaction for a customer."""
    rt = get_current_run_tree()
    run_id = str(rt.id) if (rt is not None and os.getenv("LANGCHAIN_API_KEY", "").strip()) else f"ls-run-{uuid.uuid4().hex[:12]}"
    project_name = os.getenv("LANGCHAIN_PROJECT", "fixcare-ai-scheduling")
    langsmith_url = f"https://smith.langchain.com/o/default/projects/p/{project_name}/r/{run_id}"
    if rt is not None and os.getenv("LANGCHAIN_API_KEY", "").strip():
        try:
            langsmith_url = rt.get_url() or langsmith_url
        except Exception:
            pass

    initial_state: AgentState = {
        "customer_id": customer_id,
        "call_response": call_response,
        "detail_input": detail_input,
        "question_input": question_input,
        "simulate_failure": simulate_failure,
        "transcript": [],
        "extracted_details": {},
        "rag_response": {},
        "available_alternatives": [],
        "retry_count": 0,
        "human_handoff": False,
        "nlu_engine": "local-nlu-fallback",
        "execution_status": "success",
        "langsmith_run_id": run_id,
        "langsmith_url": langsmith_url,
    }
    return get_workflow().invoke(initial_state)
