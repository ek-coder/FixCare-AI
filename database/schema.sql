-- FixCare AI PostgreSQL Relational Schema

CREATE TABLE IF NOT EXISTS customers (
    customer_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    phone VARCHAR(30) NOT NULL,
    address TEXT NOT NULL,
    landmark VARCHAR(200),
    language_pref VARCHAR(30) DEFAULT 'English',
    do_not_call BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS technicians (
    technician_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    specialty TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS visits (
    visit_id VARCHAR(20) PRIMARY KEY,
    customer_id VARCHAR(20) NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    appliance VARCHAR(100) NOT NULL,
    reported_issue TEXT,
    visit_date DATE NOT NULL,
    time_slot VARCHAR(20) NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'booked',
    urgent BOOLEAN NOT NULL DEFAULT FALSE,
    notes TEXT,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS waiting_list (
    wait_id VARCHAR(20) PRIMARY KEY,
    customer_name VARCHAR(120) NOT NULL,
    phone VARCHAR(30) NOT NULL,
    appliance VARCHAR(100) NOT NULL,
    reported_issue TEXT,
    landmark VARCHAR(200),
    preferred_slot VARCHAR(20),
    priority INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(30) NOT NULL DEFAULT 'waiting',
    assigned_technician_id VARCHAR(20) REFERENCES technicians(technician_id),
    assigned_slot VARCHAR(20),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS call_responses (
    id SERIAL PRIMARY KEY,
    customer_id VARCHAR(20) NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    visit_id VARCHAR(20) REFERENCES visits(visit_id) ON DELETE SET NULL,
    raw_input TEXT NOT NULL,
    dtmf_choice VARCHAR(30),
    parsed_action VARCHAR(50),
    agent_reply TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS final_schedule (
    id SERIAL PRIMARY KEY,
    technician_id VARCHAR(20) NOT NULL REFERENCES technicians(technician_id) ON DELETE CASCADE,
    visit_date DATE NOT NULL,
    time_slot VARCHAR(20) NOT NULL,
    customer_id VARCHAR(20) REFERENCES customers(customer_id) ON DELETE SET NULL,
    wait_id VARCHAR(20) REFERENCES waiting_list(wait_id) ON DELETE SET NULL,
    appliance VARCHAR(100) NOT NULL,
    booking_status VARCHAR(30) NOT NULL,
    decision_reason TEXT NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_technician_date_slot UNIQUE (technician_id, visit_date, time_slot)
);
