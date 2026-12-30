"""LangGraph workflow orchestrating Calling, Detail, and Decision agents."""

from __future__ import annotations

import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

_MONGO_EXECUTOR = ThreadPoolExecutor(max_workers=2)

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)

from agents.calling_agent import (
    DNC_PHRASES,
    NO_ANSWER_PHRASES,
    run_calling_agent,
)
from agents.decision_agent import run_decision_agent
from agents.detail_agent import (
    AMBIGUOUS_TIME_PHRASES,
    KEEP_EXISTING_PHRASES,
    UNAVAILABLE_PHRASES,
    URGENT_KEYWORDS,
    is_faq_question,
    run_detail_agent,
)
from database import mongodb, postgres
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

    mongo_kwargs = {
        "customer_id": customer_id,
        "visit_id": visit_id,
        "transcript": state.get("transcript") or [],
        "extracted_data": state.get("extracted_details") or {},
        "decision": state.get("decision") or state.get("appointment_status") or "recorded",
        "reason": state.get("reason") or "Interaction recorded",
        "human_handoff": bool(state.get("human_handoff")),
        "handoff_priority": state.get("handoff_priority")
        or ("high" if (state.get("extracted_details") or {}).get("urgent") else "normal"),
        "execution_status": state.get("execution_status") or "success",
        "langsmith_run_id": run_id,
        "langsmith_url": langsmith_url,
        "rag_response": (state.get("rag_response") or {}).get("answer"),
        "error_message": state.get("error_message"),
        "customer_name": state.get("customer_name"),
        "appliance": (state.get("extracted_details") or {}).get("appliance") or state.get("booked_appliance"),
        "nlu_engine": state.get("nlu_engine") or "local-nlu-fallback",
    }
    try:
        if state.get("async_mongo"):
            _MONGO_EXECUTOR.submit(mongodb.save_interaction_log, **mongo_kwargs)
        else:
            mongodb.save_interaction_log(**mongo_kwargs)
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
    prior_transcript: Optional[List[str]] = None,
) -> AgentState:
    """Execute one end-to-end multi-agent interaction for a customer."""
    rt = get_current_run_tree()
    run_id = (
        str(rt.id)
        if (rt is not None and os.getenv("LANGCHAIN_API_KEY", "").strip())
        else f"ls-run-{uuid.uuid4().hex[:12]}"
    )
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
        "transcript": list(prior_transcript or []),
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


def start_interactive_call(customer_id: str) -> Dict[str, Any]:
    """Initialize sequential conversation state for Interactive Call mode."""
    visit_info = postgres.get_customer_visit(customer_id)
    if not visit_info:
        raise ValueError(f"Customer {customer_id} not found")

    first_name = visit_info["name"].split()[0]
    appliance = visit_info["appliance"]
    time_slot = visit_info["time_slot"]

    if visit_info.get("do_not_call"):
        greeting = (
            f"Call suppressed for {visit_info['name']} ({customer_id}): "
            "customer previously requested Do Not Call."
        )
        return {
            "customer_id": customer_id,
            "customer_name": visit_info["name"],
            "visit_info": visit_info,
            "messages": [{"role": "assistant", "agent": "CALLING AGENT", "content": greeting}],
            "call_status": "dnc_blocked",
            "dtmf_response": "DNC",
            "intent": "dnc",
            "customer_details": {
                "appliance": appliance,
                "problem": visit_info.get("reported_issue"),
                "landmark": visit_info.get("landmark"),
                "preferred_time": time_slot,
            },
            "landmark_collected": False,
            "problem_collected": False,
            "rag_history": [],
            "human_handoff": False,
            "final_decision": "do_not_call_blocked",
            "reason": "Future calls suppressed per customer Do-Not-Call preference",
            "execution_trace": ["Calling Agent: DNC check blocked outbound call"],
            "persistence_status": "Suppressed (DNC active)",
            "last_graph_result": None,
        }

    greeting = (
        f"Hi {first_name} ji! Calling from FixCare about your "
        f"{appliance.lower()} repair tomorrow at {time_slot}. "
        "Would you like to confirm, reschedule, or cancel—or do you have any quick questions?"
    )
    return {
        "customer_id": customer_id,
        "customer_name": visit_info["name"],
        "visit_info": visit_info,
        "messages": [{"role": "assistant", "agent": "CALLING AGENT", "content": greeting}],
        "call_status": "connected",
        "dtmf_response": None,
        "intent": None,
        "customer_details": {
            "appliance": appliance,
            "problem": None,
            "landmark": None,
            "preferred_time": None,
        },
        "landmark_collected": False,
        "problem_collected": False,
        "rag_history": [],
        "human_handoff": False,
        "final_decision": None,
        "reason": None,
        "execution_trace": [f"Calling Agent: Connected to {visit_info['name']} ({customer_id})"],
        "persistence_status": "In progress",
        "last_graph_result": None,
    }


