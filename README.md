# FixCare AI: Multi-Agent Voice Assistant for Intelligent Appliance Repair Scheduling

FixCare AI is a production-styled multi-agent voice and scheduling operations platform for home appliance repair dispatch. It contacts customers before scheduled service visits, understands natural spoken or typed responses in **Hindi, Hinglish, and English**, extracts structured repair details, answers company policy and inspection-fee questions via Retrieval-Augmented Generation (RAG), and builds a conflict-free technician timetable for the next business day.

**Live Application**: https://fixcare-ai.streamlit.app/

---

## 1. Business Use Case & Why FixCare AI Exists

### The Operational Problem
Home appliance repair companies lose substantial technician capacity every morning when field visits are dispatched blindly:
- Customers forget about tomorrow's appointment or are not home when the technician arrives.
- Last-minute cancellations leave technicians idle instead of serving waiting customers.
- Vague time requests (e.g., *"come sometime after lunch, maybe"*) cause misrouted schedules if guessed by a coordinator.
- Incomplete repair descriptions delay diagnosis because the technician arrives without context or landmark instructions.
- Urgent safety hazards (such as a burning smell, sparks, or smoke) require immediate escalation rather than routine queueing.

### The FixCare AI Dispatch Scenario
FixCare AI models a complete next-day service operation covering **6 appliance categories** (**Refrigerators, Washing Machines, Air Conditioners, Microwaves, Televisions, Dishwashers**):
- **10 booked customer visits** (`C001`–`C010`) scheduled for tomorrow across **10:00 AM – 04:00 PM**
- **3 field technicians** (`T001`–`T003`) with specialty matching and strict slot capacity
- **4 waiting-list customers** (`W001`–`W004`) ready for automated promotion whenever a booked slot opens

### How FixCare AI Solves It
1. **Automates pre-visit confirmation calls** through a browser-based **Voice & Text Calling Centre** (`🎙️ Voice Mode` + `💬 Text Mode`).
2. **Handles real bilingual conversations naturally**, including DTMF shortcuts (`1`/`2`/`3`/`7`), Hindi/Hinglish/English speech, Devanagari transcripts, follow-up FAQ questions, and warm *"Is there anything else I can help you with?"* wrap-up turns.
3. **Protects schedule integrity** with deterministic slot availability checks and a database-level uniqueness constraint so double-booking is impossible.
4. **Escalates high-risk or ungrounded cases cleanly** to a **Human Handoff Queue** rather than guessing time slots or inventing repair prices.

---

## 2. How Everything Works End-to-End

```mermaid
flowchart TD
    Cust(["Customer (Voice Mic / Text / DTMF)"]) -->|"Voice Mode: st.audio_input()"| STT["Speech-to-Text (Gemini Audio + Whisper fallback)"]
    Cust -->|"Text Mode / Quick Reply"| GraphEntry["process_customer_message() / LangGraph"]
    STT -->|"Hindi / Hinglish / English text"| GraphEntry

    GraphEntry --> A1["Agent 1: Calling Agent<br/>Confirm (1) · Cancel (2) · Reschedule (3) · Invalid (7) · No Answer · DNC"]
    A1 -->|"Confirm / Reschedule / Question"| A2["Agent 2: Detail Agent<br/>Gemini Structured JSON + Rule Guards + FAISS RAG"]
    A1 -->|"Cancel"| A3["Agent 3: Decision Agent<br/>Atomic Slot Check + Waitlist Auto-Promotion"]
    A1 -->|"Invalid Retry / No Answer / DNC"| Persist["PostgreSQL + MongoDB + LangSmith"]

    A2 -->|"Urgent Hazard / Unknown Cost / Validation Error"| Handoff["Human Review Queue (MongoDB + Visits)"]
    A2 -->|"Structured JSON + Grounded RAG"| A3

    A3 -->|"Confirmed / Rescheduled / Cancelled"| WrapUp["Warm Wrap-Up ('Anything else I can help you with?')"]
    WrapUp -->|"Follow-up FAQ or Reschedule"| A2
    WrapUp -->|"Goodbye / End Call"| Persist
    A3 -->|"Slot Full / Clarification Needed"| Cust

    Persist --> TTS["Text-to-Speech (edge-tts: en-IN-NeerjaNeural / hi-IN-SwaraNeural)"]
    TTS --> Speaker(["AI Spoken Audio Playback + Live Dashboard Update"])
```

