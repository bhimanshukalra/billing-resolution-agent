"""The only code that moves money.

It does not check approvals yet, so it must not be given to the agent until it
does.
"""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

MAX_SQLITE_INT = 2**63 - 1


class RefundRefused(Exception):
    """No money moved. The message says why."""


@dataclass(frozen=True)
class RefundRequest:
    charge_id: int
    amount_cents: int
    idempotency_key: str  # one per intended refund; a retry sends the same one

    def __post_init__(self) -> None:
        for name in ("charge_id", "amount_cents"):
            value = getattr(self, name)
            # type() rather than isinstance(), because True is also an int.
            if type(value) is not int or not 0 < value <= MAX_SQLITE_INT:
                raise ValueError(f"{name} must be a positive whole number")
        if not isinstance(self.idempotency_key, str) or not self.idempotency_key:
            raise ValueError("idempotency_key must be a non-empty string")


def refund_charge(
    conn: sqlite3.Connection, ticket_id: int, request: RefundRequest
) -> dict:
    """Refund part or all of a charge belonging to the ticket's customer.

    Calling again with the same key returns the first refund and moves nothing.
    """
    with conn:  # commits on return, rolls back on an exception
        # Take the write lock before reading, so that no other connection can
        # refund between the checks below and the insert.
        conn.execute("BEGIN IMMEDIATE")

        charge = conn.execute(
            "SELECT charges.amount_cents FROM charges"
            " JOIN orders ON orders.id = charges.order_id"
            " JOIN tickets ON tickets.customer_id = orders.customer_id"
            " WHERE charges.id = ? AND tickets.id = ?",
            (request.charge_id, ticket_id),
        ).fetchone()
        if charge is None:
            raise RefundRefused("no such charge for this customer")

        earlier = conn.execute(
            "SELECT id AS refund_id, charge_id, amount_cents, created_at"
            " FROM refunds WHERE idempotency_key = ?",
            (request.idempotency_key,),
        ).fetchone()
        if earlier is not None:
            if (earlier["charge_id"], earlier["amount_cents"]) != (
                request.charge_id,
                request.amount_cents,
            ):
                raise RefundRefused("key already used for a different refund")
            return dict(earlier)

        refunded = conn.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM refunds WHERE charge_id = ?",
            (request.charge_id,),
        ).fetchone()[0]
        remaining = charge["amount_cents"] - refunded
        if request.amount_cents > remaining:
            raise RefundRefused(f"only {remaining} cents remain on this charge")

        created_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        refund_id = conn.execute(
            "INSERT INTO refunds (charge_id, amount_cents, idempotency_key, created_at)"
            " VALUES (?, ?, ?, ?)",
            (
                request.charge_id,
                request.amount_cents,
                request.idempotency_key,
                created_at,
            ),
        ).lastrowid
        return {
            "refund_id": refund_id,
            "charge_id": request.charge_id,
            "amount_cents": request.amount_cents,
            "created_at": created_at,
        }