def _build_detail_summary(details: Dict[str, Any], extra_text: str = "") -> str:
    parts = []
    if details.get("problem"):
        parts.append(details["problem"])
    if details.get("landmark"):
        parts.append(f"near {details['landmark']}")
    if details.get("preferred_time") and details["preferred_time"] != "Unclear":
        parts.append(details["preferred_time"])
    if extra_text:
        parts.append(extra_text)
    return ". ".join(parts).strip()


def _detect_turn_signals(message: str) -> Dict[str, bool]:
    lower = message.lower().strip()
    is_dnc = any(p in lower for p in DNC_PHRASES)
    is_no_answer = any(p in lower for p in NO_ANSWER_PHRASES)
    has_time = bool(re.search(r"\b\d{1,2}(?::\d{2})?\s*(am|pm|baje|बजे)\b", lower)) or bool(
        re.search(r"\b(?:at|to|around|slot|make it)\s+\d{1,2}\b", lower)
    )
    is_reschedule = (
        lower == "3"
        or bool(re.match(r"^3\b", lower))
        or "reschedule" in lower
        or "change time" in lower
        or "move to" in lower
        or "shift to" in lower
        or "make it" in lower
        or "रीशेड्यूल" in lower
        or "बदल" in lower
        or any(p in lower for p in UNAVAILABLE_PHRASES)
        or any(p in lower for p in AMBIGUOUS_TIME_PHRASES)
    )
    is_cancel = (
        lower == "2"
        or bool(re.match(r"^2\b", lower))
        or (
            ("cancel" in lower or "कैंसल" in lower or "रद्द" in lower)
            and not has_time
            and "reschedule" not in lower
            and "move" not in lower
            and "shift" not in lower
        )
    )
    is_urgent = any(k in lower for k in URGENT_KEYWORDS)
    is_keep = any(p in lower for p in KEEP_EXISTING_PHRASES)
    is_confirm = (
        lower == "1"
        or bool(re.match(r"^1\b", lower))
        or any(
            w in lower
            for w in (
                "confirm",
                "haan",
                "yes",
                "ok",
                "aa jana",
                "theek hai",
                "कन्फर्म",
                "कंफर्म",
                "हाँ",
                "हां",
                "हाजी",
                "आ जाना",
                "ठीक है",
            )
        )
    )
    is_question = is_faq_question(message)
    is_invalid_dtmf = lower.isdigit() and lower not in ("1", "2", "3")
    is_skip_landmark = any(
        p in lower
        for p in ("same landmark", "same address", "no other", "that's all", "thats all", "skip", "already shared")
    )
    return {
        "is_dnc": is_dnc,
        "is_no_answer": is_no_answer,
        "is_cancel": is_cancel,
        "is_urgent": is_urgent,
        "is_keep": is_keep,
        "is_reschedule": is_reschedule,
        "is_confirm": is_confirm,
        "is_question": is_question,
        "has_time": has_time,
        "is_invalid_dtmf": is_invalid_dtmf,
        "is_skip_landmark": is_skip_landmark,
    }


WRAP_UP_CLOSING_PHRASES = (
    "no",
    "nope",
    "nah",
    "nahi",
    "na",
    "nothing",
    "nothing else",
    "nothing more",
    "no more",
    "no thanks",
    "no thank you",
    "thank you",
    "thanks",
    "thx",
    "dhanyavaad",
    "shukriya",
    "that's all",
    "thats all",
    "that is all",
    "all good",
    "i'm good",
    "im good",
    "bas",
    "bas itna hi",
    "aur kuch nahi",
    "kuch nahi",
    "theek hai",
    "ok",
    "okay",
    "ok thanks",
    "okay thanks",
    "ok bye",
    "okay bye",
    "bye",
    "goodbye",
    "cut the call",
    "hang up",
    "end call",
    "done",
    "नहीं",
    "बस",
    "बस इतना ही",
    "कुछ नहीं",
    "और कुछ नहीं",
    "धन्यवाद",
    "शुक्रिया",
    "ठीक है",
    "बाय",
)


def _is_hindi_or_hinglish(text: str) -> bool:
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return True
    lower = text.lower()
    return any(
        re.search(rf"\b{w}\b", lower)
        for w in ("nahi", "haan", "bas", "itna", "kuch", "shukriya", "dhanyavaad", "theek", "kal", "baje", "kitna", "mera", "ji")
    )


