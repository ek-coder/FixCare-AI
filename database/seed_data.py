"""Seed and reset PostgreSQL and MongoDB with FixCare AI baseline operational data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from psycopg2.extras import execute_values
from sqlalchemy import text

from database import mongodb, postgres

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

INITIAL_TECH_ALLOCATION: Dict[str, str] = {
    "C001": "T001",
    "C002": "T002",
    "C003": "T003",
    "C004": "T001",
    "C005": "T003",
    "C006": "T002",
    "C007": "T002",
    "C008": "T001",
    "C009": "T003",
    "C010": "T003",
}


def reset_and_seed() -> None:
    """Truncate and re-seed PostgreSQL and MongoDB using bulk execute_values inserts."""
    engine = postgres.get_engine()
    tomorrow = postgres.get_tomorrow_date()

    customers = json.loads((DATA_DIR / "customers.json").read_text(encoding="utf-8"))
    technicians = json.loads((DATA_DIR / "technicians.json").read_text(encoding="utf-8"))
    waiting_list = json.loads((DATA_DIR / "waiting_list.json").read_text(encoding="utf-8"))

    tech_tuples = [(t["technician_id"], t["name"], t["specialty"], t["active"]) for t in technicians]
    cust_tuples = [
        (
            c["customer_id"],
            c["name"],
            c["phone"],
            c["address"],
            c["landmark"],
            c["language_pref"],
            c.get("do_not_call", False),
        )
        for c in customers
    ]
    visit_tuples = [
        (
            f"V{c['customer_id'][1:]}",
            c["customer_id"],
            c["appliance"],
            c["reported_issue"],
            tomorrow,
            c["time_slot"],
            c.get("status", "booked"),
            c.get("urgent", False),
        )
        for c in customers
    ]
    sched_tuples = [
        (
            INITIAL_TECH_ALLOCATION[c["customer_id"]],
            tomorrow,
            c["time_slot"],
            c["customer_id"],
            c["appliance"],
            "booked",
            "Pre-scheduled booking awaiting confirmation",
        )
        for c in customers
    ]
    wait_tuples = [
        (
            w["wait_id"],
            w["customer_name"],
            w["phone"],
            w["appliance"],
            w["reported_issue"],
            w["landmark"],
            w["preferred_slot"],
            w["priority"],
            w["status"],
        )
        for w in waiting_list
    ]

    def _do_seed() -> None:
        with engine.begin() as conn:
            conn.execute(
                text("TRUNCATE TABLE final_schedule, call_responses, waiting_list, visits, technicians, customers RESTART IDENTITY CASCADE")
            )
            raw_cur = conn.connection.cursor()
            execute_values(
                raw_cur,
                "INSERT INTO technicians (technician_id, name, specialty, active) VALUES %s",
                tech_tuples,
            )
            execute_values(
                raw_cur,
                "INSERT INTO customers (customer_id, name, phone, address, landmark, language_pref, do_not_call) VALUES %s",
                cust_tuples,
            )
            execute_values(
                raw_cur,
                "INSERT INTO visits (visit_id, customer_id, appliance, reported_issue, visit_date, time_slot, status, urgent) VALUES %s",
                visit_tuples,
            )
            execute_values(
                raw_cur,
                "INSERT INTO final_schedule (technician_id, visit_date, time_slot, customer_id, appliance, booking_status, decision_reason) VALUES %s",
                sched_tuples,
            )
            execute_values(
                raw_cur,
                "INSERT INTO waiting_list (wait_id, customer_name, phone, appliance, reported_issue, landmark, preferred_slot, priority, status) VALUES %s",
                wait_tuples,
            )

    try:
        _do_seed()
    except Exception:
        postgres.init_schema()
        _do_seed()

    try:
        mongodb.clear_all_logs()
    except Exception:
        pass


if __name__ == "__main__":
    reset_and_seed()
    print("FixCare AI databases seeded successfully.")
