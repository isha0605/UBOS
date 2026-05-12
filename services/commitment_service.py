from datetime import datetime, timedelta


COMMITMENT_STATUSES = ["On Track", "At Risk", "Delayed", "Completed"]
RISK_LEVELS = ["Low", "Medium", "High"]
SOURCE_MODULES = ["CRM", "Sales", "Inventory", "Helpdesk"]
DEPARTMENTS = ["Sales", "Support", "Operations", "Inventory", "Customer Success"]
HIGH_VALUE_LEAD = 50000
HIGH_VALUE_SALE = 5000


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_deadline(value):
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def default_deadline(days):
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")


def add_timeline_event(db, commitment_id, actor, event_type, note):
    db.execute(
        """
        INSERT INTO commitment_timeline
            (commitment_id, actor, event_type, note, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (commitment_id, actor, event_type, note, now()),
    )


def create_commitment(
    db,
    title,
    description,
    source_module,
    related_entity_id,
    owner_name,
    department,
    promised_deadline,
    impact_note,
    actor="System",
):
    timestamp = now()
    cursor = db.execute(
        """
        INSERT INTO commitments
            (
                title, description, source_module, related_entity_id, owner_name,
                department, promised_deadline, current_status, risk_level,
                impact_note, created_at, completed_at
            )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'On Track', 'Low', ?, ?, NULL)
        """,
        (
            title,
            description,
            source_module,
            related_entity_id,
            owner_name,
            department,
            promised_deadline,
            impact_note,
            timestamp,
        ),
    )
    commitment_id = cursor.lastrowid
    add_timeline_event(
        db,
        commitment_id,
        actor,
        "Created",
        f"Commitment created from {source_module}.",
    )
    evaluate_commitment(db, commitment_id)
    return commitment_id


def evaluate_commitment(db, commitment_id):
    commitment = db.execute(
        "SELECT * FROM commitments WHERE commitment_id = ?", (commitment_id,)
    ).fetchone()
    if commitment is None or commitment["current_status"] == "Completed":
        return

    status = "On Track"
    risk = "Low"
    notes = []
    deadline = parse_deadline(commitment["promised_deadline"])
    today = datetime.now()

    if deadline:
        if deadline.date() < today.date():
            status = "Delayed"
            risk = "High"
            notes.append("Deadline has passed.")
        elif deadline.date() <= (today + timedelta(days=2)).date():
            status = "At Risk"
            risk = "Medium"
            notes.append("Deadline is approaching.")

    source = commitment["source_module"]
    related_id = commitment["related_entity_id"]

    if source == "Inventory" and related_id:
        product = db.execute(
            "SELECT * FROM products WHERE product_id = ?", (related_id,)
        ).fetchone()
        if product and product["stock_quantity"] <= 0:
            status = "At Risk"
            risk = "High"
            notes.append("Related product is out of stock.")
        elif product and product["stock_quantity"] <= 5 and status != "Delayed":
            status = "At Risk"
            risk = max_risk(risk, "Medium")
            notes.append("Related product is low on stock.")

    if source == "Helpdesk" and related_id:
        ticket = db.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (related_id,)
        ).fetchone()
        if ticket and ticket["priority"] == "High" and ticket["status"] != "Closed":
            status = "At Risk" if status != "Delayed" else status
            risk = "High"
            notes.append("High-priority ticket is still unresolved.")

    old_status = commitment["current_status"]
    old_risk = commitment["risk_level"]
    if status != old_status or risk != old_risk:
        db.execute(
            """
            UPDATE commitments
            SET current_status = ?, risk_level = ?
            WHERE commitment_id = ?
            """,
            (status, risk, commitment_id),
        )
        add_timeline_event(
            db,
            commitment_id,
            "CommitSense",
            "Risk Evaluation",
            " ".join(notes) or f"Status changed to {status}.",
        )


def evaluate_all_commitments(db):
    rows = db.execute(
        "SELECT commitment_id FROM commitments WHERE current_status != 'Completed'"
    ).fetchall()
    for row in rows:
        evaluate_commitment(db, row["commitment_id"])
    db.commit()


def complete_commitment(db, commitment_id, actor, note):
    db.execute(
        """
        UPDATE commitments
        SET current_status = 'Completed', risk_level = 'Low', completed_at = ?
        WHERE commitment_id = ?
        """,
        (now(), commitment_id),
    )
    add_timeline_event(db, commitment_id, actor, "Completed", note or "Commitment completed.")


def update_commitment_status(db, commitment_id, status, risk_level, actor, note):
    completed_at = now() if status == "Completed" else None
    db.execute(
        """
        UPDATE commitments
        SET current_status = ?, risk_level = ?, completed_at = ?
        WHERE commitment_id = ?
        """,
        (status, risk_level, completed_at, commitment_id),
    )
    add_timeline_event(
        db,
        commitment_id,
        actor,
        "Status Update",
        note or f"Status set to {status} with {risk_level} risk.",
    )


def deadline_label(commitment):
    deadline = parse_deadline(commitment["promised_deadline"])
    if not deadline:
        return "No deadline"
    if commitment["current_status"] == "Completed":
        return "Completed"
    delta = deadline.date() - datetime.now().date()
    if delta.days < 0:
        return f"{abs(delta.days)} day(s) overdue"
    if delta.days == 0:
        return "Due today"
    return f"{delta.days} day(s) left"


def deadline_class(commitment):
    status = commitment["current_status"]
    if status == "Completed":
        return "success"
    if status == "Delayed":
        return "danger"
    if status == "At Risk":
        return "warning"
    return "success"


def commitment_metrics(db):
    total = db.execute("SELECT COUNT(*) FROM commitments").fetchone()[0]
    completed = db.execute(
        "SELECT COUNT(*) FROM commitments WHERE current_status = 'Completed'"
    ).fetchone()[0]
    active = db.execute(
        "SELECT COUNT(*) FROM commitments WHERE current_status != 'Completed'"
    ).fetchone()[0]
    delayed = db.execute(
        "SELECT COUNT(*) FROM commitments WHERE current_status = 'Delayed'"
    ).fetchone()[0]
    at_risk = db.execute(
        "SELECT COUNT(*) FROM commitments WHERE current_status = 'At Risk'"
    ).fetchone()[0]
    breaches = db.execute(
        """
        SELECT COUNT(*) FROM commitments
        WHERE current_status != 'Completed'
          AND DATE(promised_deadline) < DATE('now', 'localtime')
        """
    ).fetchone()[0]
    avg_row = db.execute(
        """
        SELECT AVG(julianday(completed_at) - julianday(created_at))
        FROM commitments
        WHERE completed_at IS NOT NULL
        """
    ).fetchone()
    avg_fulfillment = avg_row[0] if avg_row and avg_row[0] is not None else 0
    completion_rate = round((completed / total) * 100, 1) if total else 0
    trust_score = max(0, round(100 - (at_risk * 8) - (delayed * 15) - (breaches * 10), 1))
    return {
        "total": total,
        "active": active,
        "delayed": delayed,
        "at_risk": at_risk,
        "completed": completed,
        "completion_rate": completion_rate,
        "avg_fulfillment": round(avg_fulfillment, 1),
        "breaches": breaches,
        "trust_score": trust_score,
    }


def department_reliability(db):
    rows = db.execute(
        """
        SELECT
            department,
            COUNT(*) AS total,
            SUM(CASE WHEN current_status = 'Completed' THEN 1 ELSE 0 END) AS completed
        FROM commitments
        GROUP BY department
        ORDER BY department
        """
    ).fetchall()
    result = []
    for row in rows:
        reliability = round((row["completed"] / row["total"]) * 100, 1) if row["total"] else 0
        result.append({"department": row["department"], "reliability": reliability})
    return result


def max_risk(current, candidate):
    order = {"Low": 1, "Medium": 2, "High": 3}
    return candidate if order[candidate] > order[current] else current


def auto_commitment_for_converted_lead(db, lead_id, name, value):
    if value < HIGH_VALUE_LEAD:
        return None
    existing = db.execute(
        """
        SELECT commitment_id FROM commitments
        WHERE source_module = 'CRM'
          AND related_entity_id = ?
          AND title LIKE 'Enterprise onboarding:%'
        """,
        (lead_id,),
    ).fetchone()
    if existing:
        return existing["commitment_id"]
    return create_commitment(
        db,
        title=f"Enterprise onboarding: {name}",
        description="Complete customer onboarding, kickoff, and account activation.",
        source_module="CRM",
        related_entity_id=lead_id,
        owner_name="Customer Success Lead",
        department="Customer Success",
        promised_deadline=default_deadline(5),
        impact_note="High-value converted lead requires reliable onboarding execution.",
        actor="CRM Automation",
    )


def auto_commitment_for_high_value_sale(db, sale_id, product_name, total_price):
    if total_price < HIGH_VALUE_SALE:
        return None
    return create_commitment(
        db,
        title=f"Delivery commitment: {product_name}",
        description="Coordinate fulfillment and customer delivery confirmation.",
        source_module="Sales",
        related_entity_id=sale_id,
        owner_name="Sales Operations",
        department="Sales",
        promised_deadline=default_deadline(3),
        impact_note=f"High-value sale worth ${total_price:.2f} needs tracked delivery accountability.",
        actor="Sales Automation",
    )


def auto_commitment_for_critical_ticket(db, ticket_id, title):
    existing = db.execute(
        """
        SELECT commitment_id FROM commitments
        WHERE source_module = 'Helpdesk'
          AND related_entity_id = ?
          AND title LIKE 'Critical support resolution:%'
        """,
        (ticket_id,),
    ).fetchone()
    if existing:
        return existing["commitment_id"]
    return create_commitment(
        db,
        title=f"Critical support resolution: {title}",
        description="Resolve high-priority customer issue within the support SLA.",
        source_module="Helpdesk",
        related_entity_id=ticket_id,
        owner_name="Support Lead",
        department="Support",
        promised_deadline=default_deadline(1),
        impact_note="High-priority ticket can affect customer trust and service reliability.",
        actor="Helpdesk Automation",
    )
