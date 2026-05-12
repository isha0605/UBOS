from datetime import datetime

from services.inventory_confidence_service import (
    evaluate_all_inventory_confidence,
    evaluate_product_confidence,
)


RISK_LEVELS = ["Low", "Medium", "High", "Critical"]
DISPATCH_KEYWORDS = ["dispatch", "delivery", "unavailable", "short", "missing"]
INVENTORY_KEYWORDS = ["inventory", "stock", "warehouse", "physical count", "discrepancy"]
RESERVATION_KEYWORDS = ["reserved", "reservation", "hold", "allocated", "blocked"]


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_date(value):
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def age_days(value):
    parsed = parse_date(value)
    if not parsed:
        return 999
    return max(0, (datetime.now().date() - parsed.date()).days)


def risk_level(score):
    if score >= 80:
        return "Critical"
    if score >= 60:
        return "High"
    if score >= 35:
        return "Medium"
    return "Low"


def ticket_count(db, product_name, keywords, unresolved_only=True):
    product_match = "(LOWER(title) LIKE LOWER(?) OR LOWER(description) LIKE LOWER(?))"
    keyword_clauses = []
    params = [f"%{product_name}%", f"%{product_name}%"]
    for keyword in keywords:
        keyword_clauses.append("LOWER(title) LIKE ? OR LOWER(description) LIKE ?")
        params.extend([f"%{keyword.lower()}%", f"%{keyword.lower()}%"])
    status_filter = "status != 'Closed' AND" if unresolved_only else ""
    keyword_filter = f"AND ({' OR '.join(keyword_clauses)})" if keyword_clauses else ""
    return db.execute(
        f"""
        SELECT COUNT(*) FROM tickets
        WHERE {status_filter} {product_match} {keyword_filter}
        """,
        params,
    ).fetchone()[0]


def manual_adjustment_frequency(db, confidence_id):
    if not confidence_id:
        return 0
    return db.execute(
        """
        SELECT COUNT(*)
        FROM inventory_confidence_history
        WHERE confidence_id = ?
          AND DATE(created_at) >= DATE('now', 'localtime', '-30 days')
          AND (
            LOWER(reason) LIKE '%verified%'
            OR LOWER(reason) LIKE '%warehouse%'
            OR LOWER(reason) LIKE '%qc%'
            OR LOWER(reason) LIKE '%damaged%'
            OR LOWER(reason) LIKE '%manual%'
          )
        """,
        (confidence_id,),
    ).fetchone()[0]


def dispatch_failure_count(db, product_name):
    return ticket_count(
        db,
        product_name,
        DISPATCH_KEYWORDS + ["failed", "failure", "not available"],
        unresolved_only=False,
    )


def warehouse_mismatch_count(db, product_name, confidence):
    count = ticket_count(
        db,
        product_name,
        INVENTORY_KEYWORDS + ["mismatch", "misplaced", "count mismatch"],
        unresolved_only=False,
    )
    if confidence and confidence["warehouse_consistency_status"] == "Mismatch":
        count += 1
    return count


def unofficial_reservation_flag(db, product_name):
    return 1 if ticket_count(db, product_name, RESERVATION_KEYWORDS, unresolved_only=True) else 0


def recommended_action(level, reasons):
    if level == "Critical":
        return "Freeze dispatch promises, run physical verification, and reconcile warehouse records."
    if level == "High":
        return "Verify physical stock before accepting new sales commitments."
    if level == "Medium":
        return "Schedule warehouse validation and monitor related tickets."
    return "Continue normal dispatch with routine verification."


def ensure_analysis_record(db, product_id):
    existing = db.execute(
        "SELECT * FROM phantom_stock_analysis WHERE inventory_item_id = ?",
        (product_id,),
    ).fetchone()
    if existing:
        return existing
    timestamp = now()
    db.execute(
        """
        INSERT INTO phantom_stock_analysis
            (
                inventory_item_id, phantom_risk_score, phantom_risk_level,
                risk_reason, recommended_action, created_at, updated_at
            )
        VALUES (?, 0, 'Low', 'Initial phantom stock profile created.', 'Continue normal dispatch with routine verification.', ?, ?)
        """,
        (product_id, timestamp, timestamp),
    )
    return db.execute(
        "SELECT * FROM phantom_stock_analysis WHERE inventory_item_id = ?",
        (product_id,),
    ).fetchone()


