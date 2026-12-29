"""MongoDB persistence layer for transcripts, extracted JSON, decision logs, and human handoffs."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from pymongo import DESCENDING, MongoClient

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)

DEFAULT_MONGODB_URI = "mongodb://localhost:27017"
DEFAULT_MONGODB_DB = "fixcare_logs"

_client: Optional[MongoClient] = None
_last_error: Optional[str] = None


def _sanitize_error(msg: str) -> str:
    import re
    return re.sub(r"://[^/@]+@", "://***:***@", str(msg))


def reset_client() -> None:
    global _client
    if _client is not None:
        _client.close()
        _client = None


def get_mongo_client() -> MongoClient:
    global _client
    if _client is None:
        uri = os.getenv("MONGODB_URI", DEFAULT_MONGODB_URI).strip()
        if (uri.startswith("'") and uri.endswith("'")) or (uri.startswith('"') and uri.endswith('"')):
            uri = uri[1:-1].strip()
        _client = MongoClient(uri, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000)
    return _client


def get_db():
    db_name = os.getenv("MONGODB_DB", DEFAULT_MONGODB_DB)
    return get_mongo_client()[db_name]


def check_connection() -> bool:
    global _last_error
    try:
        get_mongo_client().admin.command("ping")
        _last_error = None
        return True
    except Exception as exc:
        _last_error = _sanitize_error(str(exc))
        return False


def get_last_error() -> Optional[str]:
    return _last_error


def clear_all_logs() -> None:
    from concurrent.futures import ThreadPoolExecutor

    db = get_db()
    with ThreadPoolExecutor(max_workers=3) as pool:
        f1 = pool.submit(db.call_transcripts.delete_many, {})
        f2 = pool.submit(db.human_handoffs.delete_many, {})
        f3 = pool.submit(db.agent_logs.delete_many, {})
        f1.result()
        f2.result()
        f3.result()


def save_interaction_log(
    customer_id: str,
    visit_id: Optional[str],
    transcript: List[str],
    extracted_data: Dict[str, Any],
    decision: str,
    reason: str,
    human_handoff: bool,
    handoff_priority: str = "normal",
    execution_status: str = "success",
    langsmith_run_id: Optional[str] = None,
    langsmith_url: Optional[str] = None,
    rag_response: Optional[str] = None,
    error_message: Optional[str] = None,
    customer_name: Optional[str] = None,
    appliance: Optional[str] = None,
    nlu_engine: Optional[str] = None,
) -> str:
    """Persist full interaction document to call_transcripts and mirror handoffs if escalated."""
    from concurrent.futures import ThreadPoolExecutor

    db = get_db()
    now = datetime.now(timezone.utc).isoformat()
    doc: Dict[str, Any] = {
        "customer_id": customer_id,
        "customer_name": customer_name or customer_id,
        "visit_id": visit_id,
        "appliance": appliance or extracted_data.get("appliance"),
        "transcript": transcript,
        "extracted_data": extracted_data,
        "rag_response": rag_response,
        "decision": decision,
        "reason": reason,
        "human_handoff": human_handoff,
        "handoff_priority": handoff_priority if human_handoff else "none",
        "execution_status": execution_status,
        "nlu_engine": nlu_engine or "local-nlu-fallback",
        "error_message": error_message,
        "langsmith_run_id": langsmith_run_id,
        "langsmith_url": langsmith_url,
        "resolved": False if human_handoff else True,
        "created_at": now,
    }
    res = db.call_transcripts.insert_one(doc)
    agent_log_doc = {
        "customer_id": customer_id,
        "decision": decision,
        "reason": reason,
        "execution_status": execution_status,
        "langsmith_run_id": langsmith_run_id,
        "langsmith_url": langsmith_url,
        "error_message": error_message,
        "created_at": now,
    }

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_log = pool.submit(db.agent_logs.insert_one, agent_log_doc)
        if human_handoff:
            handoff_doc = {
                "transcript_ref": str(res.inserted_id),
                "customer_id": customer_id,
                "customer_name": customer_name or customer_id,
                "visit_id": visit_id,
                "appliance": appliance or extracted_data.get("appliance") or "Unknown",
                "issue": extracted_data.get("problem") or reason,
                "priority": handoff_priority,
                "decision": decision,
                "reason": reason,
                "transcript": transcript,
                "extracted_data": extracted_data,
                "resolved": False,
                "resolution_note": None,
                "created_at": now,
            }
            pool.submit(db.human_handoffs.insert_one, handoff_doc).result()
        f_log.result()
    return str(res.inserted_id)


def get_all_transcripts(limit: int = 50) -> List[Dict[str, Any]]:
    db = get_db()
    docs = list(db.call_transcripts.find({}, {"_id": 0}).sort("created_at", DESCENDING).limit(limit))
    return docs


def get_human_handoff_cases(include_resolved: bool = True) -> List[Dict[str, Any]]:
    """Query MongoDB for human handoff cases sorted by urgency priority."""
    db = get_db()
    query: Dict[str, Any] = {} if include_resolved else {"resolved": False}
    docs = list(db.human_handoffs.find(query, {"_id": 0}).sort("created_at", DESCENDING))
    priority_rank = {"high": 0, "urgent": 0, "normal": 1, "low": 2}
    docs.sort(key=lambda d: (d.get("resolved", False), priority_rank.get(d.get("priority", "normal"), 1)))
    return docs


def resolve_human_handoff(customer_id: str, resolution_note: str) -> None:
    db = get_db()
    db.human_handoffs.update_many(
        {"customer_id": customer_id, "resolved": False},
        {"$set": {"resolved": True, "resolution_note": resolution_note, "resolved_at": datetime.now(timezone.utc).isoformat()}},
    )
    db.call_transcripts.update_many(
        {"customer_id": customer_id, "human_handoff": True},
        {"$set": {"resolved": True, "resolution_note": resolution_note}},
    )
