"""PostgreSQL database access layer for FixCare AI."""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)

DEFAULT_DATABASE_URL = "postgresql+psycopg2://fixcare:fixcare_password@localhost:5432/fixcare_db"
STANDARD_SLOTS = ["10:00 AM", "11:00 AM", "12:00 PM", "02:00 PM", "03:00 PM", "04:00 PM"]


def get_tomorrow_date() -> date:
    """Return tomorrow's date for scheduling."""
    return date.today() + timedelta(days=1)


_engine: Optional[Engine] = None
_last_error: Optional[str] = None


def _sanitize_error(msg: str) -> str:
    """Redact credentials inside connection URIs before displaying diagnostics."""
    import re
    return re.sub(r"://[^/@]+@", "://***:***@", str(msg))


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL).strip()
    if url.startswith("psql "):
        url = url[5:].strip()
    if (url.startswith("'") and url.endswith("'")) or (url.startswith('"') and url.endswith('"')):
        url = url[1:-1].strip()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg2://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


def reset_engine() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(
            get_database_url(),
            pool_pre_ping=False,
            pool_size=5,
            max_overflow=5,
            pool_recycle=180,
            connect_args={"connect_timeout": 8},
            future=True,
        )
    return _engine


def init_schema() -> None:
    """Execute database/schema.sql idempotently."""
    schema_path = Path(__file__).parent / "schema.sql"
    sql_text = schema_path.read_text(encoding="utf-8")
    engine = get_engine()
    with engine.begin() as conn:
        for stmt in [s.strip() for s in sql_text.split(";") if s.strip()]:
            conn.execute(text(stmt))


def check_connection() -> bool:
    global _last_error
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        _last_error = None
        return True
    except Exception as exc:
        _last_error = _sanitize_error(str(exc))
        return False


def get_last_error() -> Optional[str]:
    return _last_error


def get_all_customers_with_visits() -> List[Dict[str, Any]]:
    query = text("""
        SELECT
            c.customer_id, c.name, c.phone, c.address, c.landmark,
            c.language_pref, c.do_not_call,
            v.visit_id, v.appliance, v.reported_issue, v.visit_date,
            v.time_slot, v.status, v.urgent, v.notes, v.updated_at
        FROM customers c
        JOIN visits v ON c.customer_id = v.customer_id
        ORDER BY c.customer_id
    """)
    with get_engine().connect() as conn:
        rows = conn.execute(query).mappings().all()
    return [dict(r) for r in rows]


def get_customer_visit(customer_id: str) -> Optional[Dict[str, Any]]:
    query = text("""
        SELECT
            c.customer_id, c.name, c.phone, c.address, c.landmark,
            c.language_pref, c.do_not_call,
            v.visit_id, v.appliance, v.reported_issue, v.visit_date,
            v.time_slot, v.status, v.urgent, v.notes, v.updated_at
        FROM customers c
        JOIN visits v ON c.customer_id = v.customer_id
        WHERE c.customer_id = :customer_id
        LIMIT 1
    """)
    with get_engine().connect() as conn:
        row = conn.execute(query, {"customer_id": customer_id}).mappings().first()
    return dict(row) if row else None


def get_technicians() -> List[Dict[str, Any]]:
    query = text("SELECT technician_id, name, specialty, active FROM technicians WHERE active = TRUE ORDER BY technician_id")
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(query).mappings().all()]


def get_waiting_list() -> List[Dict[str, Any]]:
    query = text("""
        SELECT wait_id, customer_name, phone, appliance, reported_issue, landmark,
               preferred_slot, priority, status, assigned_technician_id, assigned_slot, created_at
        FROM waiting_list
        ORDER BY priority ASC, wait_id ASC
    """)
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(query).mappings().all()]


