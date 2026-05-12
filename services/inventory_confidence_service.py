from datetime import datetime


CONFIDENCE_LEVELS = ["High", "Medium", "Low"]
QC_STATUSES = ["Passed", "Pending", "Failed"]
WAREHOUSE_STATUSES = ["Consistent", "Mismatch", "Unverified"]


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return datetime.now().strftime("%Y-%m-%d")


def parse_date(value):
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def confidence_level(score):
    if score >= 80:
        return "High"
    if score >= 60:
        return "Medium"
    return "Low"


def dispatch_risk(score):
    if score >= 80:
        return "Low"
    if score >= 60:
        return "Medium"
    return "High"


def stale_days(last_verified_at, fallback_at=None):
    verified_at = parse_date(last_verified_at) or parse_date(fallback_at)
    if not verified_at:
        return 0
    return max(0, (datetime.now().date() - verified_at.date()).days)


def inventory_ticket_count(db, product_name):
    pattern = f"%{product_name}%"
    return db.execute(
        """
        SELECT COUNT(*) FROM tickets
        WHERE status != 'Closed'
          AND (
            LOWER(title) LIKE LOWER(?)
            OR LOWER(description) LIKE LOWER(?)
            OR LOWER(title) LIKE '%inventory%'
            OR LOWER(description) LIKE '%inventory%'
            OR LOWER(title) LIKE '%stock%'
            OR LOWER(description) LIKE '%stock%'
          )
        """,
        (pattern, pattern),
    ).fetchone()[0]


def stock_movement_frequency(db, product_id):
    return db.execute(
        """
        SELECT COALESCE(SUM(quantity), 0)
        FROM sales
        WHERE product_id = ?
          AND DATE(timestamp) >= DATE('now', 'localtime', '-7 days')
        """,
        (product_id,),
    ).fetchone()[0]


def ensure_confidence_record(db, product):
    existing = db.execute(
        "SELECT * FROM inventory_confidence WHERE inventory_item_id = ?",
        (product["product_id"],),
    ).fetchone()
    if existing:
        return existing

    timestamp = now()
    db.execute(
        """
        INSERT INTO inventory_confidence
            (
                inventory_item_id, confidence_score, confidence_level,
                last_verified_at, warehouse_consistency_status, qc_status,
                damaged_reports_count, unresolved_ticket_count,
                stock_movement_frequency, stale_record_days, dispatch_risk,
                notes, updated_at
            )
        VALUES (?, 70, 'Medium', NULL, 'Unverified', 'Pending', 0, 0, 0, 0, 'Medium',
                'Initial confidence profile created. Manual verification recommended.', ?)
        """,
        (product["product_id"], timestamp),
    )
    db.commit()
    return db.execute(
        "SELECT * FROM inventory_confidence WHERE inventory_item_id = ?",
        (product["product_id"],),
    ).fetchone()


