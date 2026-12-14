import sqlite3
from uuid import uuid4


def add_refund(
    conn: sqlite3.Connection, charge_id: int, amount_cents: object, key: str
) -> None:
    """Put a past refund straight into the database, with the approval it needs."""
    approval_id = conn.execute(
        "INSERT INTO approvals (run_id, ticket_id, customer_id, charge_id,"
        " amount_cents, order_state, status, created_at, expires_at)"
        " SELECT ?, tickets.id, tickets.customer_id, charges.id, charges.amount_cents,"
        " '', 'approved', '2026-11-03T08:00:00Z', '2026-11-04T08:00:00Z'"
        " FROM charges"
        " JOIN orders ON orders.id = charges.order_id"
        " JOIN tickets ON tickets.customer_id = orders.customer_id"
        " WHERE charges.id = ? RETURNING id",
        (uuid4().hex, charge_id),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO refunds (approval_id, charge_id, amount_cents, idempotency_key,"
        " created_at) VALUES (?, ?, ?, ?, '2026-11-03T09:00:00Z')",
        (approval_id, charge_id, amount_cents, key),
    )
