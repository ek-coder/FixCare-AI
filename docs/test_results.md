# FixCare AI — Verification & Trace Results

## 1. Automated Pytest Summary
Command: `pytest -v`
Result: **11 passed in 6.06s**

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

## 3. Observability Traces (LangSmith & MongoDB)

### Trace 1 — Successful Execution
- **Run ID**: `ls-run-ea71fc8f1028`
- **Customer**: `C009` (`Karan Malhotra`, Air Conditioner)
- **Input**: `call_response="1"`, `detail_input="AC cooling kam hai near Fire Station, 12 PM"`
- **Execution Path**: `calling_agent` → `detail_agent` → `decision_agent` → `record_outcome`
- **Status**: `success`
- **Decision**: `confirmed` — `Customer available; confirmed 12:00 PM with Arjun Mehta (T001)`

### Trace 2 — Controlled Failure & Safe Recovery
- **Run ID**: `ls-run-78556b4a56c0`
- **Customer**: `C005` (`Vikram Singh`, Washing Machine)
- **Execution Path**: `calling_agent` → `detail_agent` (Pydantic `ValidationError`) → `record_outcome`
- **Status**: `failed_recovered`
- **Error Captured**: `Controlled StructuredOutputValidationError: Input should be 'Hindi', 'English' or 'Hinglish'`
- **Recovery Action**: `human_handoff = True` (`Structured output validation error; safely escalated to human review`)

## 4. Database Query Verification

### PostgreSQL Schedule Output (`final_schedule`)
- Verified `UNIQUE (technician_id, visit_date, time_slot)` blocks concurrent double-booking inserts (`assign_schedule_slot` returns `False` on conflict).
- Verified cancellation/rescheduling automatically promotes eligible waiting-list customers (`W001`, `W002`).

### MongoDB Human Handoff Query (`db.human_handoffs`)
Returned 4 active handoff documents ordered by priority (`high` first):
1. `C003` (`high`) — `Burning smell or electrical hazard reported; immediate human safety review required`
2. `C005` (`normal`) — `Structured output validation error; safely escalated to human review`
3. `C006` (`normal`) — `Unknown repair cost requested; escalation required to avoid ungrounded pricing`
4. `C007` (`normal`) — `Time preference unclear; clarification or human review required`