def calculate_confidence(product, profile, unresolved_tickets, movement_frequency):
    score = 100
    reasons = []
    has_manual_verification = bool(profile["last_verified_at"])
    stale = stale_days(profile["last_verified_at"], product["created_at"])

    if profile["qc_status"] == "Pending":
        score -= 15
        reasons.append("QC pending")
    elif profile["qc_status"] == "Failed":
        score -= 30
        reasons.append("QC failed")

    if not has_manual_verification:
        score -= 12
        reasons.append("Manual verification pending")

    if has_manual_verification and stale > 30:
        score -= 35
        reasons.append(f"No verification in {stale} days")
    elif has_manual_verification and stale > 14:
        score -= 20
        reasons.append(f"No verification in {stale} days")
    elif has_manual_verification and stale > 7:
        score -= 8
        reasons.append(f"Verification is {stale} days old")

    if profile["warehouse_consistency_status"] == "Mismatch":
        score -= 25
        reasons.append("Warehouse mismatch detected")
    elif profile["warehouse_consistency_status"] == "Unverified":
        score -= 10
        reasons.append("Warehouse consistency unverified")

    damaged_reports = int(profile["damaged_reports_count"] or 0)
    if damaged_reports:
        penalty = min(20, damaged_reports * 5)
        score -= penalty
        reasons.append(f"{damaged_reports} damaged report(s)")

    if unresolved_tickets > 3:
        score -= 10
        reasons.append(f"{unresolved_tickets} unresolved inventory ticket(s)")
    elif unresolved_tickets:
        score -= min(8, unresolved_tickets * 2)
        reasons.append(f"{unresolved_tickets} unresolved inventory ticket(s)")

    if movement_frequency > 15:
        score -= 10
        reasons.append("Unusual stock movement frequency")
    elif movement_frequency == 0 and stale > 14:
        score -= 5
        reasons.append("No recent movement and stale verification")

    if product["stock_quantity"] <= 0:
        score -= 20
        reasons.append("No available stock")
    elif product["stock_quantity"] <= 5:
        score -= 5
        reasons.append("Low stock buffer")

    score = max(0, min(100, score))
    return {
        "score": score,
        "level": confidence_level(score),
        "dispatch_risk": dispatch_risk(score),
        "stale_days": stale,
        "reasons": reasons or ["Inventory profile looks reliable"],
        "movement_frequency": movement_frequency,
        "unresolved_tickets": unresolved_tickets,
    }


def record_history(db, confidence_id, previous_score, new_score, reason):
    if previous_score == new_score:
        return
    db.execute(
        """
        INSERT INTO inventory_confidence_history
            (confidence_id, previous_score, new_score, reason, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (confidence_id, previous_score, new_score, reason, now()),
    )


def evaluate_product_confidence(db, product_id):
    product = db.execute(
        "SELECT * FROM products WHERE product_id = ?", (product_id,)
    ).fetchone()
    if not product:
        return None
    profile = ensure_confidence_record(db, product)
    unresolved_tickets = inventory_ticket_count(db, product["name"])
    movement_frequency = stock_movement_frequency(db, product_id)
    result = calculate_confidence(product, profile, unresolved_tickets, movement_frequency)
    previous_score = profile["confidence_score"]
    reason = "; ".join(result["reasons"])
    db.execute(
        """
        UPDATE inventory_confidence
        SET confidence_score = ?,
            confidence_level = ?,
            unresolved_ticket_count = ?,
            stock_movement_frequency = ?,
            stale_record_days = ?,
            dispatch_risk = ?,
            notes = ?,
            updated_at = ?
        WHERE confidence_id = ?
        """,
        (
            result["score"],
            result["level"],
            result["unresolved_tickets"],
            result["movement_frequency"],
            result["stale_days"],
            result["dispatch_risk"],
            reason,
            now(),
            profile["confidence_id"],
        ),
    )
    record_history(db, profile["confidence_id"], previous_score, result["score"], reason)
    return db.execute(
        """
        SELECT inventory_confidence.*, products.name, products.stock_quantity, products.price
        FROM inventory_confidence
        JOIN products ON products.product_id = inventory_confidence.inventory_item_id
        WHERE inventory_confidence.inventory_item_id = ?
        """,
        (product_id,),
    ).fetchone()


def evaluate_all_inventory_confidence(db):
    products = db.execute("SELECT * FROM products").fetchall()
    for product in products:
        evaluate_product_confidence(db, product["product_id"])
    db.commit()


def verify_inventory(db, product_id, actor, note):
    profile = evaluate_product_confidence(db, product_id)
    if not profile:
        return
    db.execute(
        """
        UPDATE inventory_confidence
        SET last_verified_at = ?, warehouse_consistency_status = 'Consistent',
            qc_status = 'Passed', updated_at = ?
        WHERE inventory_item_id = ?
        """,
        (today(), now(), product_id),
    )
    db.execute(
        """
        INSERT INTO inventory_confidence_history
            (confidence_id, previous_score, new_score, reason, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            profile["confidence_id"],
            profile["confidence_score"],
            100,
            f"Verified by {actor}. {note}".strip(),
            now(),
        ),
    )
    evaluate_product_confidence(db, product_id)
    db.commit()


