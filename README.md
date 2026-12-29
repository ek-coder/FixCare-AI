# FixCare AI: Multi-Agent Voice Assistant for Intelligent Appliance Repair Scheduling

FixCare AI is an industry-ready multi-agent prototype that automates outbound customer appointment confirmations, extracts bilingual (Hindi, Hinglish, and English) repair details, answers policy and inspection-fee questions via Retrieval-Augmented Generation (RAG), and builds a conflict-free technician schedule for the next business day.

## Key Capabilities
- **Multi-Agent LangGraph Orchestration**: Connects a **Calling Agent** (DTMF, DNC, retry, and no-answer handling), **Detail Agent** (bilingual structured extraction + FAISS RAG), and **Decision Agent** (deterministic technician slot allocation and waiting-list promotion).
- **Zero-Hallucination Scheduling & Pricing**:
  - Uses deterministic PostgreSQL availability queries and a `UNIQUE (technician_id, visit_date, time_slot)` constraint to eliminate double booking.
  - Answers FAQs and inspection charges strictly from `rag/faq.txt` and `rag/price_list.txt` using FAISS vector retrieval, escalating unknown repair estimates to human support.
- **Safety & Edge-Case Handling**:
  - Escalates burning-smell/electrical-hazard reports to high-priority human review.
  - Never guesses vague time preferences (e.g., *"after lunch, maybe"*); requests clarification or human review.
  - Automatically promotes waiting-list customers (`W001`–`W004`) when a booked visit is cancelled or vacated.
- **Dual-Database Architecture & Observability**:
  - **PostgreSQL** for structured relational schedules, customer DNC state, and booking constraints.
  - **MongoDB** for unstructured transcripts, extracted JSON, agent logs, and human handoff queues.
  - **LangSmith** tracing for both successful runs and controlled validation error recovery.
- **Interactive 7-Page Streamlit Operations Dashboard**: Overview KPIs, Call Simulator, Technician Schedule (with CSV export), Waiting List, Human Review Queue, Agent Logs & Traces, and Automated Scenario Verification.

## Repository Structure

```text
FixCare-AI/
├── app.py                      # Streamlit entry point & navigation
├── ui_styles.py                # Shared dashboard theme & components
├── docker-compose.yml          # PostgreSQL 16 + MongoDB 7 services
├── requirements.txt            # Python dependencies
├── .env.example                # Environment variable template
├── agents/
│   ├── calling_agent.py        # Agent 1: Outbound call & DTMF routing
│   ├── detail_agent.py         # Agent 2: Bilingual extraction & RAG
│   └── decision_agent.py       # Agent 3: Deterministic scheduler & waitlist
├── graph/
│   ├── state.py                # Shared AgentState TypedDict
│   └── workflow.py             # LangGraph StateGraph + LangSmith tracing
├── database/
│   ├── schema.sql              # Relational schema & uniqueness constraints
│   ├── postgres.py             # SQLAlchemy/psycopg2 scheduling engine
│   ├── mongodb.py              # PyMongo transcript & handoff persistence
│   └── seed_data.py            # Baseline seeder & demo reset utility
├── rag/
│   ├── faq.txt                 # Service & policy FAQ knowledge base
│   ├── price_list.txt          # Official inspection fee schedule
│   └── retriever.py            # FAISS vector retriever
├── data/
│   ├── customers.json          # 10 booked visits
│   ├── technicians.json        # 3 technicians
│   ├── waiting_list.json       # 4 waiting customers
│   └── training_examples.jsonl # 10 bilingual fine-tuning JSONL examples
├── pages/
│   ├── overview.py             # Operational KPIs & schedule snapshot
│   ├── call_simulator.py       # Live Hindi/English call simulator
│   ├── schedule.py             # Technician matrix, SQL & CSV export
│   ├── waiting_list.py         # Waiting list pool & slot allocation
│   ├── human_review.py         # Priority human handoff & resolution queue
│   ├── agent_logs.py           # MongoDB transcripts & LangSmith traces
│   └── test_results.py         # One-click 8-scenario verification suite
├── tests/
│   └── test_scenarios.py       # Automated pytest verification suite
└── docs/
    ├── architecture.md         # System design, Mermaid diagram & DB queries
    ├── integration_design.md   # REST/Webhook platform integration design
    └── test_results.md         # Recorded scenario outputs & trace samples
```

## Quick Setup

### 1. Start PostgreSQL & MongoDB
```bash
docker compose up -d
```

### 2. Configure Environment
```bash
cp .env.example .env
# Optionally populate GOOGLE_API_KEY and LANGCHAIN_API_KEY in .env
```
> Note: If `GOOGLE_API_KEY` is omitted, FixCare AI automatically activates its built-in deterministic bilingual Hindi/English NLU engine so all workflows and tests execute seamlessly offline.

### 3. Install Dependencies & Seed Databases
```bash
pip install -r requirements.txt
python -m database.seed_data
```

### 4. Run Automated Tests
```bash
pytest -v
```

### 5. Launch the Dashboard
```bash
streamlit run app.py
```

## Deploy on Streamlit Community Cloud

1. **Provision Managed Databases (Free Tier)**:
   - **PostgreSQL**: Create a free database on **Neon** (`neon.tech`) or **Supabase** and copy its `postgresql://...` connection URI.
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
4. **Open the App**: On first launch, `app.py` automatically creates the PostgreSQL schema and seeds the 10 visits, 3 technicians, and 4 waiting-list customers.