def _is_wrap_up_closing(message: str, sig: Dict[str, bool]) -> bool:
    if sig["is_question"] or sig["is_reschedule"] or sig["is_cancel"] or sig["has_time"] or sig["is_urgent"]:
        return False
    clean = re.sub(r"[.!?,।]+", " ", message.lower()).strip()
    clean = re.sub(r"\s+", " ", clean)
    if clean in WRAP_UP_CLOSING_PHRASES:
        return True
    return any(
        p in clean
        for p in (
            "nothing else",
            "no thank",
            "that's all",
            "thats all",
            "bas itna hi",
            "kuch nahi",
            "aur kuch nahi",
            "बस इतना ही",
            "कुछ नहीं",
            "और कुछ नहीं",
            "cut the call",
            "hang up",
            "end call",
            "good bye",
            "goodbye",
        )
    )


def end_interactive_call(state: Dict[str, Any]) -> Dict[str, Any]:
    """Politely end an active interactive call session on user request."""
    first_name = (state.get("customer_name") or "there").split()[0]
    if state.get("call_status") in ("completed", "human_handoff", "dnc_blocked", "unanswered"):
        return {"response": "Call is already completed.", "agent": "CALLING AGENT", "state": state}
    reply = f"Alright {first_name} ji, thank you for speaking with FixCare! Have a wonderful day ahead. Goodbye!"
    state["messages"].append({"role": "assistant", "agent": "CALLING AGENT", "content": reply})
    state["call_status"] = "completed"
    state["execution_trace"].append("Calling Agent: Call politely concluded (Cut Call)")
    return {"response": reply, "agent": "CALLING AGENT", "state": state}


