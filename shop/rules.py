"""The refund policy's amounts, worked out by code from the records.

policy.md says the same in words, for the model to read. This is what holds.
"""

import sqlite3
from datetime import datetime, timedelta

RETURN_FEE_CENTS = 1000
LOST_AFTER = timedelta(days=10)  # in transit for longer than this


def may_keep(order: sqlite3.Row) -> int:
    """How much of what was paid for an order the shop may hold on to."""
    if order["cancelled_at"]:
        left_first = (
            order["shipped_at"] and order["shipped_at"] <= order["cancelled_at"]
        )
        return RETURN_FEE_CENTS if left_first else 0
    if order["status"] == "in_transit":
        travelling = datetime.fromisoformat(
            order["raised_at"]
        ) - datetime.fromisoformat(order["shipped_at"])
        if travelling > LOST_AFTER:
            return 0
    return order["total_cents"]


def refund_due(conn: sqlite3.Connection, ticket_id: int, charge_id: int) -> int:
    """How much of this charge the policy gives back. 0 if it gives nothing.

    A charge that does not belong to the ticket's customer gives nothing.
    """
    charges = conn.execute(
        """
        SELECT charges.id,
               charges.amount_cents - COALESCE(SUM(refunds.amount_cents), 0)
                   AS remaining,
               orders.total_cents,
               tickets.created_at AS raised_at,
               cancellations.cancelled_at,
               deliveries.status,
               deliveries.shipped_at
        FROM tickets
        JOIN orders ON orders.customer_id = tickets.customer_id
        JOIN charges ON charges.order_id = orders.id
        LEFT JOIN refunds ON refunds.charge_id = charges.id
        LEFT JOIN cancellations ON cancellations.order_id = orders.id
        LEFT JOIN deliveries ON deliveries.order_id = orders.id
        WHERE tickets.id = ?
          AND orders.id = (SELECT order_id FROM charges WHERE id = ?)
        GROUP BY charges.id
        """,
        (ticket_id, charge_id),
    ).fetchall()
    charge = next((c for c in charges if c["id"] == charge_id), None)
    if charge is None:
        return 0
    paid = sum(c["remaining"] for c in charges)
    return max(0, min(charge["remaining"], paid - may_keep(charge)))


def still_on_its_way(conn: sqlite3.Connection, ticket_id: int) -> bool:
    """Whether every order of the ticket's customer may still arrive.

    That means shipped, not delivered, not cancelled and not yet taken as lost.
    """
    orders = conn.execute(
        """
        SELECT orders.total_cents,
               tickets.created_at AS raised_at,
               cancellations.cancelled_at,
               deliveries.status,
               deliveries.shipped_at
        FROM tickets
        JOIN orders ON orders.customer_id = tickets.customer_id
        LEFT JOIN cancellations ON cancellations.order_id = orders.id
        LEFT JOIN deliveries ON deliveries.order_id = orders.id
        WHERE tickets.id = ?
        """,
        (ticket_id,),
    ).fetchall()
    return bool(orders) and all(
        order["status"] == "in_transit"
        and not order["cancelled_at"]
        and may_keep(order) > 0
        for order in orders
    )


def cancellation_on_record(conn: sqlite3.Connection, ticket_id: int) -> bool:
    """Whether any order of the ticket's customer is recorded as cancelled."""
    found = conn.execute(
        "SELECT 1 FROM tickets"
        " JOIN orders ON orders.customer_id = tickets.customer_id"
        " JOIN cancellations ON cancellations.order_id = orders.id"
        " WHERE tickets.id = ?",
        (ticket_id,),
    ).fetchone()
    return found is not None