def get_final_schedule(visit_date: Optional[date] = None) -> List[Dict[str, Any]]:
    target_date = visit_date or get_tomorrow_date()
    query = text("""
        SELECT
            fs.id,
            fs.technician_id,
            t.name AS technician_name,
            t.specialty,
            fs.visit_date,
            fs.time_slot,
            fs.customer_id,
            c.name AS customer_name,
            fs.wait_id,
            w.customer_name AS waiting_customer_name,
            fs.appliance,
            fs.booking_status,
            fs.decision_reason,
            fs.updated_at
        FROM final_schedule fs
        JOIN technicians t ON fs.technician_id = t.technician_id
        LEFT JOIN customers c ON fs.customer_id = c.customer_id
        LEFT JOIN waiting_list w ON fs.wait_id = w.wait_id
        WHERE fs.visit_date = :visit_date
        ORDER BY fs.technician_id,
                 CASE fs.time_slot
                     WHEN '10:00 AM' THEN 1
                     WHEN '11:00 AM' THEN 2
                     WHEN '12:00 PM' THEN 3
                     WHEN '02:00 PM' THEN 4
                     WHEN '03:00 PM' THEN 5
                     WHEN '04:00 PM' THEN 6
                     ELSE 99
                 END
    """)
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(query, {"visit_date": target_date}).mappings().all()]


def has_seeded_visits() -> bool:
    """Fast existence check used on dashboard startup."""
    with get_engine().connect() as conn:
        return bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM visits)")).scalar())


def get_call_responses(customer_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if customer_id:
        query = text("""
            SELECT id, customer_id, visit_id, raw_input, dtmf_choice, parsed_action, agent_reply, created_at
            FROM call_responses WHERE customer_id = :cid ORDER BY created_at DESC
        """)
        params = {"cid": customer_id}
    else:
        query = text("""
            SELECT id, customer_id, visit_id, raw_input, dtmf_choice, parsed_action, agent_reply, created_at
            FROM call_responses ORDER BY created_at DESC
        """)
        params = {}
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(query, params).mappings().all()]


def log_call_response(
    customer_id: str,
    visit_id: Optional[str],
    raw_input: str,
    dtmf_choice: Optional[str],
    parsed_action: str,
    agent_reply: str,
) -> None:
    query = text("""
        INSERT INTO call_responses (customer_id, visit_id, raw_input, dtmf_choice, parsed_action, agent_reply)
        VALUES (:customer_id, :visit_id, :raw_input, :dtmf_choice, :parsed_action, :agent_reply)
    """)
    with get_engine().begin() as conn:
        conn.execute(
            query,
            {
                "customer_id": customer_id,
                "visit_id": visit_id,
                "raw_input": raw_input,
                "dtmf_choice": dtmf_choice,
                "parsed_action": parsed_action,
                "agent_reply": agent_reply,
            },
        )


def set_do_not_call(customer_id: str, value: bool = True) -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE customers SET do_not_call = :val WHERE customer_id = :cid"),
            {"val": value, "cid": customer_id},
        )


def update_customer_landmark(customer_id: str, landmark: str) -> None:
    if not landmark:
        return
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE customers SET landmark = :lm WHERE customer_id = :cid"),
            {"lm": landmark, "cid": customer_id},
        )


def update_visit_status(
    visit_id: str,
    status: str,
    time_slot: Optional[str] = None,
    appliance: Optional[str] = None,
    reported_issue: Optional[str] = None,
    urgent: Optional[bool] = None,
    notes: Optional[str] = None,
) -> None:
    updates = ["status = :status", "updated_at = CURRENT_TIMESTAMP"]
    params: Dict[str, Any] = {"visit_id": visit_id, "status": status}
    if time_slot is not None:
        updates.append("time_slot = :time_slot")
        params["time_slot"] = time_slot
    if appliance is not None:
        updates.append("appliance = :appliance")
        params["appliance"] = appliance
    if reported_issue is not None:
        updates.append("reported_issue = :reported_issue")
        params["reported_issue"] = reported_issue
    if urgent is not None:
        updates.append("urgent = :urgent")
        params["urgent"] = urgent
    if notes is not None:
        updates.append("notes = :notes")
        params["notes"] = notes
    sql = f"UPDATE visits SET {', '.join(updates)} WHERE visit_id = :visit_id"
    with get_engine().begin() as conn:
        conn.execute(text(sql), params)


