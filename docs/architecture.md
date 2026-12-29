# FixCare AI — System Architecture

## 1. High-Level Multi-Agent Flow

```mermaid
flowchart TD
    Start([Start Outbound Call]) --> CallingAgent["Agent 1: Calling Agent<br/>Greeting & DTMF / DNC / No-Answer Routing"]
    CallingAgent -->|"1 (Confirm) or 3 (Reschedule)"| DetailAgent["Agent 2: Detail Agent<br/>Bilingual Hindi/English NLU + FAISS RAG"]
    CallingAgent -->|"2 (Cancel)"| DecisionAgent["Agent 3: Decision Agent<br/>Deterministic Scheduler & Waitlist Allocator"]
    CallingAgent -->|"7 (Invalid) / No Answer / Do Not Call"| RecordOutcome["Persist Outcome<br/>PostgreSQL + MongoDB + LangSmith"]
    DetailAgent -->|"Controlled Validation Failure"| RecordOutcome
    DetailAgent -->|"Extracted JSON + RAG Context"| DecisionAgent
    DecisionAgent -->|"Confirmed / Rescheduled / Cancelled / Escalated"| RecordOutcome
    RecordOutcome --> End([End Workflow])
```

## 2. Core Components

| Layer | Technology | Responsibility |
| --- | --- | --- |
| **Orchestration** | LangGraph (`StateGraph`) | Stateful conditional routing across `AgentState` |
| **LLM & NLU** | LangChain + Google Gemini (`gemini-3.1-flash-lite`) | Structured bilingual Hindi/English extraction with deterministic safety/ambiguity guards |
| **RAG Knowledge Base** | FAISS + `faq.txt` + `price_list.txt` | Grounded answers for appliances, hours, and inspection fees; escalates unknown pricing |
| **Relational Store** | PostgreSQL (`SQLAlchemy` + `psycopg2`) | Customers, visits, technicians, waiting list, call responses, and `final_schedule` |
| **Document Store** | MongoDB (`pymongo`) | Call transcripts, extracted JSON payloads, agent logs, and human handoff queue |
| **Observability** | LangSmith (`@traceable`) | End-to-end execution traces for both successful runs and recovered validation failures |
| **Operations UI** | Streamlit | 7-page interactive operations dashboard and call simulator |

## 3. Database Integrity & Key Queries

### Double-Booking Prevention (PostgreSQL)

```sql
ALTER TABLE final_schedule
ADD CONSTRAINT uq_technician_date_slot UNIQUE (technician_id, visit_date, time_slot);
```

### Operational Technician Schedule Query (SQL)

```sql
SELECT
    fs.technician_id,
    t.name AS technician_name,
    fs.visit_date,
    fs.time_slot,
    COALESCE(fs.customer_id, fs.wait_id) AS assigned_id,
    fs.appliance,
    fs.booking_status,
    fs.decision_reason
FROM final_schedule fs
JOIN technicians t ON fs.technician_id = t.technician_id
WHERE fs.visit_date = CURRENT_DATE + INTERVAL '1 day'
ORDER BY fs.technician_id, fs.time_slot;
```

### Priority Human Handoff Query (MongoDB)

```javascript
db.human_handoffs.find(
    { resolved: false },
    { _id: 0 }
).sort({ priority: 1, created_at: -1 });
```
