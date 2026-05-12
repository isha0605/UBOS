from datetime import datetime
import sqlite3

from flask import Flask, flash, g, redirect, render_template, request, url_for

from models.schema import SCHEMA_SQL
from services.commitment_service import (
    COMMITMENT_STATUSES,
    DEPARTMENTS,
    RISK_LEVELS,
    SOURCE_MODULES,
    auto_commitment_for_converted_lead,
    auto_commitment_for_critical_ticket,
    auto_commitment_for_high_value_sale,
    commitment_metrics,
    complete_commitment,
    create_commitment,
    deadline_class,
    deadline_label,
    department_reliability,
    evaluate_all_commitments,
    evaluate_commitment,
    update_commitment_status,
)
from services.inventory_confidence_service import (
    QC_STATUSES,
    WAREHOUSE_STATUSES,
    confidence_distribution,
    confidence_metrics,
    evaluate_all_inventory_confidence,
    evaluate_product_confidence,
    high_risk_inventory,
    product_confidence_map,
    recently_degraded,
    update_confidence_controls,
    verify_inventory,
    warehouse_reliability,
)
from services.phantom_stock_service import (
    dispatch_failure_analytics,
    evaluate_all_phantom_stock,
    evaluate_product_phantom_stock,
    high_risk_phantom_stock,
    phantom_distribution,
    phantom_heatmap,
    phantom_metrics,
    product_phantom_map,
    unstable_inventory_categories,
    warehouse_inconsistency_trends,
)


DATABASE = "ubos.db"
VALID_TICKET_STATUSES = ["Open", "In Progress", "Closed"]
VALID_LEAD_STATUSES = ["New", "Contacted", "Converted"]
VALID_PRIORITIES = ["Low", "Medium", "High"]
ROLES = ["Admin", "Staff"]
DB_INITIALIZED = False

app = Flask(__name__)
app.config["SECRET_KEY"] = "ubos-demo-secret-key"


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA_SQL)
    db.commit()


@app.before_request
def ensure_database():
    global DB_INITIALIZED
    if not DB_INITIALIZED:
        init_db()
        DB_INITIALIZED = True


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def can_transition_ticket(current_status, next_status):
    transitions = {
        "Open": ["Open", "In Progress", "Closed"],
        "In Progress": ["In Progress", "Closed"],
        "Closed": ["Closed"],
    }
    return next_status in transitions.get(current_status, [])


@app.route("/")
def index():
    return redirect(url_for("dashboard"))


@app.route("/dashboard")
def dashboard():
    db = get_db()
    evaluate_all_commitments(db)
    evaluate_all_inventory_confidence(db)
    evaluate_all_phantom_stock(db)
    commitments = commitment_metrics(db)
    reliability = department_reliability(db)
    inventory_confidence = confidence_metrics(db)
    confidence_dist = confidence_distribution(db)
    warehouse_chart = warehouse_reliability(db)
    high_risk_stock = high_risk_inventory(db)
    degraded_stock = recently_degraded(db)
    phantom = phantom_metrics(db)
    phantom_dist = phantom_distribution(db)
    phantom_risk_stock = high_risk_phantom_stock(db)
    phantom_failures = dispatch_failure_analytics(db)
    phantom_warehouse_trends = warehouse_inconsistency_trends(db)
    unstable_categories = unstable_inventory_categories(db)
    kpis = {
        "revenue": db.execute("SELECT COALESCE(SUM(total_price), 0) FROM sales").fetchone()[0],
        "products": db.execute("SELECT COUNT(*) FROM products").fetchone()[0],
        "leads": db.execute("SELECT COUNT(*) FROM leads").fetchone()[0],
        "open_tickets": db.execute("SELECT COUNT(*) FROM tickets WHERE status != 'Closed'").fetchone()[0],
        "converted_value": db.execute(
            "SELECT COALESCE(SUM(value), 0) FROM leads WHERE status = 'Converted'"
        ).fetchone()[0],
    }
    sales_over_time = db.execute(
        """
        SELECT DATE(timestamp) AS sale_date, SUM(total_price) AS revenue
        FROM sales
        GROUP BY DATE(timestamp)
        ORDER BY sale_date
        """
    ).fetchall()
    stock_distribution = db.execute(
        "SELECT name, stock_quantity FROM products ORDER BY stock_quantity DESC"
    ).fetchall()
    ticket_breakdown = db.execute(
        """
        SELECT status, COUNT(*) AS count
        FROM tickets
        GROUP BY status
        ORDER BY status
        """
    ).fetchall()
    low_stock = db.execute(
        "SELECT * FROM products WHERE stock_quantity <= 5 ORDER BY stock_quantity ASC"
    ).fetchall()
    hot_leads = db.execute(
        "SELECT * FROM leads WHERE value >= 50000 ORDER BY value DESC LIMIT 5"
    ).fetchall()
    urgent_tickets = db.execute(
        "SELECT * FROM tickets WHERE priority = 'High' AND status != 'Closed' ORDER BY updated_at DESC"
    ).fetchall()
    return render_template(
        "dashboard.html",
        kpis=kpis,
        sales_over_time=sales_over_time,
        stock_distribution=stock_distribution,
        ticket_breakdown=ticket_breakdown,
        low_stock=low_stock,
        hot_leads=hot_leads,
        urgent_tickets=urgent_tickets,
        commitments=commitments,
        reliability=reliability,
        inventory_confidence=inventory_confidence,
        confidence_dist=confidence_dist,
        warehouse_chart=warehouse_chart,
        high_risk_stock=high_risk_stock,
        degraded_stock=degraded_stock,
        phantom=phantom,
        phantom_dist=phantom_dist,
        phantom_risk_stock=phantom_risk_stock,
        phantom_failures=phantom_failures,
        phantom_warehouse_trends=phantom_warehouse_trends,
        unstable_categories=unstable_categories,
    )


