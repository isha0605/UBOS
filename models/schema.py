SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS products (
    product_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    price REAL NOT NULL CHECK(price >= 0),
    stock_quantity INTEGER NOT NULL CHECK(stock_quantity >= 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads (
    lead_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    contact_info TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('New', 'Contacted', 'Converted')),
    value REAL NOT NULL CHECK(value >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('Open', 'In Progress', 'Closed')),
    priority TEXT NOT NULL CHECK(priority IN ('Low', 'Medium', 'High')),
    assigned_to TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
    sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    total_price REAL NOT NULL CHECK(total_price >= 0),
    timestamp TEXT NOT NULL,
    FOREIGN KEY(product_id) REFERENCES products(product_id)
);

CREATE TABLE IF NOT EXISTS commitments (
    commitment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    source_module TEXT NOT NULL CHECK(source_module IN ('CRM', 'Sales', 'Inventory', 'Helpdesk')),
    related_entity_id INTEGER,
    owner_name TEXT NOT NULL,
    department TEXT NOT NULL,
    promised_deadline TEXT NOT NULL,
    current_status TEXT NOT NULL CHECK(current_status IN ('On Track', 'At Risk', 'Delayed', 'Completed')),
    risk_level TEXT NOT NULL CHECK(risk_level IN ('Low', 'Medium', 'High')),
    impact_note TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS commitment_timeline (
    timeline_id INTEGER PRIMARY KEY AUTOINCREMENT,
    commitment_id INTEGER NOT NULL,
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(commitment_id) REFERENCES commitments(commitment_id)
);

CREATE TABLE IF NOT EXISTS inventory_confidence (
    confidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_item_id INTEGER NOT NULL UNIQUE,
    confidence_score INTEGER NOT NULL,
    confidence_level TEXT NOT NULL CHECK(confidence_level IN ('High', 'Medium', 'Low')),
    last_verified_at TEXT,
    warehouse_consistency_status TEXT NOT NULL CHECK(warehouse_consistency_status IN ('Consistent', 'Mismatch', 'Unverified')),
    qc_status TEXT NOT NULL CHECK(qc_status IN ('Passed', 'Pending', 'Failed')),
    damaged_reports_count INTEGER NOT NULL DEFAULT 0,
    unresolved_ticket_count INTEGER NOT NULL DEFAULT 0,
    stock_movement_frequency INTEGER NOT NULL DEFAULT 0,
    stale_record_days INTEGER NOT NULL DEFAULT 0,
    dispatch_risk TEXT NOT NULL CHECK(dispatch_risk IN ('Low', 'Medium', 'High')),
    notes TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(inventory_item_id) REFERENCES products(product_id)
);

CREATE TABLE IF NOT EXISTS inventory_confidence_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    confidence_id INTEGER NOT NULL,
    previous_score INTEGER NOT NULL,
    new_score INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(confidence_id) REFERENCES inventory_confidence(confidence_id)
);

CREATE TABLE IF NOT EXISTS phantom_stock_analysis (
    analysis_id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_item_id INTEGER NOT NULL UNIQUE,
    phantom_risk_score INTEGER NOT NULL,
    phantom_risk_level TEXT NOT NULL CHECK(phantom_risk_level IN ('Low', 'Medium', 'High', 'Critical')),
    stale_inventory_days INTEGER NOT NULL DEFAULT 0,
    dispatch_failure_count INTEGER NOT NULL DEFAULT 0,
    warehouse_mismatch_count INTEGER NOT NULL DEFAULT 0,
    manual_adjustment_frequency INTEGER NOT NULL DEFAULT 0,
    unresolved_inventory_tickets INTEGER NOT NULL DEFAULT 0,
    damaged_report_count INTEGER NOT NULL DEFAULT 0,
    movement_inconsistency_score INTEGER NOT NULL DEFAULT 0,
    unofficial_reservation_flag INTEGER NOT NULL DEFAULT 0,
    last_verified_at TEXT,
    risk_reason TEXT NOT NULL,
    recommended_action TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(inventory_item_id) REFERENCES products(product_id)
);
"""
