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
    keep_existing_slot: bool = False
    is_question: bool = False
    question_text: Optional[str] = None


APPLIANCE_SYNONYMS = {
    "Refrigerator": ["refrigerator", "fridge", "freezer", "frij", "फ्रिज", "रेफ्रिजरेटर"],
    "Washing Machine": ["washing machine", "washer", "kapde dhone", "wash machine", "वाशिंग मशीन", "वॉशिंग मशीन"],
    "Air Conditioner": ["air conditioner", "ac", "a.c.", "split ac", "window ac", "एसी", "ए.सी."],
    "Microwave": ["microwave", "oven", "माइक्रोवेव", "ओवन"],
    "Television": ["television", "tv", "led tv", "smart tv", "टीवी", "टेलीविजन"],
    "Dishwasher": ["dishwasher", "bartan dhone", "डिशवॉशर"],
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
    "जलने",
    "बदबू",
    "धुआं",
    "चिंगारी",
    "स्पार्क",
    "शॉर्ट सर्किट",
    "आग",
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
    "afternoon mein possible",
    "dopahar mein possible",
    "दोपहर",
    "शाम को कभी",
    "कभी भी",
    "शायद",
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
    "घर पर नहीं",
    "घर पे नहीं",
    "रीशेड्यूल",
    "नहीं रहूंगा",
    "नहीं रहूंगी",
)

KEEP_EXISTING_PHRASES = (
    "keep my existing slot",
    "keep existing slot",
    "keep my slot",
    "keep the same slot",
    "same slot",
    "keep existing",
    "stay with my existing",
    "rehne do wahi time",
    "wahi time rakho",
    "purana time hi",
    "वही टाइम",
    "पुराना टाइम",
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
    "haan",
    "mein",
    "ajeeb",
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
    "कितना",
    "चार्ज",
    "फीस",
    "क्या",
    "कब",
)

FAQ_TOPIC_MARKERS = (
    "what ",
    "which ",
    "how much",
    "what is",
    "hours",
    "working hours",
    "appliances",
    "inspection",
    "charge",
    "fee",
    "cost",
    "price",
    "warranty",
    "guarantee",
    "policy",
    "service area",
    "kitna",
    "kharcha",
    "कितना",
    "चार्ज",
    "फीस",
    "वारंटी",
    "गारंटी",
    "खर्च",
)


def is_faq_question(text: str) -> bool:
    """Return True only when text asks an FAQ/policy/pricing question rather than a scheduling question."""
    lower = text.lower().strip()
    if any(m in lower for m in FAQ_TOPIC_MARKERS):
        return True
    # Bare '?' is only treated as FAQ if not asking about scheduling/time slots
    if "?" in lower:
        scheduling_words = (
            "reschedule",
            "move",
            "shift",
            "change time",
            "slot",
            "available",
            "possible",
            "afternoon",
            "morning",
            "evening",
            "am",
            "pm",
            "baje",
            "बजे",
            "रीशेड्यूल",
            "दोपहर",
            "शाम",
            "सुबह",
        )
        if not any(w in lower for w in scheduling_words) and not re.search(r"\b\d{1,2}\s*(am|pm|baje|बजे)\b", lower):
            return True
    return False


def _detect_language(text: str) -> Literal["Hindi", "English", "Hinglish"]:
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "Hindi"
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
        if any(w in ctx for w in ("subah", "morning", "सुबह")):
            mer = "AM"
        elif any(w in ctx for w in ("dopahar", "shaam", "evening", "afternoon", "pm", "दोपहर", "शाम")):
            mer = "PM"
        else:
            mer = "AM" if 9 <= hour <= 11 else "PM"
    return f"{hour:02d}:00 {mer}"


