"""Agent 2: Bilingual Detail Extraction + FAISS RAG Knowledge Agent."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Literal, Optional

from langsmith import traceable
from pydantic import BaseModel, Field, ValidationError

from database import postgres
from graph.state import AgentState
from rag.retriever import get_retriever


class ExtractedRepairDetails(BaseModel):
    customer_id: str
    appliance: Optional[str] = Field(default=None, description="Canonical appliance name")
    problem: Optional[str] = Field(default=None, description="Reported appliance issue")
    landmark: Optional[str] = Field(default=None, description="Nearby address landmark")
    preferred_time: Optional[str] = Field(default=None, description="Explicit slot like '11:00 AM' or 'Unclear'")
    language: Literal["Hindi", "English", "Hinglish"] = "English"
    urgent: bool = False
    time_ambiguous: bool = False
    unavailable_for_slot: bool = False
    is_question: bool = False
    question_text: Optional[str] = None


APPLIANCE_SYNONYMS = {
    "Refrigerator": ["refrigerator", "fridge", "freezer", "frij"],
    "Washing Machine": ["washing machine", "washer", "kapde dhone", "wash machine"],
    "Air Conditioner": ["air conditioner", "ac", "a.c.", "split ac", "window ac"],
    "Microwave": ["microwave", "oven"],
    "Television": ["television", "tv", "led tv", "smart tv"],
    "Dishwasher": ["dishwasher", "bartan dhone"],
}

URGENT_KEYWORDS = (
    "burning smell",
    "burning",
    "burnt",
    "jalne ki smell",
    "jalne",
    "jal raha",
    "smoke",
    "dhuan",
    "spark",
    "chingari",
    "short circuit",
    "electric shock",
    "current lag",
    "on fire",
    "caught fire",
    "catching fire",
    "fire hazard",
    "aag lag",
    "aag nikal",
)

AMBIGUOUS_TIME_PHRASES = (
    "after lunch",
    "maybe",
    "sometime",
    "dopahar ke baad",
    "kabhi bhi",
    "shayad",
    "anytime",
    "afternoon maybe",
    "evening maybe",
    "morning sometime",
    "shaam ko kabhi",
    "around lunch",
    "not sure",
    "pata nahi",
)

UNAVAILABLE_PHRASES = (
    "not available",
    "unavailable",
    "won't be home",
    "wont be home",
    "not at home",
    "not home",
    "ghar pe nahi",
    "ghar par nahi",
    "nahi rahunga",
    "nahi rahungi",
    "bahar ja raha",
    "bahar hoon",
    "can't make it",
    "cant make it",
    "reschedule",
    "actually i am busy",
)

HINDI_MARKERS = (
    "mera",
    "meri",
    "nahi",
    "hai",
    "kar raha",
    "kar rahi",
    "baje",
    "ghar",
    "ke paas",
    "aa jana",
    "jalne",
    "smell aa",
    "thanda",
    "paani",
    "dopahar",
    "shayad",
    "kal",
    "kapde",
    "chahiye",
    "kitna",
)

QUESTION_MARKERS = (
    "?",
    "what ",
    "which ",
    "how much",
    "what is",
    "when ",
    "hours",
    "working hours",
    "appliances",
    "inspection",
    "charge",
    "fee",
    "cost",
    "price",
    "warranty",
    "kitna",
)


def _detect_language(text: str) -> Literal["Hindi", "English", "Hinglish"]:
    lower = text.lower()
    hindi_hits = sum(1 for m in HINDI_MARKERS if m in lower)
    english_hits = sum(
        1
        for w in ("the", "is", "my", "please", "what", "how", "tomorrow", "repair", "machine", "smell", "not")
        if re.search(rf"\b{w}\b", lower)
    )
    if hindi_hits >= 2 and english_hits >= 2:
        return "Hinglish"
    if hindi_hits >= 1:
        return "Hindi"
    return "English"


def _normalize_hour_to_slot(hour: int, meridiem: Optional[str], context: str) -> str:
    """Convert numeric hour + optional AM/PM or Hindi context into FixCare standard slot format."""
    if meridiem:
        mer = meridiem.upper()
    else:
        ctx = context.lower()
        if any(w in ctx for w in ("subah", "morning")):
            mer = "AM"
        elif any(w in ctx for w in ("dopahar", "shaam", "evening", "afternoon", "pm")):
            mer = "PM"
        else:
            # Business hours 9 AM - 7 PM: 9, 10, 11 -> AM; 12, 1..7 -> PM
            mer = "AM" if 9 <= hour <= 11 else "PM"
    return f"{hour:02d}:00 {mer}"


def _extract_time(text: str) -> tuple[Optional[str], bool]:
    """Extract explicit time slot or flag ambiguity without ever guessing."""
    lower = text.lower()

    # Check explicit hour patterns: "11 baje", "11:00 AM", "3 pm", "14:00", "2pm"
    matches = re.findall(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje)\b", lower)
    if matches:
        # When multiple times are mentioned (e.g. "unavailable at 11 AM, reschedule to 03:00 PM"), take the target slot
        hour_str, _, marker = matches[-1]
        hour = int(hour_str)
        mer = marker if marker in ("am", "pm") else None
        if 1 <= hour <= 12:
            return _normalize_hour_to_slot(hour, mer, lower), False
        if 13 <= hour <= 19:
            return f"{hour - 12:02d}:00 PM", False

    # Check standalone 24h or "at 3" / "at 11"
    matches_at = re.findall(r"\b(?:at|to|around|slot)\s+(\d{1,2})\b", lower)
    if matches_at and "maybe" not in lower:
        hour = int(matches_at[-1])
        if 1 <= hour <= 12:
            return _normalize_hour_to_slot(hour, None, lower), False

    # Check ambiguous expressions
    if any(phrase in lower for phrase in AMBIGUOUS_TIME_PHRASES):
        return "Unclear", True

    return None, False


def _extract_appliance(text: str, default_appliance: Optional[str]) -> Optional[str]:
    lower = text.lower()
    for canonical, aliases in APPLIANCE_SYNONYMS.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", lower) for alias in aliases):
            return canonical
    return default_appliance


def _extract_problem(text: str, default_problem: Optional[str]) -> Optional[str]:
    lower = text.lower()
    if any(k in lower for k in URGENT_KEYWORDS):
        return "Burning smell / electrical hazard reported"
    if "thanda nahi" in lower or "cooling nahi" in lower or "not cooling" in lower or "low cooling" in lower:
        return "Not cooling"
    if "leak" in lower or "paani" in lower or "dripping" in lower:
        return "Water leaking"
    if "spin" in lower:
        return "Spin cycle issue"
    if "drain" in lower:
        return "Drainage blockage"
    if "noise" in lower or "awaz" in lower:
        return "Abnormal noise"
    if "heat" in lower or "garam nahi" in lower or "turntable" in lower:
        return "Not heating / turntable issue"
    if "display" in lower or "picture" in lower or "screen" in lower:
        return "No display"
    return default_problem


def _extract_landmark(text: str, default_landmark: Optional[str]) -> Optional[str]:
    # Hindi pattern: "Ghar ke paas City Mall hai" or "City Mall ke paas"
    m_hi1 = re.search(r"ke paas\s+([A-Za-z0-9\s]{2,35}?)(?:\s+hai|\.|,|$)", text, re.IGNORECASE)
    if m_hi1:
        return m_hi1.group(1).strip(" .,")
    m_hi2 = re.search(r"(?:landmark\s+)?([A-Z][A-Za-z0-9\s]{2,30})\s+ke paas", text)
    if m_hi2:
        return m_hi2.group(1).strip(" .,")
    m_en = re.search(r"\b(?:near|opposite|behind|beside)\s+([A-Za-z0-9\s]{2,35}?)(?:\.|,|at\s+\d|$)", text, re.IGNORECASE)
    if m_en:
        return m_en.group(1).strip(" .,")
    return default_landmark


def _rule_based_extract(
    customer_id: str,
    text_input: str,
    booked_appliance: Optional[str],
    booked_problem: Optional[str],
    booked_landmark: Optional[str],
) -> ExtractedRepairDetails:
    lower = text_input.lower()
    lang = _detect_language(text_input)
    appliance = _extract_appliance(text_input, booked_appliance)
    problem = _extract_problem(text_input, booked_problem)
    landmark = _extract_landmark(text_input, booked_landmark)
    preferred_time, time_ambiguous = _extract_time(text_input)
    urgent = any(k in lower for k in URGENT_KEYWORDS)
    unavailable = any(p in lower for p in UNAVAILABLE_PHRASES)
    is_question = any(m in lower for m in QUESTION_MARKERS)

    return ExtractedRepairDetails(
        customer_id=customer_id,
        appliance=appliance,
        problem=problem,
        landmark=landmark,
        preferred_time=preferred_time,
        language=lang,
        urgent=urgent,
        time_ambiguous=time_ambiguous,
        unavailable_for_slot=unavailable,
        is_question=is_question,
        question_text=text_input if is_question else None,
    )


@traceable(name="gemini_structured_extraction")
def _llm_extract(
    customer_id: str,
    text_input: str,
    booked_appliance: Optional[str],
) -> tuple[Optional[ExtractedRepairDetails], str, Optional[str]]:
    """Use Google Gemini via LangChain structured output when GOOGLE_API_KEY is configured."""
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
    if not api_key or os.getenv("DISABLE_GEMINI_NLU", "").lower() == "true":
        return None, "local-nlu-fallback", None
    try:
        from langchain_google_genai import ChatGoogleGenerativeAI

        llm = ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=api_key,
            temperature=0,
            timeout=12,
            max_retries=1,
        )
        structured_llm = llm.with_structured_output(ExtractedRepairDetails)
        prompt = (
            "You are FixCare's bilingual Hindi/English/Hinglish appliance repair detail extractor.\n"
            f"Customer ID: {customer_id}\n"
            f"Existing booked appliance: {booked_appliance}\n"
            "Rules:\n"
            "1. Extract appliance (Refrigerator, Washing Machine, Air Conditioner, Microwave, Television, Dishwasher), "
            "problem (normalized into concise English, e.g. 'thanda nahi kar raha hai' -> 'Not cooling', 'jalne ki smell' -> 'Burning smell'), "
            "landmark, preferred_time (normalize to '10:00 AM', '11:00 AM', '12:00 PM', '02:00 PM', '03:00 PM', '04:00 PM'), language, urgent.\n"
            "2. NEVER guess a specific hour if the customer is vague (e.g., 'after lunch, maybe' -> preferred_time='Unclear', time_ambiguous=true).\n"
            "3. Mark urgent=true for burning smell, smoke, sparks, shock, or fire hazards.\n"
            "4. Mark unavailable_for_slot=true if customer states they will not be home or available.\n"
            "5. Mark is_question=true and copy the question into question_text if asking a FAQ or price question.\n\n"
            f"Customer message: {text_input}"
        )
        result = structured_llm.invoke(prompt)
        result.customer_id = customer_id
        return result, model_name, None
    except Exception as exc:
        return None, "local-nlu-fallback", str(exc)


@traceable(name="structured_output_validation_check")
def _validate_malformed_payload(bad_payload: str) -> ExtractedRepairDetails:
    """Child span intentionally validating malformed output to generate an authentic error trace."""
    return ExtractedRepairDetails.model_validate_json(bad_payload)


@traceable(name="detail_agent")
def run_detail_agent(state: AgentState) -> Dict[str, Any]:
    """Extract structured repair details in Hindi/English and answer questions via FAISS RAG."""
    customer_id = state["customer_id"]
    visit_info = state.get("visit_info") or postgres.get_customer_visit(customer_id) or {}
    booked_appliance = state.get("booked_appliance") or visit_info.get("appliance")
    booked_problem = visit_info.get("reported_issue")
    booked_landmark = visit_info.get("landmark")
    transcript = list(state.get("transcript") or [])

    # Controlled structured-output failure simulation for observability & error-handling verification
    if state.get("simulate_failure"):
        bad_payload = json.dumps({"customer_id": customer_id, "urgent": "not_a_boolean", "language": "Spanish"})
        try:
            _validate_malformed_payload(bad_payload)
        except ValidationError as exc:
            err_msg = f"Controlled StructuredOutputValidationError: {exc.errors()[0]['msg']}"
            transcript.append(f"System Error Handler: {err_msg}")
            transcript.append("AI Detail Agent: Escalating to human support due to validation error.")
            return {
                "transcript": transcript,
                "extracted_details": {"customer_id": customer_id, "raw_invalid_payload": bad_payload},
                "appointment_status": "human_handoff",
                "decision": "human_handoff",
                "reason": "Structured output validation error; safely escalated to human review",
                "human_handoff": True,
                "handoff_priority": "normal",
                "nlu_engine": "validation-error-test",
                "execution_status": "failed_recovered",
                "error_message": err_msg,
                "next_step": "record_outcome",
            }

    detail_input = (state.get("detail_input") or "").strip()
    question_input = (state.get("question_input") or "").strip()

    if detail_input:
        transcript.append(f"Customer: {detail_input}")
    if question_input and question_input != detail_input:
        transcript.append(f"Customer Question: {question_input}")

    combined_text = " ".join(p for p in (detail_input, question_input) if p).strip()
    nlu_engine = "local-nlu-fallback"
    llm_error: Optional[str] = None

    if not combined_text:
        extracted = ExtractedRepairDetails(
            customer_id=customer_id,
            appliance=booked_appliance,
            problem=booked_problem,
            landmark=booked_landmark,
            preferred_time=state.get("booked_time_slot") or visit_info.get("time_slot"),
            language=visit_info.get("language_pref", "English") if visit_info.get("language_pref") in ("Hindi", "English", "Hinglish") else "English",
            urgent=False,
        )
    else:
        extracted, nlu_engine, llm_error = _llm_extract(customer_id, combined_text, booked_appliance)
        if extracted is None:
            extracted = _rule_based_extract(
                customer_id, combined_text, booked_appliance, booked_problem, booked_landmark
            )
        else:
            # Ensure deterministic safety & ambiguity guards complement LLM output
            rule_check = _rule_based_extract(
                customer_id, combined_text, booked_appliance, booked_problem, booked_landmark
            )
            if rule_check.urgent:
                extracted.urgent = True
            if rule_check.time_ambiguous and not rule_check.preferred_time:
                extracted.time_ambiguous = True
                extracted.preferred_time = "Unclear"
            if rule_check.unavailable_for_slot:
                extracted.unavailable_for_slot = True

    if extracted.landmark and extracted.landmark != booked_landmark:
        postgres.update_customer_landmark(customer_id, extracted.landmark)

    rag_response: Dict[str, Any] = {}
    if question_input or extracted.is_question:
        query_to_run = question_input or extracted.question_text or combined_text
        rag_response = get_retriever().answer_question(query_to_run)
        transcript.append(f"AI Detail Agent (RAG): {rag_response['answer']}")

    # Formulate informative detail-agent response
    if extracted.urgent:
        reply = (
            "Safety Alert: Please switch off the appliance immediately at the main power breaker. "
            "I am escalating this urgent issue to our priority human safety team."
        )
        transcript.append(f"AI Detail Agent: {reply}")
    elif extracted.time_ambiguous:
        reply = (
            "I noticed your preferred time is flexible ('after lunch / maybe'). "
            "Could you please confirm an exact 1-hour slot (for example, 02:00 PM or 03:00 PM)?"
        )
        transcript.append(f"AI Detail Agent: {reply}")
    elif not rag_response:
        summary_parts = [p for p in [extracted.appliance, extracted.problem, extracted.preferred_time] if p]
        reply = f"Details noted ({' · '.join(summary_parts)}). Checking technician availability now."
        transcript.append(f"AI Detail Agent: {reply}")

    return {
        "transcript": transcript,
        "extracted_details": extracted.model_dump(),
        "rag_response": rag_response,
        "nlu_engine": nlu_engine,
        "error_message": llm_error,
        "human_handoff": bool(extracted.urgent or rag_response.get("human_handoff")),
        "needs_clarification": bool(extracted.time_ambiguous),
        "next_step": "decision_agent",
    }