### Step-by-Step Conversation Lifecycle
1. **Call Initiation**: Select a customer (`C001`–`C010`) and click **Start Call**. The **Calling Agent** checks Do-Not-Call (`do_not_call`) compliance first, greets the customer by name, and synthesizes spoken audio (`edge-tts`) in Voice Mode.
2. **Customer Speech / Text Capture**:
   - In **Voice Mode**, `st.audio_input()` records push-to-talk audio (`WAV`/`WEBM`), deduplicates it by SHA-256 hash, and sends the bytes to `voice/speech_to_text.py` (Google Gemini multimodal audio with automatic fallback across Gemini models + optional local Whisper fallback).
   - In **Text Mode** (or when a microphone is unavailable), customers type naturally in Hindi, Hinglish, or English—or use one-click Quick Customer Utterances.
3. **Intent & Detail Extraction (`Calling Agent` → `Detail Agent`)**:
   - **Calling Agent** (`agents/calling_agent.py`) handles DTMF choices (`1` confirm, `2` cancel, `3` reschedule, `7` invalid retry), `No answer`, and `Do not call again` suppression, logging every attempt to PostgreSQL `call_responses`.
   - **Detail Agent** (`agents/detail_agent.py`) invokes Google Gemini (`with_structured_output(ExtractedRepairDetails)`) plus deterministic bilingual/Devanagari safety guards to extract `appliance`, `problem`, `landmark`, `preferred_time`, `language`, and `urgent`.
   - **RAG Grounding** (`rag/retriever.py`): Customer questions (e.g., *"Inspection charge kitna hai?"*, *"What appliances do you repair?"*) are answered strictly from `rag/faq.txt` and `rag/price_list.txt` via FAISS similarity search. Generic fee questions automatically default to the customer's booked appliance; unknown repair estimates (e.g., compressor replacement cost) trigger `human_handoff = True` without ever inventing prices.
4. **Deterministic Scheduling & Decision Making (`Decision Agent`)**:
   - **Decision Agent** (`agents/decision_agent.py`) runs deterministic PostgreSQL queries inside an atomic transaction (`commit_schedule_assignment`), never letting an LLM invent technician slots.
   - Cancelled or vacated slots are automatically offered/assigned to priority customers on the **Waiting List** (`W001`–`W004`).
   - Every decision records a concise one-line `decision_reason`.
5. **Conversational Wrap-Up & Spoken Response**:
   - Once a booking is confirmed, rescheduled, retained, or cancelled, the session transitions to **`wrap_up`** (*"Is there anything else I can help you with today?"*).
   - Customers can ask follow-up FAQ questions, adjust their slot or landmark again, say goodbye in Hindi/Hinglish/English to end the call politely, or click **End Call**.
   - Every AI response is converted to natural Indian English (`en-IN-NeerjaNeural`) or Hindi (`hi-IN-SwaraNeural`) audio via `voice/text_to_speech.py` and rendered with an inline HTML5 `<audio>` player (respecting the **Speaker / Muted** toggle).

### Critical Scheduling & Extraction Rules Enforced
1. **Never overwrite booked appliance from an FAQ question**: If Rahul (`C001`, Refrigerator) asks *"What is the AC inspection charge?"*, his appointment remains `Refrigerator` while RAG answers `AC inspection charge: ₹499`.
2. **Rescheduling requires an explicit new slot**: Pressing `3` and saying *"keep my existing slot"* retains the existing confirmed slot (`retained_existing_slot`) rather than erroneously marking it rescheduled; vague phrases like *"after lunch, maybe"* set `preferred_time = "Unclear"` and request an exact 1-hour slot (or escalate if still ambiguous).
3. **Database-enforced double-booking prevention**: All slot assignments check technician availability inside a PostgreSQL transaction guarded by `UNIQUE (technician_id, visit_date, time_slot)`.

---

## 3. Complete Technology Stack