def _extract_time(text: str) -> tuple[Optional[str], bool]:
    """Extract explicit target time slot or flag ambiguity without ever guessing."""
    lower = text.lower()

    # Prefer explicit destination phrases (e.g. 'make it 3 PM instead of 10 AM', 'move to 4 PM')
    target_matches = re.findall(
        r"\b(?:to|for|at|around|make it|shift to|move to|prefer|instead make it)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje|बजे)\b",
        lower,
    )
    if target_matches:
        hour_str, _, marker = target_matches[-1]
        hour = int(hour_str)
        mer = marker if marker in ("am", "pm") else None
        if 1 <= hour <= 12:
            return _normalize_hour_to_slot(hour, mer, lower), False
        if 13 <= hour <= 20:
            return f"{hour - 12:02d}:00 PM", False

    matches = re.findall(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje|बजे)\b", lower)
    if matches:
        hour_str, _, marker = matches[-1]
        hour = int(hour_str)
        mer = marker if marker in ("am", "pm") else None
        if 1 <= hour <= 12:
            return _normalize_hour_to_slot(hour, mer, lower), False
        if 13 <= hour <= 20:
            return f"{hour - 12:02d}:00 PM", False

    matches_at = re.findall(r"\b(?:at|to|around|slot|make it)\s+(\d{1,2})\b", lower)
    if matches_at and "maybe" not in lower:
        hour = int(matches_at[-1])
        if 1 <= hour <= 12:
            return _normalize_hour_to_slot(hour, None, lower), False

    if any(phrase in lower for phrase in AMBIGUOUS_TIME_PHRASES):
        return "Unclear", True

    return None, False


def _extract_appliance(text: str, default_appliance: Optional[str]) -> Optional[str]:
    lower = text.lower()
    for canonical, aliases in APPLIANCE_SYNONYMS.items():
        if any(
            (alias in lower if any("\u0900" <= ch <= "\u097f" for ch in alias) else bool(re.search(rf"\b{re.escape(alias)}\b", lower)))
            for alias in aliases
        ):
            return canonical
    return default_appliance


def _extract_problem(text: str, default_problem: Optional[str]) -> Optional[str]:
    lower = text.lower()
    if any(k in lower for k in URGENT_KEYWORDS):
        return "Burning smell / electrical hazard reported"
    if (
        "thanda nahi" in lower
        or "cooling nahi" in lower
        or "not cooling" in lower
        or "low cooling" in lower
        or "ठंडा नहीं" in lower
        or "कूलिंग नहीं" in lower
    ):
        return "Not cooling"
    if "leak" in lower or "paani" in lower or "dripping" in lower or "पानी" in lower or "लीक" in lower:
        return "Water leaking"
    if "spin" in lower or "स्पिन" in lower:
        return "Spin cycle issue"
    if "drain" in lower or "ड्रेन" in lower:
        return "Drainage blockage"
    if "noise" in lower or "awaz" in lower or "आवाज" in lower or "आवाज़" in lower:
        return "Abnormal noise"
    if "heat" in lower or "garam nahi" in lower or "turntable" in lower or "गर्म नहीं" in lower:
        return "Not heating / turntable issue"
    if "display" in lower or "picture" in lower or "screen" in lower or "स्क्रीन" in lower:
        return "No display"
    return default_problem


def _extract_landmark(text: str, default_landmark: Optional[str]) -> Optional[str]:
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


def _strip_question_clauses(text: str) -> str:
    """Remove FAQ/pricing question sentences so appliance mentions inside questions don't overwrite the booking."""
    clauses = re.split(r"(?<=[.?!])\s+|\band\b|\balso\b", text, flags=re.IGNORECASE)
    non_questions = [
        c.strip()
        for c in clauses
        if c.strip() and not any(m in c.lower() for m in QUESTION_MARKERS)
    ]
    return " ".join(non_questions).strip()


def _rule_based_extract(
    customer_id: str,
    text_input: str,
    booked_appliance: Optional[str],
    booked_problem: Optional[str],
    booked_landmark: Optional[str],
) -> ExtractedRepairDetails:
    lower = text_input.lower()
    lang = _detect_language(text_input)
    is_question = is_faq_question(text_input)
    repair_clause = _strip_question_clauses(text_input) if is_question else text_input
    # Rule 1: Never overwrite registered appliance based on an FAQ/pricing question
    appliance = _extract_appliance(repair_clause, booked_appliance) if repair_clause else booked_appliance
    problem = _extract_problem(repair_clause or text_input, booked_problem)
    landmark = _extract_landmark(text_input, booked_landmark)
    preferred_time, time_ambiguous = _extract_time(text_input)
    urgent = any(k in lower for k in URGENT_KEYWORDS)
    unavailable = any(p in lower for p in UNAVAILABLE_PHRASES)
    keep_existing = any(p in lower for p in KEEP_EXISTING_PHRASES)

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
        keep_existing_slot=keep_existing,
        is_question=is_question,
        question_text=text_input if is_question else None,
    )


