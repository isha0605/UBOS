# Unified Business Operations System (UBOS)

UBOS is a beginner-friendly mini ERP built with Flask, SQLite, Jinja2, Bootstrap-style templates, and local chart rendering. It demonstrates inventory control, CRM lead management, helpdesk workflows, sales transactions, commitment tracking, and analytics in one integrated business operations system.

## Modules

- Dashboard: KPIs, revenue charts, stock distribution, ticket breakdown, and workflow alerts.
- Inventory: Add, update, and delete products while preventing negative stock.
- CRM: Track leads through New, Contacted, and Converted stages with value metrics.
- Helpdesk: Create and manage tickets with valid workflow transitions, priority, and assignment.
- Sales: Record product sales, calculate total price, timestamp transactions, and auto-deduct stock.
- CommitSense: Track operational promises, deadlines, risk, SLA drift, ownership, and accountability timelines.
- Inventory Confidence: Score inventory reliability using QC status, warehouse consistency, verification freshness, ticket risk, and damage reports.

## Business Rules

- Stock cannot go below zero.
- Sales automatically update inventory.
- Sales are rejected when requested quantity exceeds available stock.
- Tickets can move from Open to In Progress or Closed, and from In Progress to Closed.
- Closed tickets cannot be reopened.
- High-priority tickets, low-stock products, and high-value leads are highlighted.
- All important transactions include timestamps.
- High-value converted CRM leads create onboarding commitments.
- High-value sales create delivery commitments.
- High-priority tickets create support resolution commitments.
- CommitSense detects approaching deadlines, overdue commitments, stock risk, and unresolved critical tickets.
- Inventory confidence decays when records become stale, QC is pending, warehouse mismatch exists, damaged reports are present, or inventory-related tickets remain unresolved.
- Sales displays dispatch reliability so low-confidence inventory is flagged before customer commitments.

## Run Locally

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

Open:

```text
http://127.0.0.1:5000
```

The SQLite database file `ubos.db` is created automatically on first run.

## Interview Talking Points

- The app uses modular Flask routes for `/dashboard`, `/inventory`, `/crm`, `/helpdesk`, `/sales`, and `/commitments`.
- SQLite constraints and route-level validation protect core business rules.
- Sales and inventory are connected, showing a real ERP-style transaction workflow.
- CommitSense acts as an operational promise-tracking layer, not a generic task manager.
- Commitment timeline events explain ownership, status changes, delay reasons, and automated risk evaluations.
- Inventory Confidence answers whether stock can be trusted operationally, not just whether quantity is greater than zero.
- Confidence history shows score drops and verification events, which demonstrates auditability and warehouse accountability.
- The dashboard turns operational data into decisions with KPIs and charts.
- The code intentionally stays simple so each module can be explained clearly in an apprenticeship interview.