@app.route("/inventory", methods=["GET", "POST"])
def inventory():
    db = get_db()
    if request.method == "POST":
        name = request.form["name"].strip()
        price = float(request.form["price"])
        stock_quantity = int(request.form["stock_quantity"])
        if price < 0 or stock_quantity < 0:
            flash("Price and stock quantity cannot be negative.", "danger")
        elif not name:
            flash("Product name is required.", "danger")
        else:
            db.execute(
                "INSERT INTO products (name, price, stock_quantity, created_at) VALUES (?, ?, ?, ?)",
                (name, price, stock_quantity, now()),
            )
            db.commit()
            evaluate_all_phantom_stock(db)
            flash("Product added successfully.", "success")
        return redirect(url_for("inventory"))

    products = db.execute("SELECT * FROM products ORDER BY product_id DESC").fetchall()
    confidence_by_product = product_confidence_map(db)
    phantom_by_product = product_phantom_map(db)
    return render_template(
        "inventory.html",
        products=products,
        confidence_by_product=confidence_by_product,
        phantom_by_product=phantom_by_product,
    )


@app.route("/inventory/<int:product_id>/update", methods=["POST"])
def update_product(product_id):
    db = get_db()
    name = request.form["name"].strip()
    price = float(request.form["price"])
    stock_quantity = int(request.form["stock_quantity"])
    if price < 0 or stock_quantity < 0:
        flash("Product update rejected: price and stock cannot be negative.", "danger")
    else:
        db.execute(
            """
            UPDATE products
            SET name = ?, price = ?, stock_quantity = ?
            WHERE product_id = ?
            """,
            (name, price, stock_quantity, product_id),
        )
        evaluate_all_commitments(db)
        evaluate_all_inventory_confidence(db)
        evaluate_all_phantom_stock(db)
        db.commit()
        flash("Product updated.", "success")
    return redirect(url_for("inventory"))


@app.route("/inventory/<int:product_id>/delete", methods=["POST"])
def delete_product(product_id):
    db = get_db()
    has_sales = db.execute(
        "SELECT COUNT(*) FROM sales WHERE product_id = ?", (product_id,)
    ).fetchone()[0]
    if has_sales:
        flash("Cannot delete product with sales history. Set stock to zero instead.", "warning")
    else:
        db.execute("DELETE FROM products WHERE product_id = ?", (product_id,))
        db.commit()
        flash("Product deleted.", "success")
    return redirect(url_for("inventory"))