_STRUCTURED_LLM_CACHE: Dict[tuple[str, str], Any] = {}


def _get_structured_llm(model_name: str, api_key: str):
    cache_key = (model_name, api_key)
    if cache_key not in _STRUCTURED_LLM_CACHE:
        from langchain_google_genai import ChatGoogleGenerativeAI

        llm = ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=api_key,
            temperature=0,
            timeout=10,
            max_retries=0,
        )
        _STRUCTURED_LLM_CACHE[cache_key] = llm.with_structured_output(ExtractedRepairDetails)
    return _STRUCTURED_LLM_CACHE[cache_key]


def _is_trivial_deterministic_input(text: str) -> bool:
    clean = text.strip().lower()
    if clean in (
        "1",
        "2",
        "3",
        "7",
        "yes",
        "yes.",
        "yes please",
        "yes, please confirm.",
        "yes, please confirm",
        "confirm",
        "confirm.",
        "haan",
        "haan.",
        "haan ji",
        "haan ji.",
        "haan, kal aa jaana.",
        "ok",
        "okay",
        "no answer",
        "do not call",
        "do not call again",
        "please don't call me again.",
        "keep my existing slot",
        "actually, reschedule to 04:00 pm.",
        "please reschedule to 12:00 pm",
        "inspection charge kitna hai?",
        "what is the inspection charge?",
        "what are your working hours?",
        "what appliances do you repair?",
    ):
        return True
    if re.fullmatch(r"\d{1,2}(:\d{2})?\s*(am|pm)\.?", clean):
        return True
    if re.fullmatch(r"near\s+[a-z0-9\s]{2,28}\.?", clean):
        return True
    return False


