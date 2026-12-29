# FixCare AI — Verification & Trace Results

## 1. Automated Pytest Summary
Command: `pytest -v`
Result: **11 passed** (executed with live PostgreSQL, MongoDB, FAISS RAG, Google Gemini `gemini-3.1-flash-lite`, and LangSmith tracing)

## 2. Eight Core Operational Scenarios

| # | Scenario | Customer | Observed Decision | Observed Outcome & Reason | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | Presses `7` | `C001` | `retry_requested` | `Invalid DTMF input '7'; requested retry` (saved to `call_responses`) | PASS |
| 2 | `No answer` | `C002` | `unanswered` | `No answer; unanswered status saved` in PostgreSQL `visits` | PASS |
| 3 | Confirms, then unavailable | `C004` | `rescheduled` | Confirmed `11:00 AM`, then rescheduled to `03:00 PM` with `Arjun Mehta (T001)`; freed `11:00 AM` assigned to `W002` | PASS |
| 4 | `"After lunch, maybe"` | `C007` | `clarification_needed` | Never guessed `2 PM`; set `preferred_time = "Unclear"`, `needs_clarification = True` | PASS |
| 5 | Requested slot full (`12:00 PM`) | `C010` | `slot_full_alternatives_offered` | Prevented double booking; offered `02:00 PM, 03:00 PM, 04:00 PM` | PASS |
| 6 | `"Burning smell"` | `C003` | `human_handoff` | `urgent = True`, `handoff_priority = "high"`, escalated to safety review | PASS |
| 7 | Unknown repair cost | `C006` | `human_handoff` | Grounded RAG refused to invent price (`"I don't have that information in my knowledge base..."`) and escalated | PASS |
| 8 | `"Do not call again"` | `C008` | `do_not_call_blocked` | Persisted `do_not_call = TRUE` in PostgreSQL; blocked subsequent outbound calls | PASS |

## 3. Live LangSmith Cloud Traces

### Trace 1 — Successful Execution (`gemini-3.1-flash-lite` + FAISS RAG)
- **LangSmith Run ID**: `01a2c1e6-2582-7136-b4da-929b4bbe607e`
- **LangSmith Trace URL**: https://smith.langchain.com/o/d95bffea-a67a-455f-b724-9dd54c8c65c9/projects/p/f4c45ca6-3679-45f1-8a97-0cd66e342751/trace/01a2c1e6-2582-7136-b4da-929b4bbe607e
- **Customer**: `C001` (`Rahul Sharma`, Refrigerator)
- **Input**: `call_response="1"`, `detail_input="Mera fridge thanda nahi kar raha hai. Ghar ke paas City Mall hai. Kal 10 baje aa jana."`, `question_input="What is the Refrigerator inspection charge?"`
- **Execution Path**: `calling_agent` → `detail_agent` (`gemini_structured_extraction` + FAISS RAG `₹299`) → `decision_agent` → `record_outcome`
- **Status**: `success`
- **Decision**: `confirmed` — `Customer available; confirmed 10:00 AM with Arjun Mehta (T001)`

### Trace 2 — Controlled Failure & Safe Recovery (`ValidationError` Span)
- **LangSmith Run ID**: `01a2c1e6-3545-734c-be0d-4f2cbb6e9c81`
- **LangSmith Trace URL**: https://smith.langchain.com/o/d95bffea-a67a-455f-b724-9dd54c8c65c9/projects/p/f4c45ca6-3679-45f1-8a97-0cd66e342751/trace/01a2c1e6-3545-734c-be0d-4f2cbb6e9c81
- **Customer**: `C005` (`Vikram Singh`, Washing Machine)
- **Execution Path**: `calling_agent` → `detail_agent` → `structured_output_validation_check` (failed Pydantic span) → `record_outcome`
- **Status**: `failed_recovered`
- **Error Captured**: `Controlled StructuredOutputValidationError: Input should be 'Hindi', 'English' or 'Hinglish'`
- **Recovery Action**: `human_handoff = True` (`Structured output validation error; safely escalated to human review`)

## 4. Database Query Verification

### PostgreSQL Schedule Output (`final_schedule`)
- Verified `UNIQUE (technician_id, visit_date, time_slot)` blocks concurrent double-booking inserts (`assign_schedule_slot` returns `False` on conflict).
- Verified cancellation/rescheduling automatically promotes eligible waiting-list customers (`W001`, `W002`).

### MongoDB Human Handoff Query (`db.human_handoffs`)
Returned active handoff documents ordered by priority (`high` first):
1. `C003` (`high`) — `Burning smell or electrical hazard reported; immediate human safety review required`
2. `C005` (`normal`) — `Structured output validation error; safely escalated to human review`
3. `C006` (`normal`) — `Unknown repair cost requested; escalation required to avoid ungrounded pricing`
4. `C007` (`normal`) — `Time preference unclear; clarification or human review required`