@app.route("/crm", methods=["GET", "POST"])
def crm():
    db = get_db()
    if request.method == "POST":
        name = request.form["name"].strip()
        contact_info = request.form["contact_info"].strip()
        status = request.form["status"]
        value = float(request.form["value"])
        if status not in VALID_LEAD_STATUSES or value < 0 or not name or not contact_info:
            flash("Lead data is invalid.", "danger")
        else:
            timestamp = now()
            cursor = db.execute(
                """
                INSERT INTO leads (name, contact_info, status, value, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, contact_info, status, value, timestamp, timestamp),
            )
            if status == "Converted":
                auto_commitment_for_converted_lead(db, cursor.lastrowid, name, value)
            db.commit()
            flash("Lead added successfully.", "success")
        return redirect(url_for("crm"))

    leads = db.execute("SELECT * FROM leads ORDER BY lead_id DESC").fetchall()
    pipeline = db.execute(
        "SELECT status, COUNT(*) AS count, COALESCE(SUM(value), 0) AS value FROM leads GROUP BY status"
    ).fetchall()
    return render_template(
        "crm.html",
        leads=leads,
        pipeline=pipeline,
        statuses=VALID_LEAD_STATUSES,
    )


@app.route("/crm/<int:lead_id>/update", methods=["POST"])
def update_lead(lead_id):
    db = get_db()
    status = request.form["status"]
    value = float(request.form["value"])
    contact_info = request.form["contact_info"].strip()
    if status not in VALID_LEAD_STATUSES or value < 0 or not contact_info:
        flash("Lead update rejected: invalid data.", "danger")
    else:
        db.execute(
            """
            UPDATE leads
            SET contact_info = ?, status = ?, value = ?, updated_at = ?
            WHERE lead_id = ?
            """,
            (contact_info, status, value, now(), lead_id),
        )
        lead = db.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
        if lead and status == "Converted":
            auto_commitment_for_converted_lead(db, lead_id, lead["name"], value)
        db.commit()
        flash("Lead updated.", "success")
    return redirect(url_for("crm"))


@app.route("/crm/<int:lead_id>/delete", methods=["POST"])
def delete_lead(lead_id):
    db = get_db()
    db.execute("DELETE FROM leads WHERE lead_id = ?", (lead_id,))
    db.commit()
    flash("Lead deleted.", "success")
    return redirect(url_for("crm"))


@app.route("/helpdesk", methods=["GET", "POST"])
def helpdesk():
    db = get_db()
    if request.method == "POST":
        title = request.form["title"].strip()
        description = request.form["description"].strip()
        status = request.form["status"]
        priority = request.form["priority"]
        assigned_to = request.form["assigned_to"]
        if (
            not title
            or not description
            or status not in VALID_TICKET_STATUSES
            or priority not in VALID_PRIORITIES
            or assigned_to not in ROLES
        ):
            flash("Ticket data is invalid.", "danger")
        else:
            timestamp = now()
            cursor = db.execute(
                """
                INSERT INTO tickets
                    (title, description, status, priority, assigned_to, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (title, description, status, priority, assigned_to, timestamp, timestamp),
            )
            if priority == "High":
                auto_commitment_for_critical_ticket(db, cursor.lastrowid, title)
            evaluate_all_inventory_confidence(db)
            evaluate_all_phantom_stock(db)
            db.commit()
            flash("Ticket created successfully.", "success")
        return redirect(url_for("helpdesk"))

    tickets = db.execute("SELECT * FROM tickets ORDER BY ticket_id DESC").fetchall()
    return render_template(
        "helpdesk.html",
        tickets=tickets,
        statuses=VALID_TICKET_STATUSES,
        priorities=VALID_PRIORITIES,
        roles=ROLES,
    )


@app.route("/helpdesk/<int:ticket_id>/update", methods=["POST"])
def update_ticket(ticket_id):
    db = get_db()
    ticket = db.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    if ticket is None:
        flash("Ticket not found.", "danger")
        return redirect(url_for("helpdesk"))

    next_status = request.form["status"]
    priority = request.form["priority"]
    assigned_to = request.form["assigned_to"]
    if (
        next_status not in VALID_TICKET_STATUSES
        or priority not in VALID_PRIORITIES
        or assigned_to not in ROLES
        or not can_transition_ticket(ticket["status"], next_status)
    ):
        flash("Invalid ticket workflow transition.", "danger")
    else:
        db.execute(
            """
            UPDATE tickets
            SET status = ?, priority = ?, assigned_to = ?, updated_at = ?
            WHERE ticket_id = ?
            """,
            (next_status, priority, assigned_to, now(), ticket_id),
        )
        if priority == "High" and next_status != "Closed":
            auto_commitment_for_critical_ticket(db, ticket_id, ticket["title"])
        evaluate_all_commitments(db)
        evaluate_all_inventory_confidence(db)
        evaluate_all_phantom_stock(db)
        db.commit()
        flash("Ticket updated.", "success")
    return redirect(url_for("helpdesk"))


@app.route("/helpdesk/<int:ticket_id>/delete", methods=["POST"])
def delete_ticket(ticket_id):
    db = get_db()
    db.execute("DELETE FROM tickets WHERE ticket_id = ?", (ticket_id,))
    db.commit()
    flash("Ticket deleted.", "success")
    return redirect(url_for("helpdesk"))


@app.route("/sales", methods=["GET", "POST"])
def sales():
    db = get_db()
    if request.method == "POST":
        product_id = int(request.form["product_id"])
        quantity = int(request.form["quantity"])
        product = db.execute(
            "SELECT * FROM products WHERE product_id = ?", (product_id,)
        ).fetchone()
        confidence = evaluate_product_confidence(db, product_id) if product else None
        phantom = evaluate_product_phantom_stock(db, product_id) if product else None
        if product is None:
            flash("Selected product does not exist.", "danger")
        elif quantity <= 0:
            flash("Sale quantity must be greater than zero.", "danger")
        elif product["stock_quantity"] < quantity:
            flash("Sale rejected: not enough stock available.", "danger")
        else:
            if confidence and confidence["dispatch_risk"] == "High":
                flash(
                    "Inventory confidence is low. Manual verification is recommended before customer commitment.",
                    "warning",
                )
            if phantom and phantom["phantom_risk_level"] in ("High", "Critical"):
                flash(
                    "High phantom stock probability. Dispatch verification recommended before confirming availability.",
                    "warning",
                )
            total_price = product["price"] * quantity
            timestamp = now()
            cursor = db.execute(
                """
                INSERT INTO sales (product_id, quantity, total_price, timestamp)
                VALUES (?, ?, ?, ?)
                """,
                (product_id, quantity, total_price, timestamp),
            )
            db.execute(
                """
                UPDATE products
                SET stock_quantity = stock_quantity - ?
                WHERE product_id = ? AND stock_quantity >= ?
                """,
                (quantity, product_id, quantity),
            )
            auto_commitment_for_high_value_sale(
                db, cursor.lastrowid, product["name"], total_price
            )
            evaluate_all_commitments(db)
            evaluate_all_inventory_confidence(db)
            evaluate_all_phantom_stock(db)
            db.commit()
            flash("Sale recorded and inventory updated.", "success")
        return redirect(url_for("sales"))

    products = db.execute("SELECT * FROM products ORDER BY name").fetchall()
    confidence_by_product = product_confidence_map(db)
    phantom_by_product = product_phantom_map(db)
    sales_history = db.execute(
        """
        SELECT sales.*, products.name AS product_name
        FROM sales
        JOIN products ON products.product_id = sales.product_id
        ORDER BY sales.timestamp DESC
        """
    ).fetchall()
    total_revenue = db.execute("SELECT COALESCE(SUM(total_price), 0) FROM sales").fetchone()[0]
    return render_template(
        "sales.html",
        products=products,
        confidence_by_product=confidence_by_product,
        phantom_by_product=phantom_by_product,
        sales_history=sales_history,
        total_revenue=total_revenue,
    )


@app.route("/commitments", methods=["GET", "POST"])
def commitments():
    db = get_db()
    if request.method == "POST":
        title = request.form["title"].strip()
        description = request.form["description"].strip()
        source_module = request.form["source_module"]
        related_entity_id = request.form.get("related_entity_id") or None
        owner_name = request.form["owner_name"].strip()
        department = request.form["department"]
        promised_deadline = request.form["promised_deadline"]
        impact_note = request.form["impact_note"].strip()

        if (
            not title
            or not description
            or source_module not in SOURCE_MODULES
            or department not in DEPARTMENTS
            or not owner_name
            or not promised_deadline
        ):
            flash("Commitment data is invalid.", "danger")
        else:
            create_commitment(
                db,
                title=title,
                description=description,
                source_module=source_module,
                related_entity_id=int(related_entity_id) if related_entity_id else None,
                owner_name=owner_name,
                department=department,
                promised_deadline=promised_deadline,
                impact_note=impact_note,
                actor="Operations Admin",
            )
            db.commit()
            flash("Commitment created and evaluated.", "success")
        return redirect(url_for("commitments"))

    evaluate_all_commitments(db)
    rows = db.execute(
        """
        SELECT * FROM commitments
        ORDER BY
            CASE current_status
                WHEN 'Delayed' THEN 1
                WHEN 'At Risk' THEN 2
                WHEN 'On Track' THEN 3
                ELSE 4
            END,
            DATE(promised_deadline) ASC
        """
    ).fetchall()
    metrics = commitment_metrics(db)
    reliability = department_reliability(db)
    return render_template(
        "commitments.html",
        commitments=rows,
        metrics=metrics,
        reliability=reliability,
        source_modules=SOURCE_MODULES,
        departments=DEPARTMENTS,
        deadline_label=deadline_label,
        deadline_class=deadline_class,
    )


@app.route("/commitments/<int:commitment_id>", methods=["GET", "POST"])
def commitment_detail(commitment_id):
    db = get_db()
    if request.method == "POST":
        action = request.form["action"]
        actor = request.form["actor"].strip() or "Operations Admin"
        note = request.form["note"].strip()
        if action == "complete":
            complete_commitment(db, commitment_id, actor, note)
        else:
            status = request.form["current_status"]
            risk_level = request.form["risk_level"]
            if status not in COMMITMENT_STATUSES or risk_level not in RISK_LEVELS:
                flash("Invalid commitment status update.", "danger")
                return redirect(url_for("commitment_detail", commitment_id=commitment_id))
            update_commitment_status(db, commitment_id, status, risk_level, actor, note)
        db.commit()
        flash("Commitment timeline updated.", "success")
        return redirect(url_for("commitment_detail", commitment_id=commitment_id))

    evaluate_commitment(db, commitment_id)
    db.commit()
    commitment = db.execute(
        "SELECT * FROM commitments WHERE commitment_id = ?", (commitment_id,)
    ).fetchone()
    if commitment is None:
        flash("Commitment not found.", "danger")
        return redirect(url_for("commitments"))
    timeline = db.execute(
        """
        SELECT * FROM commitment_timeline
        WHERE commitment_id = ?
        ORDER BY created_at DESC, timeline_id DESC
        """,
        (commitment_id,),
    ).fetchall()
    return render_template(
        "commitment_detail.html",
        commitment=commitment,
        timeline=timeline,
        statuses=COMMITMENT_STATUSES,
        risk_levels=RISK_LEVELS,
        deadline_label=deadline_label,
        deadline_class=deadline_class,
    )


@app.route("/inventory-confidence")
def inventory_confidence():
    db = get_db()
    evaluate_all_inventory_confidence(db)
    evaluate_all_phantom_stock(db)
    profiles = db.execute(
        """
        SELECT inventory_confidence.*, products.name, products.stock_quantity, products.price
        FROM inventory_confidence
        JOIN products ON products.product_id = inventory_confidence.inventory_item_id
        ORDER BY confidence_score ASC, updated_at DESC
        """
    ).fetchall()
    return render_template(
        "inventory_confidence.html",
        profiles=profiles,
        metrics=confidence_metrics(db),
        distribution=confidence_distribution(db),
        warehouse_chart=warehouse_reliability(db),
        high_risk=high_risk_inventory(db),
        degraded=recently_degraded(db),
    )


@app.route("/inventory-confidence/<int:product_id>", methods=["GET", "POST"])
def inventory_confidence_detail(product_id):
    db = get_db()
    product = db.execute(
        "SELECT * FROM products WHERE product_id = ?", (product_id,)
    ).fetchone()
    if product is None:
        flash("Inventory item not found.", "danger")
        return redirect(url_for("inventory_confidence"))

    if request.method == "POST":
        action = request.form["action"]
        if action == "verify":
            verify_inventory(
                db,
                product_id,
                request.form.get("actor", "Warehouse Lead"),
                request.form.get("note", ""),
            )
            flash("Inventory verified and confidence recalculated.", "success")
        else:
            success = update_confidence_controls(
                db,
                product_id,
                request.form["warehouse_consistency_status"],
                request.form["qc_status"],
                request.form["damaged_reports_count"],
                request.form.get("last_verified_at", ""),
                request.form.get("notes", ""),
            )
            flash(
                "Confidence controls updated." if success else "Invalid confidence update.",
                "success" if success else "danger",
            )
        evaluate_product_phantom_stock(db, product_id)
        return redirect(url_for("inventory_confidence_detail", product_id=product_id))

    profile = evaluate_product_confidence(db, product_id)
    phantom = evaluate_product_phantom_stock(db, product_id)
    db.commit()
    history = db.execute(
        """
        SELECT * FROM inventory_confidence_history
        WHERE confidence_id = ?
        ORDER BY created_at DESC, history_id DESC
        """,
        (profile["confidence_id"],),
    ).fetchall()
    return render_template(
        "inventory_confidence_detail.html",
        product=product,
        profile=profile,
        phantom=phantom,
        history=history,
        qc_statuses=QC_STATUSES,
        warehouse_statuses=WAREHOUSE_STATUSES,
    )


@app.route("/phantom-stock")
def phantom_stock():
    db = get_db()
    evaluate_all_phantom_stock(db)
    analyses = db.execute(
        """
        SELECT phantom_stock_analysis.*, products.name, products.stock_quantity, products.price,
               inventory_confidence.confidence_score, inventory_confidence.confidence_level,
               inventory_confidence.dispatch_risk, inventory_confidence.warehouse_consistency_status
        FROM phantom_stock_analysis
        JOIN products ON products.product_id = phantom_stock_analysis.inventory_item_id
        LEFT JOIN inventory_confidence ON inventory_confidence.inventory_item_id = products.product_id
        ORDER BY phantom_risk_score DESC, updated_at DESC
        """
    ).fetchall()
    return render_template(
        "phantom_stock.html",
        analyses=analyses,
        metrics=phantom_metrics(db),
        distribution=phantom_distribution(db),
        heatmap=phantom_heatmap(db),
        dispatch_failures=dispatch_failure_analytics(db),
        warehouse_trends=warehouse_inconsistency_trends(db),
        unstable_categories=unstable_inventory_categories(db),
    )


@app.route("/phantom-stock/<int:product_id>")
def phantom_stock_detail(product_id):
    db = get_db()
    analysis = evaluate_product_phantom_stock(db, product_id)
    db.commit()
    if analysis is None:
        flash("Inventory item not found.", "danger")
        return redirect(url_for("phantom_stock"))
    product = db.execute(
        "SELECT * FROM products WHERE product_id = ?", (product_id,)
    ).fetchone()
    confidence = evaluate_product_confidence(db, product_id)
    sales_history = db.execute(
        """
        SELECT *
        FROM sales
        WHERE product_id = ?
        ORDER BY timestamp DESC
        LIMIT 8
        """,
        (product_id,),
    ).fetchall()
    related_tickets = db.execute(
        """
        SELECT *
        FROM tickets
        WHERE status != 'Closed'
          AND (
            LOWER(title) LIKE LOWER(?)
            OR LOWER(description) LIKE LOWER(?)
            OR LOWER(title) LIKE '%inventory%'
            OR LOWER(description) LIKE '%inventory%'
            OR LOWER(title) LIKE '%stock%'
            OR LOWER(description) LIKE '%stock%'
            OR LOWER(title) LIKE '%warehouse%'
            OR LOWER(description) LIKE '%warehouse%'
          )
        ORDER BY updated_at DESC
        LIMIT 8
        """,
        (f"%{product['name']}%", f"%{product['name']}%"),
    ).fetchall()
    return render_template(
        "phantom_stock_detail.html",
        product=product,
        analysis=analysis,
        confidence=confidence,
        sales_history=sales_history,
        related_tickets=related_tickets,
    )


if __name__ == "__main__":
    app.run(debug=True)