| Layer | Technology | Why & Where It Is Used |
| --- | --- | --- |
| **Core Language** | Python 3.12 | Backend orchestration, agents, database engines, and test suite |
| **Interactive Frontend** | Streamlit (`>=1.40.0`) | 7-page operations dashboard, `st.audio_input()` microphone capture, and cached state navigation |
| **Multi-Agent Orchestration** | LangGraph (`StateGraph`) | Stateful conditional routing across `Calling Agent` → `Detail Agent` → `Decision Agent` → `record_outcome` |
| **LLM & Structured Output** | LangChain + Google Gemini (`gemini-3.1-flash-lite`) | Bilingual Hindi/Hinglish/English NLU with Pydantic `ExtractedRepairDetails` schema validation |
| **Speech-to-Text (STT)** | `google-genai` Multimodal Audio + Whisper fallback | Transcribes Hindi, Hinglish, and English customer speech (`voice/speech_to_text.py`) |
| **Text-to-Speech (TTS)** | `edge-tts` (`en-IN-NeerjaNeural`, `hi-IN-SwaraNeural`) | Synthesizes natural spoken Indian English and Hindi agent replies (`voice/text_to_speech.py`) |
| **RAG Knowledge Base** | FAISS (`faiss-cpu`) + TF-IDF L2 Embeddings | Grounded FAQ and inspection-fee retrieval from `rag/faq.txt` & `rag/price_list.txt` (`rag/retriever.py`) |
| **Schema Validation** | Pydantic v2 | Strict JSON validation and controlled validation-error recovery testing |
| **Relational Database** | PostgreSQL (`SQLAlchemy` + `psycopg2-binary`, Neon Cloud) | Customers, visits, technicians, waiting list, call responses, and `final_schedule` |
| **Document Database** | MongoDB (`pymongo[srv]`, MongoDB Atlas) | Multi-turn transcripts, extracted JSON payloads, execution logs, and human handoff queue |
| **Observability & Tracing** | LangSmith (`@traceable`) | End-to-end run tracing covering both normal execution and recovered validation errors |
| **Testing & Config** | Pytest, `python-dotenv`, Docker Compose | 21 automated tests across voice, interactive wrap-up, core scenarios, RAG, and DB constraints |

---

## 4. Dual-Database Architecture: Why PostgreSQL & MongoDB

FixCare AI pairs a relational database and a document store so each workload uses the data model best suited to its guarantees:

| Database | Collections / Tables Stored | Why It Belongs Here |
| --- | --- | --- |
| **PostgreSQL** | `customers`, `visits`, `technicians`, `waiting_list`, `call_responses`, `final_schedule` | Enforces foreign keys, ACID booking transactions, DNC compliance flags, and `CONSTRAINT uq_technician_date_slot UNIQUE (technician_id, visit_date, time_slot)` so two customers can never share a technician slot. |
| **MongoDB** | `call_transcripts`, `agent_logs`, `human_handoffs` | Stores variable-length multi-turn transcripts, evolving bilingual NLU JSON extractions, RAG answers, LangSmith trace metadata, and supervisor-resolvable escalation records. |

### Operational Reference Queries

```sql
-- Tomorrow's Technician Schedule Query (PostgreSQL)
SELECT fs.technician_id, t.name AS technician_name, fs.visit_date, fs.time_slot,
       COALESCE(fs.customer_id, fs.wait_id) AS assigned_id, fs.appliance,
       fs.booking_status, fs.decision_reason
FROM final_schedule fs
JOIN technicians t ON fs.technician_id = t.technician_id
WHERE fs.visit_date = CURRENT_DATE + INTERVAL '1 day'
ORDER BY fs.technician_id, fs.time_slot;
```

```javascript
// Active Human Handoff Cases Query (MongoDB)
db.human_handoffs.find(
    { resolved: false },
    { _id: 0 }
).sort({ priority: 1, created_at: -1 });
```

---

## 5. Dashboard Pages & Edge-Case Coverage

### 7-Page Operations Console
1. **Overview (`pages/overview.py`)**: Live operational KPIs (booked, confirmed, cancelled, rescheduled, unanswered, human review, waiting pool, technician utilization), status breakdown, tomorrow's visual calendar, and visit roster.
2. **Call Simulator / Voice Centre (`pages/call_simulator.py`)**:
   - **Interactive Call**: Unified Voice Mode (`st.audio_input` + `edge-tts` + HTML5 `<audio>`) & Text Mode with `Start/Restart`, `Speaker/Muted`, `End Call`, `Reset`, live `AI SAYS` / `CUSTOMER SAYS` display, live transcript, agent trace, wrap-up loop, and structured JSON card.
   - **Scenario Testing**: Immediate 8-scenario validation suite with per-scenario `Run` buttons and live progress bar.