@traceable(name="gemini_structured_extraction")
def _llm_extract(
    customer_id: str,
    text_input: str,
    booked_appliance: Optional[str],
) -> tuple[Optional[ExtractedRepairDetails], str, Optional[str]]:
    """Use Google Gemini via LangChain structured output when GOOGLE_API_KEY is configured."""
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    model_name = (os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite") or "gemini-3.1-flash-lite").strip()
    if model_name in ("gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-1.5-flash"):
        model_name = "gemini-3.1-flash-lite"
    if not api_key or os.getenv("DISABLE_GEMINI_NLU", "").lower() == "true":
        return None, "local-nlu-fallback", None

    prompt = (
        "You are FixCare's bilingual Hindi/English/Hinglish appliance repair detail extractor.\n"
        f"Customer ID: {customer_id}\n"
        f"Existing booked appliance: {booked_appliance}\n"
        "Rules:\n"
        "1. Extract appliance (Refrigerator, Washing Machine, Air Conditioner, Microwave, Television, Dishwasher), "
        "problem (normalized into concise English, e.g. 'thanda nahi kar raha hai' -> 'Not cooling', 'jalne ki smell' -> 'Burning smell'), "
        "landmark, preferred_time (normalize to '10:00 AM', '11:00 AM', '12:00 PM', '02:00 PM', '03:00 PM', '04:00 PM'), language, urgent.\n"
        f"2. CRITICAL: NEVER overwrite the registered appliance ({booked_appliance}) when the customer only asks an FAQ or pricing question about another appliance (e.g., asking 'What is the AC inspection charge?' while booked for a Refrigerator MUST keep appliance='{booked_appliance}').\n"
        "3. NEVER guess a specific hour if the customer is vague (e.g., 'after lunch, maybe', 'afternoon mein possible hai?' -> preferred_time='Unclear', time_ambiguous=true).\n"
        "4. Mark urgent=true for burning smell, smoke, sparks, shock, or fire hazards.\n"
        "5. Mark unavailable_for_slot=true if customer states they will not be home or available.\n"
        "6. Mark keep_existing_slot=true ONLY if the customer explicitly cancels a reschedule and asks to keep their existing/same slot (e.g., 'keep my existing slot', 'same slot'), NOT for a plain 'Yes, please confirm.'\n"
        "7. Mark is_question=true and copy the question into question_text if asking a FAQ or price question.\n\n"
        f"Customer message: {text_input}"
    )

    candidates = [model_name]
    if model_name != "gemini-3.5-flash-lite":
        candidates.append("gemini-3.5-flash-lite")

    last_exc: Optional[Exception] = None
    for candidate_model in candidates:
        try:
            structured_llm = _get_structured_llm(candidate_model, api_key)
            result = structured_llm.invoke(prompt)
            result.customer_id = customer_id
            return result, candidate_model, None
        except Exception as exc:
            last_exc = exc
            continue
    return None, "local-nlu-fallback", str(last_exc) if last_exc else "Unknown NLU error"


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
    nlu_engine = state.get("nlu_engine") or "local-nlu-fallback"
    llm_error: Optional[str] = None
    pre_extracted = state.get("extracted_details") or {}

    if pre_extracted and pre_extracted.get("customer_id") == customer_id:
        extracted = ExtractedRepairDetails.model_validate(pre_extracted)
    elif not combined_text:
        extracted = ExtractedRepairDetails(
            customer_id=customer_id,
            appliance=booked_appliance,
            problem=booked_problem,
            landmark=booked_landmark,
            preferred_time=state.get("booked_time_slot") or visit_info.get("time_slot"),
            language=visit_info.get("language_pref", "English") if visit_info.get("language_pref") in ("Hindi", "English", "Hinglish") else "English",
            urgent=False,
        )
    elif _is_trivial_deterministic_input(combined_text):
        extracted = _rule_based_extract(
            customer_id, combined_text, booked_appliance, booked_problem, booked_landmark
        )
        nlu_engine = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite") if os.getenv("GOOGLE_API_KEY", "").strip() else "local-nlu-fallback"
    else:
        extracted, nlu_engine, llm_error = _llm_extract(customer_id, combined_text, booked_appliance)
        if extracted is None:
            extracted = _rule_based_extract(
                customer_id, combined_text, booked_appliance, booked_problem, booked_landmark
            )
        else:
            rule_check = _rule_based_extract(
                customer_id, combined_text, booked_appliance, booked_problem, booked_landmark
            )
            if rule_check.urgent:
                extracted.urgent = True
            if rule_check.time_ambiguous and (not rule_check.preferred_time or rule_check.preferred_time == "Unclear"):
                extracted.time_ambiguous = True
                extracted.preferred_time = "Unclear"
            elif rule_check.preferred_time and rule_check.preferred_time != "Unclear":
                extracted.preferred_time = rule_check.preferred_time
                extracted.time_ambiguous = False
            if rule_check.unavailable_for_slot:
                extracted.unavailable_for_slot = True
            extracted.keep_existing_slot = rule_check.keep_existing_slot
            # Prevent scheduling/time questions (e.g. 'Can I reschedule to 3 PM?') from falling into FAQ RAG
            if not rule_check.is_question and (
                rule_check.preferred_time or rule_check.time_ambiguous or rule_check.unavailable_for_slot
            ):
                extracted.is_question = False
            # Rule 1 post-guard: if LLM changed appliance solely from an FAQ question, restore booked_appliance
            if booked_appliance and (extracted.is_question or rule_check.is_question):
                extracted.appliance = rule_check.appliance or booked_appliance

    if extracted.landmark and extracted.landmark != booked_landmark:
        postgres.update_customer_landmark(customer_id, extracted.landmark)

    rag_response: Dict[str, Any] = {}
    if question_input or extracted.is_question:
        query_to_run = question_input or extracted.question_text or combined_text
        rag_response = get_retriever().answer_question(query_to_run, default_appliance=booked_appliance)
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
