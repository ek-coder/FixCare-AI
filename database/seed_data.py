"""Seed and reset PostgreSQL and MongoDB with FixCare AI baseline operational data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from sqlalchemy import text

from database import mongodb, postgres

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Initial technician assignments for the 10 pre-booked visits tomorrow.
# 10:00 AM, 11:00 AM, and 12:00 PM are fully booked across the 3 technicians;
# 02:00 PM has 1 booking (C010) and 2 free slots; 03:00 PM and 04:00 PM are open.
INITIAL_TECH_ALLOCATION: Dict[str, str] = {
    "C001": "T001",  # 10:00 AM - Refrigerator
    "C002": "T002",  # 10:00 AM - Television
    "C003": "T003",  # 10:00 AM - Refrigerator
    "C004": "T001",  # 11:00 AM - Air Conditioner
    "C005": "T003",  # 11:00 AM - Washing Machine
    "C006": "T002",  # 11:00 AM - Air Conditioner
    "C007": "T002",  # 12:00 PM - Microwave
    "C008": "T001",  # 12:00 PM - Dishwasher
    "C009": "T003",  # 12:00 PM - Air Conditioner
    "C010": "T003",  # 02:00 PM - Washing Machine
}


def reset_and_seed() -> None:
    """Truncate and re-seed PostgreSQL and MongoDB with clean baseline data."""
    postgres.init_schema()
    engine = postgres.get_engine()
    tomorrow = postgres.get_tomorrow_date()

    customers = json.loads((DATA_DIR / "customers.json").read_text(encoding="utf-8"))
    technicians = json.loads((DATA_DIR / "technicians.json").read_text(encoding="utf-8"))
    waiting_list = json.loads((DATA_DIR / "waiting_list.json").read_text(encoding="utf-8"))

    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE TABLE final_schedule, call_responses, waiting_list, visits, technicians, customers RESTART IDENTITY CASCADE")
        )

        for tech in technicians:
            conn.execute(
                text("INSERT INTO technicians (technician_id, name, specialty, active) VALUES (:technician_id, :name, :specialty, :active)"),
                tech,
            )

        for cust in customers:
            conn.execute(
                text("""
                    INSERT INTO customers (customer_id, name, phone, address, landmark, language_pref, do_not_call)
                    VALUES (:customer_id, :name, :phone, :address, :landmark, :language_pref, :do_not_call)
                """),
                {
                    "customer_id": cust["customer_id"],
                    "name": cust["name"],
                    "phone": cust["phone"],
                    "address": cust["address"],
                    "landmark": cust["landmark"],
                    "language_pref": cust["language_pref"],
                    "do_not_call": cust.get("do_not_call", False),
                },
            )

            visit_id = f"V{cust['customer_id'][1:]}"
            conn.execute(
                text("""
                    INSERT INTO visits (visit_id, customer_id, appliance, reported_issue, visit_date, time_slot, status, urgent)
                    VALUES (:visit_id, :customer_id, :appliance, :reported_issue, :visit_date, :time_slot, :status, :urgent)
                """),
                {
                    "visit_id": visit_id,
                    "customer_id": cust["customer_id"],
                    "appliance": cust["appliance"],
                    "reported_issue": cust["reported_issue"],
                    "visit_date": tomorrow,
                    "time_slot": cust["time_slot"],
                    "status": cust.get("status", "booked"),
                    "urgent": cust.get("urgent", False),
                },
            )

            tech_id = INITIAL_TECH_ALLOCATION[cust["customer_id"]]
            conn.execute(
                text("""
                    INSERT INTO final_schedule (technician_id, visit_date, time_slot, customer_id, appliance, booking_status, decision_reason)
                    VALUES (:technician_id, :visit_date, :time_slot, :customer_id, :appliance, 'booked', 'Pre-scheduled booking awaiting confirmation')
                """),
                {
                    "technician_id": tech_id,
                    "visit_date": tomorrow,
                    "time_slot": cust["time_slot"],
                    "customer_id": cust["customer_id"],
                    "appliance": cust["appliance"],
                },
            )

        for wait in waiting_list:
            conn.execute(
                text("""
                    INSERT INTO waiting_list (wait_id, customer_name, phone, appliance, reported_issue, landmark, preferred_slot, priority, status)
                    VALUES (:wait_id, :customer_name, :phone, :appliance, :reported_issue, :landmark, :preferred_slot, :priority, :status)
                """),
                wait,
            )

    if mongodb.check_connection():
        mongodb.clear_all_logs()


if __name__ == "__main__":
    reset_and_seed()
    print("FixCare AI databases seeded successfully.")