3. **Technician Schedule (`pages/schedule.py`)**: Visual technician timetable, detailed ledger, SQL query inspector, and CSV export (`fixcare_tomorrow_schedule.csv`).
4. **Waiting List (`pages/waiting_list.py`)**: Standby customer queue (`W001`–`W004`) with automated slot promotion and manual open-slot allocation.
5. **Human Review (`pages/human_review.py`)**: High-priority safety alerts (`burning smell`) and ambiguous/unknown escalations with supervisor resolution workflow.
6. **Agent Logs (`pages/agent_logs.py`)**: MongoDB transcripts, extracted JSON documents, one-click success & controlled validation-failure trace generators, and LangSmith links.
7. **Scenario Verification (`pages/test_results.py`)**: One-click end-to-end verification suite with live incremental progress across all 8 edge-case scenarios.

### Eight Core Edge-Case Scenarios Covered
| # | Customer Input / Behaviour | Verified System Outcome |
| --- | --- | --- |
| 1 | Presses `7` | Invalid DTMF detected, logged to `call_responses`, retry requested |
| 2 | `No answer` | Visit recorded as `unanswered` for follow-up |
| 3 | Confirms, then unavailable (`11 AM` → `03:00 PM`) | Releases old slot, reallocates technician at `03:00 PM`, updates schedule |
| 4 | `"Come sometime after lunch, maybe"` | Sets `preferred_time = "Unclear"` (never guesses `2 PM`), requests exact 1-hour slot or escalates |
| 5 | Requests `12:00 PM` (full across all 3 technicians) | Prevents double booking and offers deterministic open slots (`02:00 PM`, `03:00 PM`, `04:00 PM`) |
| 6 | Reports burning smell / sparks | Immediate high-priority safety warning and urgent human handoff |
| 7 | Asks unknown repair cost (e.g., compressor replacement) | Refuses ungrounded price invention and escalates to human support |
| 8 | Says `"Do not call again"` | Persists `customers.do_not_call = TRUE`, releases slots, blocks all future calls |

Additional artifacts included in the repo:
- **10 Bilingual JSONL Examples**: `data/training_examples.jsonl` (Hindi, Hinglish, and English utterance-to-JSON pairs).
- **Platform Integration Architecture**: `docs/integration_design.md` (REST APIs, webhooks, idempotency, retries, and failure handling).
- **Recorded Verification & Traces**: `docs/test_results.md` and `docs/architecture.md`.

---

## 6. Repository Structure