def release_customer_slots(customer_id: str, visit_date: Optional[date] = None) -> List[Dict[str, Any]]:
    """Remove any scheduled slot held by customer_id and return freed (technician_id, time_slot) pairs."""
    target_date = visit_date or get_tomorrow_date()
    with get_engine().begin() as conn:
        rows = conn.execute(
            text("""
                DELETE FROM final_schedule
                WHERE customer_id = :cid AND visit_date = :vdate
                RETURNING technician_id, time_slot
            """),
            {"cid": customer_id, "vdate": target_date},
        ).mappings().all()
    return [dict(r) for r in rows]


def find_available_technician_for_slot(
    time_slot: str,
    appliance: Optional[str] = None,
    visit_date: Optional[date] = None,
    exclude_customer_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Deterministically find a free technician for a given time_slot, preferring specialty match."""
    target_date = visit_date or get_tomorrow_date()
    with get_engine().connect() as conn:
        techs = [
            dict(r)
            for r in conn.execute(
                text("""
                    SELECT t.technician_id, t.name, t.specialty
                    FROM technicians t
                    WHERE t.active = TRUE
                      AND t.technician_id NOT IN (
                          SELECT fs.technician_id
                          FROM final_schedule fs
                          WHERE fs.visit_date = :vdate
                            AND fs.time_slot = :slot
                            AND (:excl IS NULL OR fs.customer_id IS DISTINCT FROM :excl)
                      )
                    ORDER BY t.technician_id
                """),
                {"vdate": target_date, "slot": time_slot, "excl": exclude_customer_id},
            ).mappings().all()
        ]
    if not techs:
        return None
    if appliance:
        app_lower = appliance.lower()
        for tech in techs:
            if app_lower in tech["specialty"].lower():
                return tech
    return techs[0]


def get_available_slots(visit_date: Optional[date] = None) -> List[str]:
    """Return list of standard time slots that still have at least one free technician in a single query."""
    target_date = visit_date or get_tomorrow_date()
    with get_engine().connect() as conn:
        tech_count = conn.execute(
            text("SELECT COUNT(*) FROM technicians WHERE active = TRUE")
        ).scalar_one()
        counts = dict(
            conn.execute(
                text("""
                    SELECT time_slot, COUNT(*)
                    FROM final_schedule
                    WHERE visit_date = :vdate
                    GROUP BY time_slot
                """),
                {"vdate": target_date},
            ).all()
        )
    return [slot for slot in STANDARD_SLOTS if counts.get(slot, 0) < tech_count]


def assign_schedule_slot(
    technician_id: str,
    time_slot: str,
    appliance: str,
    booking_status: str,
    decision_reason: str,
    customer_id: Optional[str] = None,
    wait_id: Optional[str] = None,
    visit_date: Optional[date] = None,
) -> bool:
    """Assign a technician slot in final_schedule; enforces UNIQUE(technician_id, visit_date, time_slot)."""
    target_date = visit_date or get_tomorrow_date()
    with get_engine().begin() as conn:
        if customer_id:
            existing_same = conn.execute(
                text("""
                    SELECT id FROM final_schedule
                    WHERE technician_id = :tid AND visit_date = :vdate AND time_slot = :slot AND customer_id = :cid
                """),
                {"tid": technician_id, "vdate": target_date, "slot": time_slot, "cid": customer_id},
            ).first()
            if existing_same:
                conn.execute(
                    text("""
                        UPDATE final_schedule
                        SET appliance = :app, booking_status = :status, decision_reason = :reason, updated_at = CURRENT_TIMESTAMP
                        WHERE id = :id
                    """),
                    {"app": appliance, "status": booking_status, "reason": decision_reason, "id": existing_same[0]},
                )
                return True
            conn.execute(
                text("DELETE FROM final_schedule WHERE customer_id = :cid AND visit_date = :vdate"),
                {"cid": customer_id, "vdate": target_date},
            )
        try:
            conn.execute(
                text("""
                    INSERT INTO final_schedule
                        (technician_id, visit_date, time_slot, customer_id, wait_id, appliance, booking_status, decision_reason)
                    VALUES
                        (:tid, :vdate, :slot, :cid, :wid, :app, :status, :reason)
                """),
                {
                    "tid": technician_id,
                    "vdate": target_date,
                    "slot": time_slot,
                    "cid": customer_id,
                    "wid": wait_id,
                    "app": appliance,
                    "status": booking_status,
                    "reason": decision_reason,
                },
            )
            return True
        except IntegrityError:
            return False


def commit_schedule_assignment(
    customer_id: str,
    visit_id: str,
    target_slot: str,
    appliance: str,
    reported_issue: Optional[str],
    desired_status: str,
    decision_reason: str,
    booked_slot: str,
    visit_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Atomically verify technician availability, commit final_schedule, and update visits in one DB transaction."""
    if target_slot not in STANDARD_SLOTS:
        return {"assigned": False, "technician": None, "freed_slots": [], "invalid_slot": True}

    target_date = visit_date or get_tomorrow_date()
    with get_engine().begin() as conn:
        existing_row = conn.execute(
            text("""
                SELECT technician_id, time_slot
                FROM final_schedule
                WHERE customer_id = :cid AND visit_date = :vdate
                LIMIT 1
            """),
            {"cid": customer_id, "vdate": target_date},
        ).mappings().first()
        existing_tid = existing_row["technician_id"] if existing_row else None

        techs = [
            dict(r)
            for r in conn.execute(
                text("""
                    SELECT t.technician_id, t.name, t.specialty
                    FROM technicians t
                    WHERE t.active = TRUE
                      AND t.technician_id NOT IN (
                          SELECT fs.technician_id
                          FROM final_schedule fs
                          WHERE fs.visit_date = :vdate
                            AND fs.time_slot = :slot
                            AND fs.customer_id IS DISTINCT FROM :cid
                      )
                    ORDER BY t.technician_id
                """),
                {"vdate": target_date, "slot": target_slot, "cid": customer_id},
            ).mappings().all()
        ]
        if not techs:
            return {"assigned": False, "technician": None, "freed_slots": [], "invalid_slot": False}

        app_lower = (appliance or "").lower()
        techs.sort(
            key=lambda t: (
                0 if (app_lower and app_lower in t["specialty"].lower()) else 1,
                0 if (existing_tid and t["technician_id"] == existing_tid) else 1,
                t["technician_id"],
            )
        )
        chosen_tech = techs[0]

        freed_slots: List[Dict[str, Any]] = []
        if target_slot != booked_slot:
            freed_rows = conn.execute(
                text("""
                    DELETE FROM final_schedule
                    WHERE customer_id = :cid AND visit_date = :vdate AND time_slot <> :slot
                    RETURNING technician_id, time_slot
                """),
                {"cid": customer_id, "vdate": target_date, "slot": target_slot},
            ).mappings().all()
            freed_slots = [dict(r) for r in freed_rows]

        tech_id = chosen_tech["technician_id"]
        full_reason = (
            f"Rescheduled to {target_slot} with {chosen_tech['name']} ({tech_id})"
            if desired_status == "rescheduled"
            else (
                decision_reason
                if decision_reason
                else f"Customer available; confirmed {target_slot} with {chosen_tech['name']} ({tech_id})"
            )
        )

        existing_same = conn.execute(
            text("""
                SELECT id FROM final_schedule
                WHERE technician_id = :tid AND visit_date = :vdate AND time_slot = :slot AND customer_id = :cid
            """),
            {"tid": tech_id, "vdate": target_date, "slot": target_slot, "cid": customer_id},
        ).first()
        try:
            if existing_same:
                conn.execute(
                    text("""
                        UPDATE final_schedule
                        SET appliance = :app, booking_status = :status, decision_reason = :reason, updated_at = CURRENT_TIMESTAMP
                        WHERE id = :id
                    """),
                    {"app": appliance, "status": desired_status, "reason": full_reason, "id": existing_same[0]},
                )
            else:
                conn.execute(
                    text("DELETE FROM final_schedule WHERE customer_id = :cid AND visit_date = :vdate"),
                    {"cid": customer_id, "vdate": target_date},
                )
                conn.execute(
                    text("""
                        INSERT INTO final_schedule
                            (technician_id, visit_date, time_slot, customer_id, appliance, booking_status, decision_reason)
                        VALUES
                            (:tid, :vdate, :slot, :cid, :app, :status, :reason)
                    """),
                    {
                        "tid": tech_id,
                        "vdate": target_date,
                        "slot": target_slot,
                        "cid": customer_id,
                        "app": appliance,
                        "status": desired_status,
                        "reason": full_reason,
                    },
                )
        except IntegrityError:
            return {"assigned": False, "technician": None, "freed_slots": [], "invalid_slot": False}

        conn.execute(
            text("""
                UPDATE visits
                SET status = :status,
                    time_slot = :slot,
                    appliance = :app,
                    reported_issue = COALESCE(:issue, reported_issue),
                    notes = :notes,
                    updated_at = CURRENT_TIMESTAMP
                WHERE visit_id = :vid
            """),
            {
                "status": desired_status,
                "slot": target_slot,
                "app": appliance,
                "issue": reported_issue,
                "notes": full_reason,
                "vid": visit_id,
            },
        )
        return {
            "assigned": True,
            "technician": chosen_tech,
            "reason": full_reason,
            "freed_slots": freed_slots,
            "invalid_slot": False,
        }


def allocate_waiting_customer_to_slot(
    technician_id: str,
    time_slot: str,
    visit_date: Optional[date] = None,
) -> Optional[Dict[str, Any]]:
    """Find highest-priority waiting customer and assign them atomically in a single transaction."""
    target_date = visit_date or get_tomorrow_date()
    with get_engine().begin() as conn:
        tech = conn.execute(
            text("SELECT technician_id, name, specialty FROM technicians WHERE technician_id = :tid"),
            {"tid": technician_id},
        ).mappings().first()
        waiting = [
            dict(r)
            for r in conn.execute(
                text("SELECT * FROM waiting_list WHERE status = 'waiting' ORDER BY priority ASC, wait_id ASC")
            ).mappings().all()
        ]
        if not waiting or not tech:
            return None

        chosen = None
        for w in waiting:
            if w["preferred_slot"] == time_slot and w["appliance"].lower() in tech["specialty"].lower():
                chosen = w
                break
        if not chosen:
            for w in waiting:
                if w["preferred_slot"] == time_slot:
                    chosen = w
                    break
        if not chosen:
            for w in waiting:
                if w["appliance"].lower() in tech["specialty"].lower():
                    chosen = w
                    break
        if not chosen:
            chosen = waiting[0]

        reason = f"Vacant {time_slot} slot allocated from waiting list"
        try:
            conn.execute(
                text("""
                    INSERT INTO final_schedule
                        (technician_id, visit_date, time_slot, wait_id, appliance, booking_status, decision_reason)
                    VALUES
                        (:tid, :vdate, :slot, :wid, :app, 'assigned', :reason)
                """),
                {
                    "tid": technician_id,
                    "vdate": target_date,
                    "slot": time_slot,
                    "wid": chosen["wait_id"],
                    "app": chosen["appliance"],
                    "reason": reason,
                },
            )
        except IntegrityError:
            return None

        conn.execute(
            text("""
                UPDATE waiting_list
                SET status = 'assigned',
                    assigned_technician_id = :tid,
                    assigned_slot = :slot
                WHERE wait_id = :wid
            """),
            {"tid": technician_id, "slot": time_slot, "wid": chosen["wait_id"]},
        )

    chosen["assigned_technician_id"] = technician_id
    chosen["assigned_technician_name"] = tech["name"]
    chosen["assigned_slot"] = time_slot
    chosen["status"] = "assigned"
    return chosen


def _compute_metrics(visits: List[Dict[str, Any]], waiting: List[Dict[str, Any]], sched_count: int, tech_count: int) -> Dict[str, Any]:
    total_visits = len(visits)
    confirmed = sum(1 for v in visits if v["status"] == "confirmed")
    cancelled = sum(1 for v in visits if v["status"] in ("cancelled", "do_not_call"))
    rescheduled = sum(1 for v in visits if v["status"] == "rescheduled")
    unanswered = sum(1 for v in visits if v["status"] == "unanswered")
    human_review = sum(1 for v in visits if v["status"] in ("human_handoff", "clarification_needed"))
    booked_pending = sum(1 for v in visits if v["status"] == "booked")
    waiting_remaining = sum(1 for w in waiting if w["status"] == "waiting")
    waiting_assigned = sum(1 for w in waiting if w["status"] == "assigned")
    total_capacity = max(tech_count * len(STANDARD_SLOTS), 1)
    utilization_pct = round((sched_count / total_capacity) * 100, 1)

    return {
        "total_visits": total_visits,
        "confirmed": confirmed,
        "cancelled": cancelled,
        "rescheduled": rescheduled,
        "unanswered": unanswered,
        "human_review": human_review,
        "booked_pending": booked_pending,
        "waiting_remaining": waiting_remaining,
        "waiting_assigned": waiting_assigned,
        "scheduled_slots": sched_count,
        "total_capacity": total_capacity,
        "utilization_pct": utilization_pct,
    }


def get_overview_metrics(visit_date: Optional[date] = None) -> Dict[str, Any]:
    target_date = visit_date or get_tomorrow_date()
    with get_engine().connect() as conn:
        visits = [dict(r) for r in conn.execute(text("SELECT status, urgent FROM visits")).mappings().all()]
        waiting = [dict(r) for r in conn.execute(text("SELECT status FROM waiting_list")).mappings().all()]
        sched_count = conn.execute(
            text("SELECT COUNT(*) FROM final_schedule WHERE visit_date = :vdate"),
            {"vdate": target_date},
        ).scalar_one()
        tech_count = conn.execute(text("SELECT COUNT(*) FROM technicians WHERE active = TRUE")).scalar_one()
    return _compute_metrics(visits, waiting, sched_count, tech_count)


def get_overview_bundle(visit_date: Optional[date] = None) -> Dict[str, Any]:
    """Fetch all Overview page datasets on a single database connection."""
    target_date = visit_date or get_tomorrow_date()
    with get_engine().connect() as conn:
        visits = [
            dict(r)
            for r in conn.execute(
                text("""
                    SELECT c.customer_id, c.name, c.phone, c.address, c.landmark,
                           c.language_pref, c.do_not_call,
                           v.visit_id, v.appliance, v.reported_issue, v.visit_date,
                           v.time_slot, v.status, v.urgent, v.notes, v.updated_at
                    FROM customers c
                    JOIN visits v ON c.customer_id = v.customer_id
                    ORDER BY c.customer_id
                """)
            ).mappings().all()
        ]
        waiting = [dict(r) for r in conn.execute(text("SELECT status FROM waiting_list")).mappings().all()]
        techs = [
            dict(r)
            for r in conn.execute(
                text("SELECT technician_id, name, specialty, active FROM technicians WHERE active = TRUE ORDER BY technician_id")
            ).mappings().all()
        ]
        schedule = [
            dict(r)
            for r in conn.execute(
                text("""
                    SELECT fs.id, fs.technician_id, t.name AS technician_name, t.specialty,
                           fs.visit_date, fs.time_slot, fs.customer_id, c.name AS customer_name,
                           fs.wait_id, w.customer_name AS waiting_customer_name,
                           fs.appliance, fs.booking_status, fs.decision_reason, fs.updated_at
                    FROM final_schedule fs
                    JOIN technicians t ON fs.technician_id = t.technician_id
                    LEFT JOIN customers c ON fs.customer_id = c.customer_id
                    LEFT JOIN waiting_list w ON fs.wait_id = w.wait_id
                    WHERE fs.visit_date = :visit_date
                    ORDER BY fs.technician_id
                """),
                {"visit_date": target_date},
            ).mappings().all()
        ]
    metrics = _compute_metrics(visits, waiting, len(schedule), len(techs))
    return {
        "metrics": metrics,
        "schedule": schedule,
        "technicians": techs,
        "visits": visits,
    }