def calculate_phantom_risk(product, confidence):
    stale = int(confidence["stale_record_days"] if confidence else age_days(product["created_at"]))
    confidence_score = int(confidence["confidence_score"] if confidence else 60)
    damaged_reports = int(confidence["damaged_reports_count"] if confidence else 0)
    unresolved_tickets = int(confidence["unresolved_ticket_count"] if confidence else 0)
    score = 0
    reasons = []

    if stale > 45:
        score += 28
        reasons.append(f"inventory not verified for {stale} days")
    elif stale > 30:
        score += 20
        reasons.append(f"stale verification age of {stale} days")
    elif stale > 14:
        score += 10
        reasons.append(f"verification is {stale} days old")

    if confidence_score < 50:
        score += 22
        reasons.append("low inventory confidence")
    elif confidence_score < 70:
        score += 12
        reasons.append("medium inventory confidence")

    if damaged_reports:
        score += min(20, damaged_reports * 5)
        reasons.append(f"{damaged_reports} damaged report(s)")

    if unresolved_tickets:
        score += min(18, unresolved_tickets * 4)
        reasons.append(f"{unresolved_tickets} unresolved inventory ticket(s)")

    return score, reasons, stale, damaged_reports, unresolved_tickets


def evaluate_product_phantom_stock(db, product_id):
    product = db.execute(
        "SELECT * FROM products WHERE product_id = ?", (product_id,)
    ).fetchone()
    if not product:
        return None

    ensure_analysis_record(db, product_id)
    confidence = evaluate_product_confidence(db, product_id)
    base_score, reasons, stale, damaged_reports, unresolved_tickets = calculate_phantom_risk(
        product, confidence
    )
    failures = dispatch_failure_count(db, product["name"])
    mismatches = warehouse_mismatch_count(db, product["name"], confidence)
    adjustments = manual_adjustment_frequency(
        db, confidence["confidence_id"] if confidence else None
    )
    movement_score = 0
    reservation_flag = unofficial_reservation_flag(db, product["name"])

    score = base_score
    if failures:
        score += min(20, failures * 6)
        reasons.append(f"{failures} dispatch failure signal(s)")
    if mismatches:
        score += min(20, mismatches * 7)
        reasons.append(f"{mismatches} warehouse mismatch signal(s)")
    if adjustments > 2:
        score += min(12, adjustments * 3)
        reasons.append(f"{adjustments} recent manual verification/control change(s)")
    if reservation_flag:
        score += 12
        reasons.append("possible unofficial reservation or hold")
    if product["stock_quantity"] <= 0:
        score = min(score, 45)

    score = max(0, min(100, score))
    level = risk_level(score)
    reason = "; ".join(reasons or ["No strong phantom stock indicators detected"])
    action = recommended_action(level, reasons)
    timestamp = now()
    db.execute(
        """
        UPDATE phantom_stock_analysis
        SET phantom_risk_score = ?,
            phantom_risk_level = ?,
            stale_inventory_days = ?,
            dispatch_failure_count = ?,
            warehouse_mismatch_count = ?,
            manual_adjustment_frequency = ?,
            unresolved_inventory_tickets = ?,
            damaged_report_count = ?,
            movement_inconsistency_score = ?,
            unofficial_reservation_flag = ?,
            last_verified_at = ?,
            risk_reason = ?,
            recommended_action = ?,
            updated_at = ?
        WHERE inventory_item_id = ?
        """,
        (
            score,
            level,
            stale,
            failures,
            mismatches,
            adjustments,
            unresolved_tickets,
            damaged_reports,
            movement_score,
            reservation_flag,
            confidence["last_verified_at"] if confidence else None,
            reason,
            action,
            timestamp,
            product_id,
        ),
    )
    return db.execute(
        """
        SELECT phantom_stock_analysis.*, products.name, products.stock_quantity, products.price,
               inventory_confidence.confidence_score, inventory_confidence.confidence_level,
               inventory_confidence.dispatch_risk, inventory_confidence.warehouse_consistency_status
        FROM phantom_stock_analysis
        JOIN products ON products.product_id = phantom_stock_analysis.inventory_item_id
        LEFT JOIN inventory_confidence ON inventory_confidence.inventory_item_id = products.product_id
        WHERE phantom_stock_analysis.inventory_item_id = ?
        """,
        (product_id,),
    ).fetchone()