def _finalize_with_workflow(
    state: Dict[str, Any],
    call_response: str,
    detail_input: str = "",
    question_input: str = "",
    pre_extracted: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Commit the interaction through the compiled LangGraph workflow and update interactive state."""
    prior_lines = [
        f"{'Customer' if m['role'] == 'customer' else 'AI ' + m.get('agent', 'Agent')}: {m['content']}"
        for m in state["messages"]
    ]
    rt = get_current_run_tree()
    run_id = (
        str(rt.id)
        if (rt is not None and os.getenv("LANGCHAIN_API_KEY", "").strip())
        else f"ls-run-{uuid.uuid4().hex[:12]}"
    )
    project_name = os.getenv("LANGCHAIN_PROJECT", "fixcare-ai-scheduling")
    langsmith_url = f"https://smith.langchain.com/o/default/projects/p/{project_name}/r/{run_id}"
    init_state: AgentState = {
        "customer_id": state["customer_id"],
        "visit_info": state["visit_info"],
        "call_response": call_response,
        "detail_input": detail_input,
        "question_input": question_input,
        "simulate_failure": False,
        "transcript": prior_lines,
        "extracted_details": pre_extracted or {},
        "rag_response": {},
        "available_alternatives": [],
        "retry_count": 0,
        "human_handoff": False,
        "nlu_engine": state.get("last_nlu_engine") or "local-nlu-fallback",
        "execution_status": "success",
        "langsmith_run_id": run_id,
        "langsmith_url": langsmith_url,
        "async_mongo": True,
    }
    graph_res = get_workflow().invoke(init_state)
    state["last_graph_result"] = graph_res
    state["human_handoff"] = bool(graph_res.get("human_handoff"))
    state["reason"] = graph_res.get("reason")
    if graph_res.get("assigned_technician_name"):
        state["assigned_technician_name"] = graph_res.get("assigned_technician_name")
    if graph_res.get("assigned_slot"):
        state["assigned_slot"] = graph_res.get("assigned_slot")
    if graph_res.get("waiting_allocated"):
        state["waiting_allocated"] = graph_res.get("waiting_allocated")

    ext = graph_res.get("extracted_details") or {}
    fresh_visit = dict(state.get("visit_info") or {})
    if graph_res.get("appointment_status"):
        fresh_visit["status"] = graph_res["appointment_status"]
    if graph_res.get("assigned_slot"):
        fresh_visit["time_slot"] = graph_res["assigned_slot"]
    if graph_res.get("assigned_technician_id"):
        fresh_visit["assigned_technician_id"] = graph_res["assigned_technician_id"]
    if graph_res.get("assigned_technician_name"):
        fresh_visit["assigned_technician_name"] = graph_res["assigned_technician_name"]
    if ext.get("appliance"):
        fresh_visit["appliance"] = ext["appliance"]
    if ext.get("problem"):
        fresh_visit["reported_issue"] = ext["problem"]
    if ext.get("landmark"):
        fresh_visit["landmark"] = ext["landmark"]
    if fresh_visit:
        state["visit_info"] = fresh_visit

    if ext:
        state["customer_details"]["appliance"] = ext.get("appliance") or state["customer_details"]["appliance"]
        if ext.get("problem"):
            state["customer_details"]["problem"] = ext["problem"]
        if ext.get("landmark"):
            state["customer_details"]["landmark"] = ext["landmark"]
        if ext.get("preferred_time") and ext.get("preferred_time") != "Unclear":
            state["customer_details"]["preferred_time"] = ext["preferred_time"]

    decision = graph_res.get("decision") or graph_res.get("appointment_status")
    state["final_decision"] = decision
    state["execution_trace"].append(f"Decision Agent: {decision} — {graph_res.get('reason')}")
    state["execution_trace"].append(
        f"Persistence: PostgreSQL & MongoDB updated (Trace {graph_res.get('langsmith_run_id')})"
    )

    if decision == "slot_full_alternatives_offered":
        alts = ", ".join(graph_res.get("available_alternatives") or [])
        if graph_res.get("invalid_slot"):
            reply = (
                f"Our technicians operate between 10:00 AM–12:00 PM and 02:00 PM–04:00 PM tomorrow "
                f"(with a 1:00–2:00 PM lunch break). Available slots tomorrow are: {alts}. Which time works best for you?"
            )
        else:
            reply = (
                f"Oops, that slot is already full across all our technicians! "
                f"Good news though—we have openings tomorrow at: {alts}. Which time works best for you?"
            )
        state["call_status"] = "awaiting_slot"
        state["final_decision"] = None
        state["persistence_status"] = "Awaiting slot selection"
        agent_label = "DECISION AGENT"
    elif decision == "clarification_needed" and not state["human_handoff"]:
        alts = ", ".join(graph_res.get("available_alternatives") or [])
        reply = (
            f"I'd love to get that rescheduled smoothly for you—could you pick an exact 1-hour slot tomorrow "
            f"(we have {alts} open), or say 'keep my existing slot' if you'd rather leave it as is?"
        )
        state["call_status"] = "awaiting_clarification"
        state["final_decision"] = None
        state["persistence_status"] = "Awaiting clarification"
        agent_label = "DECISION AGENT"
    elif state["human_handoff"]:
        state["call_status"] = "human_handoff"
        state["persistence_status"] = "Saved (PostgreSQL + MongoDB Handoff)"
        if ext.get("urgent"):
            reply = (
                "Safety Alert: Please switch off the appliance immediately at the main breaker. "
                "I've escalated your case to our priority safety desk, and a specialist will call you right away."
            )
        elif (graph_res.get("rag_response") or {}).get("human_handoff"):
            reply = (
                f"{graph_res['rag_response']['answer']} "
                "I've created a priority support ticket so our team can share exact details with you directly."
            )
        else:
            reply = (
                "I've escalated this appointment to our human support desk so a coordinator can help you sort out the exact timing."
            )
        agent_label = "DECISION AGENT"
    elif decision in ("do_not_call", "do_not_call_blocked"):
        state["call_status"] = "dnc_blocked"
        state["persistence_status"] = "Saved (DNC flag enabled)"
        reply = "Totally understood—I've added your number to our Do Not Call list so we won't bother you again. Have a good day!"
        agent_label = "CALLING AGENT"
    elif decision == "unanswered":
        state["call_status"] = "unanswered"
        state["persistence_status"] = "Saved (Unanswered)"
        reply = "No answer recorded. Visit marked as unanswered for follow-up."
        agent_label = "CALLING AGENT"
    elif decision == "cancelled":
        state["call_status"] = "wrap_up"
        state["persistence_status"] = "Saved (PostgreSQL + MongoDB)"
        w = graph_res.get("waiting_allocated")
        if w:
            reply = (
                f"All done—I've cancelled tomorrow's visit and passed the {w['assigned_slot']} slot along to "
                f"{w['customer_name']} ({w['wait_id']}) on our waitlist. Is there anything else I can help you with today?"
            )
        else:
            reply = (
                "All done—I've cancelled tomorrow's visit and freed up the slot. "
                "Is there anything else I can help you with today?"
            )
        agent_label = "DECISION AGENT"
    else:
        state["call_status"] = "wrap_up"
        state["persistence_status"] = "Saved (PostgreSQL + MongoDB)"
        tech_name = graph_res.get("assigned_technician_name") or "our technician"
        slot = graph_res.get("assigned_slot") or state["visit_info"]["time_slot"]
        state["visit_info"]["time_slot"] = slot
        state["customer_details"]["preferred_time"] = slot
        if decision == "retained_existing_slot":
            reply = (
                f"No problem at all—we'll keep things easy and stick with your existing {state['customer_details']['appliance']} slot "
                f"tomorrow at {slot} with {tech_name}. Is there anything else I can help you with today?"
            )
        elif decision == "rescheduled":
            reply = (
                f"All sorted! I've rescheduled your {state['customer_details']['appliance']} appointment to "
                f"tomorrow at {slot} with {tech_name}. Is there anything else I can help you with today?"
            )
        else:
            reply = (
                f"Awesome, you're all set! Your {state['customer_details']['appliance']} appointment is confirmed for "
                f"tomorrow at {slot} with {tech_name}. Is there anything else I can help you with today?"
            )
        agent_label = "DECISION AGENT"

    state["messages"].append({"role": "assistant", "agent": agent_label, "content": reply})
    return {
        "response": reply,
        "agent": agent_label,
        "state": state,
        "graph_result": graph_res,
    }


def process_customer_message(state: Dict[str, Any], message: str) -> Dict[str, Any]:
    """Sequential entry point: append message, route through LangGraph agents, and return updated state."""
    clean_msg = (message or "").strip()
    if not clean_msg:
        return {"response": "Please enter a response.", "agent": "CALLING AGENT", "state": state}

    state["messages"].append({"role": "customer", "agent": "CUSTOMER", "content": clean_msg})

    if state["call_status"] in ("completed", "human_handoff", "dnc_blocked", "unanswered"):
        reply = "This call session has already ended. Click 'Restart Call' to begin a new simulation."
        state["messages"].append({"role": "assistant", "agent": "CALLING AGENT", "content": reply})
        return {"response": reply, "agent": "CALLING AGENT", "state": state}

    visit_info = state["visit_info"]
    booked_appliance = visit_info["appliance"]
    booked_slot = visit_info["time_slot"]
    sig = _detect_turn_signals(clean_msg)
    first_name = (state.get("customer_name") or "there").split()[0]

    # Immediate terminal routes regardless of turn number
    if sig["is_dnc"]:
        state["intent"] = "dnc"
        state["execution_trace"].append("Calling Agent: Detected Do-Not-Call request")
        return _finalize_with_workflow(state, call_response="Do not call again")

    if sig["is_no_answer"] and state["intent"] is None:
        state["intent"] = "unanswered"
        state["execution_trace"].append("Calling Agent: Recorded no answer")
        return _finalize_with_workflow(state, call_response="No answer")

    if sig["is_cancel"] and not sig["is_question"]:
        state["intent"] = "cancel"
        state["dtmf_response"] = "2"
        state["execution_trace"].append("Calling Agent: Intent = Cancel (2)")
        return _finalize_with_workflow(state, call_response="2")

    if sig["is_urgent"]:
        state["execution_trace"].append("Detail Agent: Urgent electrical/burning hazard detected")
        return _finalize_with_workflow(state, call_response="1", detail_input=clean_msg)

    # Wrap-up handling: customer already completed booking action & AI asked "anything else?"
    if state["call_status"] == "wrap_up":
        if _is_wrap_up_closing(clean_msg, sig):
            state["call_status"] = "completed"
            state["execution_trace"].append("Calling Agent: Customer confirmed no further requests -> call ended politely")
            if _is_hindi_or_hinglish(clean_msg):
                reply = f"Bahut badhiya {first_name} ji! FixCare ko choose karne ke liye shukriya, aapka din shubh ho. Bye!"
            else:
                reply = f"Glad I could help, {first_name} ji! Thanks for choosing FixCare—have a wonderful day ahead. Goodbye!"
            state["messages"].append({"role": "assistant", "agent": "CALLING AGENT", "content": reply})
            return {"response": reply, "agent": "CALLING AGENT", "state": state}

        # Check if customer wants to ask a follow-up question or make another change
        detail_out = run_detail_agent(
            {
                "customer_id": state["customer_id"],
                "visit_info": visit_info,
                "booked_appliance": booked_appliance,
                "booked_time_slot": booked_slot,
                "detail_input": clean_msg if not sig["is_question"] else "",
                "question_input": clean_msg if sig["is_question"] else "",
                "transcript": [],
            }
        )
        ext = detail_out.get("extracted_details") or {}
        rag = detail_out.get("rag_response") or {}
        state["last_nlu_engine"] = detail_out.get("nlu_engine") or "local-nlu-fallback"

        if rag.get("human_handoff"):
            state["execution_trace"].append("Detail Agent (RAG): Unknown pricing/policy during wrap-up -> escalating")
            return _finalize_with_workflow(
                state,
                call_response=state.get("dtmf_response") or "1",
                detail_input="",
                question_input=clean_msg,
            )

        if rag.get("found") and not sig["is_reschedule"] and not sig["has_time"]:
            state["rag_history"].append({"question": clean_msg, "answer": rag["answer"]})
            state["execution_trace"].append(f"Detail Agent (RAG): Answered follow-up from {', '.join(rag.get('sources', ['KB']))}")
            reply = f"Sure thing! {rag['answer']}\n\nIs there anything else I can help you with today?"
            state["messages"].append({"role": "assistant", "agent": "DETAIL AGENT", "content": reply})
            return {"response": reply, "agent": "DETAIL AGENT", "state": state}

        if sig["is_reschedule"] or sig["has_time"] or ext.get("time_ambiguous") or (
            ext.get("preferred_time") and ext.get("preferred_time") not in ("Unclear", booked_slot)
        ):
            state["intent"] = "reschedule"
            state["dtmf_response"] = "3"
            state["call_status"] = "connected"
            state["execution_trace"].append("Calling Agent: Follow-up reschedule requested during wrap-up")
            # Fall through to normal reschedule/clarification handling below
        elif ext.get("landmark") and ext.get("landmark") != state["customer_details"].get("landmark"):
            state["customer_details"]["landmark"] = ext["landmark"]
            state["landmark_collected"] = True
            state["execution_trace"].append(f"Detail Agent: Updated landmark to {ext['landmark']} during wrap-up")
            reply = f"Got it, I've updated the landmark to {ext['landmark']} for our technician! Anything else I can help you with?"
            state["messages"].append({"role": "assistant", "agent": "DETAIL AGENT", "content": reply})
            return {"response": reply, "agent": "DETAIL AGENT", "state": state}
        else:
            reply = (
                "Of course! Feel free to ask about our inspection fees, service hours, or changing your slot—"
                "or just say 'thanks, that's all' whenever you're ready to hang up."
            )
            state["messages"].append({"role": "assistant", "agent": "CALLING AGENT", "content": reply})
            return {"response": reply, "agent": "CALLING AGENT", "state": state}

    # Invalid DTMF check on initial greeting
    if state["intent"] is None and sig["is_invalid_dtmf"]:
        state["execution_trace"].append(f"Calling Agent: Invalid DTMF '{clean_msg}' -> retry requested")
        res = run_customer_interaction(state["customer_id"], call_response=clean_msg)
        reply = (
            f"Oops, '{clean_msg}' isn't a valid option—no worries! Please reply with 1 to confirm, "
            "2 to cancel, or 3 to reschedule, or just tell me in your own words."
        )
        state["messages"].append({"role": "assistant", "agent": "CALLING AGENT", "content": reply})
        state["last_graph_result"] = res
        return {"response": reply, "agent": "CALLING AGENT", "state": state, "graph_result": res}

    # Run Detail Agent for NLU extraction + FAISS RAG on the current turn (reuse if already extracted in wrap-up fallthrough)
    if state["intent"] == "reschedule" and "detail_out" in locals():
        pass
    else:
        detail_out = run_detail_agent(
            {
                "customer_id": state["customer_id"],
                "visit_info": visit_info,
                "booked_appliance": booked_appliance,
                "booked_time_slot": booked_slot,
                "detail_input": clean_msg if not sig["is_question"] else "",
                "question_input": clean_msg if sig["is_question"] else "",
                "transcript": [],
            }
        )
        ext = detail_out.get("extracted_details") or {}
        rag = detail_out.get("rag_response") or {}
        state["last_nlu_engine"] = detail_out.get("nlu_engine") or "local-nlu-fallback"

    # Rule 1: Keep registered appliance intact when FAQ question asks about another appliance
    state["customer_details"]["appliance"] = ext.get("appliance") or booked_appliance

    # Unknown FAQ/cost -> escalate immediately via LangGraph workflow
    if rag.get("human_handoff"):
        state["execution_trace"].append("Detail Agent (RAG): Unknown pricing/policy -> escalating")
        return _finalize_with_workflow(
            state,
            call_response=state.get("dtmf_response") or "1",
            detail_input="",
            question_input=clean_msg,
        )

    # Grounded FAQ/price answer -> reply and keep conversation going smoothly
    if rag.get("found") and not sig["is_confirm"] and not sig["is_reschedule"]:
        state["rag_history"].append({"question": clean_msg, "answer": rag["answer"]})
        state["execution_trace"].append(f"Detail Agent (RAG): Answered from {', '.join(rag.get('sources', ['KB']))}")
        if state["intent"] is None:
            follow_up = (
                f"Also, would you like to confirm, reschedule, or cancel your "
                f"{booked_appliance.lower()} visit tomorrow at {booked_slot}?"
            )
        elif state["intent"] == "reschedule" and not state["customer_details"].get("preferred_time"):
            follow_up = "Which time slot tomorrow would you prefer for your visit?"
        elif not state["landmark_collected"]:
            follow_up = "Could you also share a nearby landmark for our technician?"
        else:
            follow_up = "Anything else before I wrap up your appointment?"
        reply = f"Sure! {rag['answer']}\n\n{follow_up}"
        state["messages"].append({"role": "assistant", "agent": "DETAIL AGENT", "content": reply})
        return {"response": reply, "agent": "DETAIL AGENT", "state": state}

    # Update intent on Turn 1 (or if switching to reschedule/keep existing)
    if state["intent"] is None:
        if sig["is_reschedule"] or (ext.get("preferred_time") and ext.get("preferred_time") != booked_slot):
            state["intent"] = "reschedule"
            state["dtmf_response"] = "3"
            state["execution_trace"].append("Calling Agent: Intent = Reschedule (3)")
        elif sig["is_confirm"] or ext.get("problem") or ext.get("landmark"):
            state["intent"] = "confirm"
            state["dtmf_response"] = "1"
            state["execution_trace"].append("Calling Agent: Intent = Confirm (1)")
        else:
            reply = (
                f"No worries—I didn't quite catch that! Would you like to confirm your {booked_appliance.lower()} visit "
                f"tomorrow at {booked_slot}, reschedule to another time, or cancel?"
            )
            state["messages"].append({"role": "assistant", "agent": "CALLING AGENT", "content": reply})
            return {"response": reply, "agent": "CALLING AGENT", "state": state}

    # Rule 2: Customer asked to keep existing slot after reschedule intent
    if (sig["is_keep"] or ext.get("keep_existing_slot")) and (
        state["intent"] == "reschedule" or state["call_status"] in ("awaiting_slot", "awaiting_clarification")
    ):
        state["intent"] = "confirm"
        state["execution_trace"].append("Decision Agent: Customer opted to retain existing slot (Rule 2)")
        return _finalize_with_workflow(state, call_response="3", detail_input="Keep my existing slot")

    # Merge newly extracted repair details into conversation state
    if ext.get("problem") and ext.get("problem") != visit_info.get("reported_issue"):
        state["customer_details"]["problem"] = ext["problem"]
        state["problem_collected"] = True
    elif any(
        w in clean_msg.lower()
        for w in (
            "not cooling",
            "cooling",
            "leak",
            "noise",
            "spin",
            "drain",
            "heat",
            "display",
            "thanda",
            "awaz",
            "paani",
            "ठंडा",
            "कूलिंग",
            "पानी",
            "आवाज़",
            "आवाज",
            "लीक",
        )
    ):
        state["customer_details"]["problem"] = ext.get("problem") or clean_msg
        state["problem_collected"] = True

    if ext.get("landmark") and ext.get("landmark") != visit_info.get("landmark"):
        state["customer_details"]["landmark"] = ext["landmark"]
        state["landmark_collected"] = True
    elif (
        state["call_status"] == "awaiting_details"
        and not sig["has_time"]
        and not sig["is_question"]
        and not ext.get("time_ambiguous")
        and not sig["is_reschedule"]
        and len(clean_msg.split()) <= 8
        and not state["landmark_collected"]
        and not sig["is_skip_landmark"]
        and not any(w in clean_msg.lower() for w in ("not cooling", "leaking", "broken", "issue", "problem"))
    ):
        state["customer_details"]["landmark"] = clean_msg.strip(" .")
        state["landmark_collected"] = True

    if sig["is_skip_landmark"]:
        state["customer_details"]["landmark"] = visit_info.get("landmark")
        state["landmark_collected"] = True

    # Handle ambiguous time ("Actually, afternoon mein possible hai?" / "After lunch, maybe")
    if ext.get("time_ambiguous"):
        state["intent"] = "reschedule"
        state["dtmf_response"] = "3"
        if state["call_status"] == "awaiting_clarification":
            state["execution_trace"].append("Detail Agent: Time remained ambiguous after clarification -> human handoff")
            return _finalize_with_workflow(state, call_response="3", detail_input="after lunch, maybe")
        state["call_status"] = "awaiting_clarification"
        state["execution_trace"].append("Detail Agent: Detected vague time -> requesting exact slot")
        reply = (
            "I'd love to pin down an exact window rather than guessing—could you share a 1-hour slot "
            "tomorrow afternoon that works best (like 02:00 PM, 03:00 PM, or 04:00 PM)?"
        )
        state["messages"].append({"role": "assistant", "agent": "DETAIL AGENT", "content": reply})
        return {"response": reply, "agent": "DETAIL AGENT", "state": state}

    # Handle explicit time provided (reschedule or slot selection)
    if ext.get("preferred_time") and ext.get("preferred_time") != "Unclear":
        state["customer_details"]["preferred_time"] = ext["preferred_time"]
        if ext["preferred_time"] != booked_slot:
            state["intent"] = "reschedule"
            state["dtmf_response"] = "3"

    # If rescheduling & explicit time is available -> validate & commit via Decision Agent
    if state["intent"] == "reschedule":
        pref_t = state["customer_details"].get("preferred_time")
        if pref_t and pref_t != booked_slot:
            summary = _build_detail_summary(state["customer_details"])
            state["execution_trace"].append(f"Decision Agent: Checking technician availability for {pref_t}")
            pre = {
                "customer_id": state["customer_id"],
                "appliance": state["customer_details"]["appliance"],
                "problem": state["customer_details"]["problem"] or visit_info.get("reported_issue"),
                "landmark": state["customer_details"]["landmark"] or visit_info.get("landmark"),
                "preferred_time": pref_t,
                "language": ext.get("language", "English"),
                "urgent": False,
                "time_ambiguous": False,
                "unavailable_for_slot": False,
                "keep_existing_slot": False,
                "is_question": False,
            }
            return _finalize_with_workflow(
                state,
                call_response="3",
                detail_input=summary or f"Reschedule to {pref_t}",
                question_input=clean_msg if rag.get("found") else "",
                pre_extracted=pre,
            )
        state["call_status"] = "awaiting_slot"
        alts = ", ".join(postgres.get_available_slots())
        reply = (
            f"Of course! Let's move your visit from {booked_slot}. "
            f"We have open slots tomorrow at: {alts}. Which time works best for you?"
        )
        state["messages"].append({"role": "assistant", "agent": "DETAIL AGENT", "content": reply})
        return {"response": reply, "agent": "DETAIL AGENT", "state": state}

    # Confirm flow: collect missing landmark before finalizing (or finalize once landmark is confirmed)
    if state["landmark_collected"] and (state["problem_collected"] or state["call_status"] == "awaiting_details"):
        summary = _build_detail_summary(state["customer_details"])
        state["execution_trace"].append("Detail Agent: All repair details collected -> routing to Decision Agent")
        pre = {
            "customer_id": state["customer_id"],
            "appliance": state["customer_details"]["appliance"],
            "problem": state["customer_details"]["problem"] or visit_info.get("reported_issue"),
            "landmark": state["customer_details"]["landmark"] or visit_info.get("landmark"),
            "preferred_time": state["customer_details"]["preferred_time"] or booked_slot,
            "language": ext.get("language", "English"),
            "urgent": False,
            "time_ambiguous": False,
            "unavailable_for_slot": False,
            "keep_existing_slot": False,
            "is_question": False,
        }
        return _finalize_with_workflow(
            state,
            call_response="1",
            detail_input=summary,
            question_input=clean_msg if rag.get("found") else "",
            pre_extracted=pre,
        )

    state["call_status"] = "awaiting_details"
    state["execution_trace"].append("Detail Agent: Confirmation recorded; collecting missing repair details")
    if rag.get("found"):
        prefix = f"{rag['answer']}\n\n"
    else:
        prefix = ""

    if state["problem_collected"] and not state["landmark_collected"]:
        reply = (
            f"{prefix}Got it, thanks! I've noted the issue ({state['customer_details']['problem']}). "
            "Could you quickly share a nearby landmark so our technician finds you easily?"
        )
    elif state["landmark_collected"] and not state["problem_collected"]:
        reply = (
            f"{prefix}Great, I've noted your landmark ({state['customer_details']['landmark']}). "
            f"Just to be sure, what issue are you facing with your {booked_appliance.lower()}?"
        )
    else:
        reply = (
            f"{prefix}Awesome, I've marked your confirmation for tomorrow at {booked_slot}! "
            f"Just two quick things: what's the issue with your {booked_appliance.lower()}, and what's a nearby landmark?"
        )

    state["messages"].append({"role": "assistant", "agent": "DETAIL AGENT", "content": reply})
    return {"response": reply, "agent": "DETAIL AGENT", "state": state}
