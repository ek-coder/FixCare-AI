# FixCare AI — Platform Integration Design

## 1. Purpose
This design specifies how the **FixCare AI Multi-Agent Scheduling Service** integrates cleanly with an existing field-service booking platform (CRM / Dispatch System) via REST APIs and asynchronous webhooks without replacing core billing or CRM systems.

## 2. Integration Topology

```mermaid
flowchart LR
    CRM["Existing Booking Platform<br/>(CRM / Telephony Gateway)"]
    AI["FixCare AI LangGraph Service<br/>(Calling · Detail+RAG · Decision)"]
    PG[("PostgreSQL<br/>Bookings & Schedules")]
    MG[("MongoDB<br/>Transcripts & Handoffs")]
    SUP["Human Support Desk"]

    CRM -->|"GET /visits · POST /calls · POST /responses"| AI
    AI -->|"Read/Write Transactions"| PG
    AI -->|"Logs & Extracted JSON"| MG
    AI -->|"POST /schedule · Webhook Updates"| CRM
    AI -->|"POST /handoff (Urgent / Unclear)"| SUP
```

## 3. Proposed REST API & Webhook Endpoints

| Method & Path | Direction | Purpose | Key Payload / Response |
| --- | --- | --- | --- |
| `GET /visits?date=tomorrow` | Inbound | Fetch booked visits, customer landmarks, DNC flags, and waiting pool | List of `visit_id`, `customer_id`, `appliance`, `time_slot`, `do_not_call` |
| `POST /calls` | Inbound | Initiate a simulated or telephony-backed confirmation session | `{ "customer_id": "C001", "visit_id": "V001", "idempotency_key": "..." }` |
| `POST /responses` | Inbound (Webhook) | Submit DTMF digits (`1`/`2`/`3`/`7`), speech transcripts, or `No answer` | `{ "session_id": "...", "dtmf": "1", "utterance": "...", "lang": "hi" }` |
| `POST /schedule` | Internal / Trigger | Run deterministic slot allocation and waiting-list promotion | Returns updated `final_schedule` and `waiting_allocated` |
| `GET /schedule?date=tomorrow` | Outbound | Retrieve finalized technician dispatch roster for CRM sync | Technician-to-slot matrix with `decision_reason` |
| `POST /handoff` | Outbound (Webhook) | Escalate urgent hazards, unclear slots, or unknown pricing to support | `{ "customer_id": "C003", "priority": "high", "reason": "...", "transcript": [...] }` |

## 4. Reliability, Idempotency & Failure Handling

| Failure Mode | Mitigation Strategy |
| --- | --- |
| **External API / Telephony Timeout** | Exponential backoff retries (max 3 attempts, 1s/2s/4s) with circuit breaker fallback to queued retry. |
| **Duplicate Webhook Delivery** | Require `X-Idempotency-Key` (`session_id + turn_id`) persisted in PostgreSQL/Redis so duplicate `POST /responses` events return cached state without re-running allocation. |
| **Database Transaction Failure** | Wrap visit update + `final_schedule` insert + waitlist promotion in an atomic PostgreSQL transaction; roll back on error and log to MongoDB without committing partial bookings. |
| **Concurrent Slot Contention** | Enforce `UNIQUE (technician_id, visit_date, time_slot)` at the PostgreSQL layer; on conflict, re-query deterministic free slots and offer alternatives. |
| **LLM / Schema Validation Error** | Catch Pydantic `ValidationError`, record `execution_status = "failed_recovered"` in MongoDB/LangSmith, and escalate safely to `POST /handoff`. |
| **Unknown Knowledge Base Query** | Refuse ungrounded price generation; respond with standard escalation message and emit `POST /handoff`. |
| **Urgent Safety Hazard** | Immediately detect burning smell, smoke, or sparks; tag `priority: "high"` and route to priority human safety queue. |
| **Do-Not-Call (DNC) Compliance** | Persist `customers.do_not_call = TRUE` synchronously before responding; block all future `POST /calls` invocations for that customer. |