def evaluate_all_phantom_stock(db):
    evaluate_all_inventory_confidence(db)
    products = db.execute("SELECT product_id FROM products").fetchall()
    for product in products:
        evaluate_product_phantom_stock(db, product["product_id"])
    db.commit()


def phantom_metrics(db):
    total = db.execute("SELECT COUNT(*) FROM phantom_stock_analysis").fetchone()[0]
    high = db.execute(
        "SELECT COUNT(*) FROM phantom_stock_analysis WHERE phantom_risk_level = 'High'"
    ).fetchone()[0]
    critical = db.execute(
        "SELECT COUNT(*) FROM phantom_stock_analysis WHERE phantom_risk_level = 'Critical'"
    ).fetchone()[0]
    medium = db.execute(
        "SELECT COUNT(*) FROM phantom_stock_analysis WHERE phantom_risk_level = 'Medium'"
    ).fetchone()[0]
    avg_score = db.execute(
        "SELECT COALESCE(AVG(phantom_risk_score), 0) FROM phantom_stock_analysis"
    ).fetchone()[0]
    return {
        "total": total,
        "medium": medium,
        "high": high,
        "critical": critical,
        "at_risk": high + critical,
        "avg_score": round(avg_score, 1),
    }


def phantom_distribution(db):
    rows = db.execute(
        """
        SELECT phantom_risk_level AS level, COUNT(*) AS count
        FROM phantom_stock_analysis
        GROUP BY phantom_risk_level
        """
    ).fetchall()
    values = {"Low": 0, "Medium": 0, "High": 0, "Critical": 0}
    for row in rows:
        values[row["level"]] = row["count"]
    return [{"level": key, "count": value} for key, value in values.items()]


def high_risk_phantom_stock(db, limit=6):
    return db.execute(
        """
        SELECT phantom_stock_analysis.*, products.name, products.stock_quantity
        FROM phantom_stock_analysis
        JOIN products ON products.product_id = phantom_stock_analysis.inventory_item_id
        WHERE phantom_risk_level IN ('High', 'Critical')
        ORDER BY phantom_risk_score DESC, updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def phantom_heatmap(db, limit=10):
    return db.execute(
        """
        SELECT phantom_stock_analysis.*, products.name
        FROM phantom_stock_analysis
        JOIN products ON products.product_id = phantom_stock_analysis.inventory_item_id
        ORDER BY phantom_risk_score DESC, stale_inventory_days DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def dispatch_failure_analytics(db):
    return db.execute(
        """
        SELECT products.name, phantom_stock_analysis.dispatch_failure_count AS count
        FROM phantom_stock_analysis
        JOIN products ON products.product_id = phantom_stock_analysis.inventory_item_id
        ORDER BY count DESC, products.name
        LIMIT 8
        """
    ).fetchall()


def warehouse_inconsistency_trends(db):
    return db.execute(
        """
        SELECT warehouse_mismatch_count AS mismatches, COUNT(*) AS items
        FROM phantom_stock_analysis
        GROUP BY warehouse_mismatch_count
        ORDER BY warehouse_mismatch_count
        """
    ).fetchall()


def unstable_inventory_categories(db):
    rows = db.execute(
        """
        SELECT products.name, phantom_stock_analysis.phantom_risk_score AS score
        FROM phantom_stock_analysis
        JOIN products ON products.product_id = phantom_stock_analysis.inventory_item_id
        ORDER BY score DESC
        """
    ).fetchall()
    buckets = {}
    for row in rows:
        category = row["name"].split()[0] if row["name"] else "Unclassified"
        bucket = buckets.setdefault(category, {"category": category, "count": 0, "score": 0})
        bucket["count"] += 1
        bucket["score"] += row["score"]
    return sorted(
        (
            {
                "category": item["category"],
                "avg_score": round(item["score"] / item["count"], 1),
                "count": item["count"],
            }
            for item in buckets.values()
        ),
        key=lambda item: item["avg_score"],
        reverse=True,
    )[:6]


def product_phantom_map(db):
    evaluate_all_phantom_stock(db)
    rows = db.execute("SELECT * FROM phantom_stock_analysis").fetchall()
    return {row["inventory_item_id"]: row for row in rows}
