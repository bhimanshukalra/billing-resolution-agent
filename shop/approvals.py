"""Records of refunds waiting for a person to approve them."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from shop.rules import refund_due

LIFETIME = timedelta(hours=24)


def timestamp(time: datetime) -> str:
    return time.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def order_state(conn: sqlite3.Connection, charge_id: int) -> str:
    """The order behind a charge: its charges, refunds, cancellation and delivery.

    A refund is only carried out if this still reads the same as when it was
    asked for.
    """
    rows = conn.execute(
        """
        SELECT orders.id, orders.customer_id, orders.total_cents,
               charges.id, charges.amount_cents,
               COALESCE(SUM(refunds.amount_cents), 0),
               cancellations.cancelled_at,
               deliveries.status, deliveries.shipped_at,
               deliveries.delivered_at, deliveries.signed_by
        FROM charges AS asked
        JOIN orders ON orders.id = asked.order_id
        JOIN charges ON charges.order_id = orders.id
        LEFT JOIN refunds ON refunds.charge_id = charges.id
        LEFT JOIN cancellations ON cancellations.order_id = orders.id
        LEFT JOIN deliveries ON deliveries.order_id = orders.id
        WHERE asked.id = ?
        GROUP BY charges.id
        ORDER BY charges.id
        """,
        (charge_id,),
    )
    return json.dumps([list(row) for row in rows])


def create_approval(
    conn: sqlite3.Connection,
    run_id: str,
    ticket_id: int,
    charge_id: int,
    amount_cents: int,
    now: datetime | None = None,
) -> dict:
    """Ask for a refund to be approved. It starts as pending and moves no money.

    The customer comes from the ticket, so it cannot be chosen by the caller.
    """
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("run_id is required")
    if type(amount_cents) is not int or amount_cents <= 0:
        raise ValueError("amount_cents must be a positive whole number")

    with conn:
        conn.execute("BEGIN IMMEDIATE")

        charge = conn.execute(
            """
            SELECT tickets.customer_id,
                   charges.amount_cents - COALESCE(SUM(refunds.amount_cents), 0)
                       AS remaining
            FROM tickets
            JOIN orders ON orders.customer_id = tickets.customer_id
            JOIN charges ON charges.order_id = orders.id
            LEFT JOIN refunds ON refunds.charge_id = charges.id
            WHERE tickets.id = ? AND charges.id = ?
            GROUP BY charges.id
            """,
            (ticket_id, charge_id),
        ).fetchone()
        if charge is None:
            raise ValueError("no such charge for this ticket's customer")
        if amount_cents > charge["remaining"]:
            raise ValueError(f"only {charge['remaining']} cents remain on this charge")
        due = refund_due(conn, ticket_id, charge_id)
        if amount_cents > due:
            raise ValueError(f"the refund policy allows at most {due} cents")

        now = now or datetime.now(UTC)
        row = conn.execute(
            "INSERT INTO approvals (run_id, ticket_id, customer_id, charge_id,"
            " amount_cents, order_state, created_at, expires_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING *",
            (
                run_id,
                ticket_id,
                charge["customer_id"],
                charge_id,
                amount_cents,
                order_state(conn, charge_id),
                timestamp(now),
                timestamp(now + LIFETIME),
            ),
        ).fetchone()
    return dict(row)


def find_approval(conn: sqlite3.Connection, run_id: str) -> dict | None:
    """The request a run has filed, if it has. A run files at most one."""
    row = conn.execute("SELECT * FROM approvals WHERE run_id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def decide(
    conn: sqlite3.Connection,
    approval_id: int,
    approve: bool,
    now: datetime | None = None,
) -> dict:
    """Record a person's yes or no. A decision is final, and moves no money."""
    moment = timestamp(now or datetime.now(UTC))
    with conn:
        # The conditions are part of the update, so two decisions made at the
        # same time cannot both succeed.
        row = conn.execute(
            "UPDATE approvals SET status = ?, decided_at = ?"
            " WHERE id = ? AND status = 'pending' AND expires_at > ? RETURNING *",
            ("approved" if approve else "rejected", moment, approval_id, moment),
        ).fetchone()
    if row is not None:
        return dict(row)

    row = conn.execute(
        "SELECT status FROM approvals WHERE id = ?", (approval_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"no approval {approval_id}")
    if row["status"] != "pending":
        raise ValueError(f"approval {approval_id} was already {row['status']}")
    raise ValueError(f"approval {approval_id} has expired")


def pending_approvals(
    conn: sqlite3.Connection, now: datetime | None = None
) -> list[dict]:
    """The requests a person can still decide."""
    rows = conn.execute(
        "SELECT * FROM approvals WHERE status = 'pending' AND expires_at > ?"
        " ORDER BY id",
        (timestamp(now or datetime.now(UTC)),),
    )
    return [dict(row) for row in rows]