```text
FixCare-AI/
├── app.py                       # Streamlit entry point, secrets sync, health & sidebar nav
├── ui_cache.py                  # Cached read views with explicit write invalidation
├── ui_styles.py                 # Navy/blue operations theme, KPI cards & chat bubbles
├── docker-compose.yml           # Local PostgreSQL 16 + MongoDB 7 services
├── requirements.txt             # Python dependencies (including google-genai & edge-tts)
├── .env.example                 # Environment variable template
├── agents/
│   ├── calling_agent.py         # Agent 1: Outbound call, DTMF, DNC & no-answer routing
│   ├── detail_agent.py          # Agent 2: Bilingual Gemini/rule extraction + FAISS RAG
│   └── decision_agent.py        # Agent 3: Deterministic scheduler & waitlist promotion
├── graph/
│   ├── state.py                 # Shared AgentState TypedDict
│   └── workflow.py              # LangGraph StateGraph, sequential wrap-up & LangSmith tracing
├── voice/
│   ├── __init__.py              # Voice package exports
│   ├── audio_utils.py           # MIME detection, SHA-256 deduplication & speech formatting
│   ├── speech_to_text.py        # Hindi/Hinglish/English STT (Gemini audio + Whisper fallback)
│   └── text_to_speech.py        # Neural Indian voice synthesis (edge-tts) + Hindi localization
├── database/
│   ├── schema.sql               # PostgreSQL schema & uq_technician_date_slot constraint
│   ├── postgres.py              # SQLAlchemy/psycopg2 atomic scheduling engine
│   ├── mongodb.py               # PyMongo transcript, log & handoff persistence
│   └── seed_data.py             # Baseline seeder & demo reset utility
├── rag/
│   ├── faq.txt                  # Service & policy FAQ knowledge base
│   ├── price_list.txt           # Official appliance inspection fee schedule
│   └── retriever.py             # FAISS vector retriever with unknown-price escalation
├── data/
│   ├── customers.json           # 10 booked visits
│   ├── technicians.json         # 3 technicians
│   ├── waiting_list.json        # 4 waiting-list customers
│   └── training_examples.jsonl  # 10 bilingual JSONL NLU examples
├── pages/
│   ├── overview.py              # Operational KPIs & schedule snapshot
│   ├── call_simulator.py        # FixCare AI Voice Centre (Voice, Text & Scenario Testing)
│   ├── schedule.py              # Technician matrix, SQL inspector & CSV export
│   ├── waiting_list.py          # Waiting-list pool & slot allocation
│   ├── human_review.py          # Priority human handoff & resolution queue
│   ├── agent_logs.py            # MongoDB transcripts & LangSmith traces
│   └── test_results.py          # One-click 8-scenario verification suite
├── tests/
│   ├── test_interactive_call.py # Sequential interactive call, wrap-up & rules 1-3
│   ├── test_scenarios.py        # 8-scenario, RAG, waitlist & failure recovery suite
│   └── test_voice.py            # Audio utilities, edge-tts, STT fallback & Devanagari routing
└── docs/
    ├── architecture.md          # System flow diagram & database queries
    ├── integration_design.md    # REST/Webhook booking platform integration design
    └── test_results.md          # Recorded scenario outputs & trace references
```

---

## 7. Quick Local Setup

### 1. Start PostgreSQL & MongoDB
```bash
docker compose up -d
```

### 2. Configure Environment
```bash
cp .env.example .env
# Populate DATABASE_URL, MONGODB_URI, GOOGLE_API_KEY, and LANGCHAIN_API_KEY in .env
```
> Note: If `GOOGLE_API_KEY` is omitted, FixCare AI's deterministic bilingual NLU engine still supports Text Mode and all automated workflow tests; `GOOGLE_API_KEY` (or local Whisper) enables live Gemini structured extraction and browser microphone speech transcription.

### 3. Install Dependencies & Seed Databases
```bash
pip install -r requirements.txt
python -m database.seed_data
```

### 4. Run Automated Tests (21 Tests)
```bash
pytest -v
```

### 5. Launch the Dashboard
```bash
streamlit run app.py
```

---

## 8. Live Deployment (Streamlit Community Cloud)

- **Deployed App**: https://fixcare-ai.streamlit.app/

1. **Provision Hosted Databases (Free Tier)**:
   - **PostgreSQL**: Create a free database on **Neon** (`neon.tech`) or **Supabase** and copy its `postgresql://...` URI.
   - **MongoDB**: Create a free M0 cluster on **MongoDB Atlas**, allow network access from `0.0.0.0/0`, and copy its `mongodb+srv://...` URI.
2. **Deploy on [share.streamlit.io](https://share.streamlit.io)**:
   - Repository: `ek-coder/FixCare-AI` · Branch: `main` · Main file path: `app.py`
3. **Add Secrets (App Settings → Secrets)**:
   ```toml
   DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require"
   MONGODB_URI = "mongodb+srv://USER:PASSWORD@CLUSTER.mongodb.net/?retryWrites=true&w=majority"
   MONGODB_DB = "fixcare_logs"

   GOOGLE_API_KEY = "your-gemini-api-key"
   GEMINI_MODEL = "gemini-3.1-flash-lite"

   LANGCHAIN_TRACING_V2 = "true"
   LANGCHAIN_API_KEY = "your-langsmith-api-key"
   LANGCHAIN_PROJECT = "fixcare-ai-scheduling"
   LANGCHAIN_ENDPOINT = "https://api.smith.langchain.com"
   ```
4. **Launch**: On first boot, `app.py` automatically creates the PostgreSQL schema and seeds the 10 visits, 3 technicians, and 4 waiting-list customers.