def update_confidence_controls(
    db,
    product_id,
    warehouse_status,
    qc_status,
    damaged_reports_count,
    last_verified_at,
    notes,
):
    if warehouse_status not in WAREHOUSE_STATUSES or qc_status not in QC_STATUSES:
        return False
    profile = evaluate_product_confidence(db, product_id)
    if not profile:
        return False
    db.execute(
        """
        UPDATE inventory_confidence
        SET warehouse_consistency_status = ?, qc_status = ?,
            damaged_reports_count = ?, last_verified_at = ?, notes = ?, updated_at = ?
        WHERE inventory_item_id = ?
        """,
        (
            warehouse_status,
            qc_status,
            max(0, int(damaged_reports_count or 0)),
            last_verified_at or None,
            notes,
            now(),
            product_id,
        ),
    )
    evaluate_product_confidence(db, product_id)
    db.commit()
    return True


def confidence_metrics(db):
    total = db.execute("SELECT COUNT(*) FROM inventory_confidence").fetchone()[0]
    low = db.execute(
        "SELECT COUNT(*) FROM inventory_confidence WHERE confidence_level = 'Low'"
    ).fetchone()[0]
    medium = db.execute(
        "SELECT COUNT(*) FROM inventory_confidence WHERE confidence_level = 'Medium'"
    ).fetchone()[0]
    high = db.execute(
        "SELECT COUNT(*) FROM inventory_confidence WHERE confidence_level = 'High'"
    ).fetchone()[0]
    high_risk = db.execute(
        "SELECT COUNT(*) FROM inventory_confidence WHERE dispatch_risk = 'High'"
    ).fetchone()[0]
    avg_score = db.execute(
        "SELECT COALESCE(AVG(confidence_score), 0) FROM inventory_confidence"
    ).fetchone()[0]
    return {
        "total": total,
        "low": low,
        "medium": medium,
        "high": high,
        "high_risk": high_risk,
        "avg_score": round(avg_score, 1),
    }


def confidence_distribution(db):
    rows = db.execute(
        """
        SELECT confidence_level, COUNT(*) AS count
        FROM inventory_confidence
        GROUP BY confidence_level
        """
    ).fetchall()
    values = {"High": 0, "Medium": 0, "Low": 0}
    for row in rows:
        values[row["confidence_level"]] = row["count"]
    return [{"level": key, "count": value} for key, value in values.items()]


def warehouse_reliability(db):
    rows = db.execute(
        """
        SELECT warehouse_consistency_status AS status, COUNT(*) AS count
        FROM inventory_confidence
        GROUP BY warehouse_consistency_status
        """
    ).fetchall()
    values = {"Consistent": 0, "Mismatch": 0, "Unverified": 0}
    for row in rows:
        values[row["status"]] = row["count"]
    return [{"status": key, "count": value} for key, value in values.items()]


def high_risk_inventory(db, limit=5):
    return db.execute(
        """
        SELECT inventory_confidence.*, products.name, products.stock_quantity
        FROM inventory_confidence
        JOIN products ON products.product_id = inventory_confidence.inventory_item_id
        WHERE confidence_level = 'Low' OR dispatch_risk = 'High'
        ORDER BY confidence_score ASC, updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def recently_degraded(db, limit=5):
    return db.execute(
        """
        SELECT history.*, inventory_confidence.inventory_item_id, products.name
        FROM inventory_confidence_history AS history
        JOIN inventory_confidence ON inventory_confidence.confidence_id = history.confidence_id
        JOIN products ON products.product_id = inventory_confidence.inventory_item_id
        WHERE history.new_score < history.previous_score
        ORDER BY history.created_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def product_confidence_map(db):
    evaluate_all_inventory_confidence(db)
    rows = db.execute(
        "SELECT * FROM inventory_confidence"
    ).fetchall()
    return {row["inventory_item_id"]: row for row in rows}
