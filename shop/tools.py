import sqlite3
from pathlib import Path

from shop import rules

POLICY = Path(__file__).with_name("policy.md")


class ReadTools:
    """The records one run may read: those of the customer who raised its ticket.

    The code that starts the run picks the ticket. No tool takes an id, so the
    model has no way to ask for another customer's records.

    The agent loop must run only the get_ methods, never whatever name the
    model sends.
    """

    def __init__(self, conn: sqlite3.Connection, ticket_id: int) -> None:
        row = conn.execute(
            "SELECT customer_id FROM tickets WHERE id = ?", (ticket_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"no ticket {ticket_id}")
        self._conn = conn
        self._ticket_id = ticket_id
        self._customer_id = row["customer_id"]

    def get_ticket(self) -> dict:
        row = self._conn.execute(
            "SELECT id, body, created_at FROM tickets WHERE id = ?",
            (self._ticket_id,),
        ).fetchone()
        return dict(row)

    def get_policy(self) -> dict:
        """The shop's refund rules. The same for every customer."""
        return {"policy": POLICY.read_text(encoding="utf-8")}

    def get_cancellation(self) -> list[dict]:
        """One entry for each order. `cancelled_at` is None if it was not."""
        return self._for_each_order(
            "SELECT orders.id AS order_id, cancellations.cancelled_at FROM orders"
            " LEFT JOIN cancellations ON cancellations.order_id = orders.id"
            " WHERE orders.customer_id = ? ORDER BY orders.id"
        )

    def get_delivery(self) -> list[dict]:
        """Where each order is. The fields are None if there is no record."""
        return self._for_each_order(
            "SELECT orders.id AS order_id, deliveries.status, deliveries.shipped_at,"
            " deliveries.delivered_at, deliveries.signed_by FROM orders"
            " LEFT JOIN deliveries ON deliveries.order_id = orders.id"
            " WHERE orders.customer_id = ? ORDER BY orders.id"
        )

    def _for_each_order(self, query: str) -> list[dict]:
        return [dict(row) for row in self._conn.execute(query, (self._customer_id,))]

    def refund_due(self, charge_id: int) -> int:
        """For checking what the model asks for. The model cannot run this."""
        return rules.refund_due(self._conn, self._ticket_id, charge_id)

    def still_on_its_way(self) -> bool:
        """For applying the delivery rules. The model cannot run this either."""
        return rules.still_on_its_way(self._conn, self._ticket_id)

    def cancellation_on_record(self) -> bool:
        """For applying the cancellation rules. The model cannot run this either."""
        return rules.cancellation_on_record(self._conn, self._ticket_id)

    def get_customer(self) -> dict:
        row = self._conn.execute(
            "SELECT id, name, email FROM customers WHERE id = ?",
            (self._customer_id,),
        ).fetchone()
        return dict(row)

    def get_charges(self) -> list[dict]:
        """Each charge with its order, and how much of it is already refunded."""
        rows = self._conn.execute(
            """
            SELECT charges.id AS charge_id,
                   charges.amount_cents,
                   charges.created_at AS charged_at,
                   COALESCE(SUM(refunds.amount_cents), 0) AS refunded_cents,
                   orders.id AS order_id,
                   orders.total_cents AS order_total_cents,
                   orders.created_at AS ordered_at
            FROM charges
            JOIN orders ON orders.id = charges.order_id
            LEFT JOIN refunds ON refunds.charge_id = charges.id
            WHERE orders.customer_id = ?
            GROUP BY charges.id
            ORDER BY charges.id
            """,
            (self._customer_id,),
        )
        return [dict(row) for row in rows]
