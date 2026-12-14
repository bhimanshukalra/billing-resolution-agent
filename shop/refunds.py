"""The only code that moves money.

No money moves without a person's approval that matches the refund exactly. The
agent is not given this: it can only ask for an approval.
"""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from shop.approvals import order_state, timestamp

MAX_SQLITE_INT = 2**63 - 1


class RefundRefused(Exception):
    """No money moved. The message says why."""


@dataclass(frozen=True)
class RefundRequest:
    approval_id: int
    charge_id: int
    amount_cents: int
    idempotency_key: str  # one per intended refund; a retry sends the same one

    def __post_init__(self) -> None:
        for name in ("approval_id", "charge_id", "amount_cents"):
            value = getattr(self, name)
            # type() rather than isinstance(), because True is also an int.
            if type(value) is not int or not 0 < value <= MAX_SQLITE_INT:
                raise ValueError(f"{name} must be a positive whole number")
        if not isinstance(self.idempotency_key, str) or not self.idempotency_key:
            raise ValueError("idempotency_key must be a non-empty string")


def check_approval(
    approval: sqlite3.Row | None,
    ticket_id: int,
    customer_id: int,
    request: RefundRequest,
) -> None:
    """Refuse unless the approval is for exactly this refund."""
    if approval is None:
        raise RefundRefused("no such approval")
    if approval["ticket_id"] != ticket_id:
        raise RefundRefused("the approval is for another ticket")
    if approval["customer_id"] != customer_id:
        raise RefundRefused("the approval is for another customer")
    if (approval["charge_id"], approval["amount_cents"]) != (
        request.charge_id,
        request.amount_cents,
    ):
        raise RefundRefused("the approval does not match this charge and amount")
    if approval["status"] != "approved":
        raise RefundRefused(f"the approval is {approval['status']}, not approved")


def refund_charge(
    conn: sqlite3.Connection,
    ticket_id: int,
    request: RefundRequest,
    now: datetime | None = None,
) -> dict:
    """Carry out an approved refund of a charge of the ticket's customer.

    Calling again with the same key returns the first refund and moves nothing.
    """
    with conn:  # commits on return, rolls back on an exception
        # Take the write lock before reading, so that no other connection can
        # refund between the checks below and the insert.
        conn.execute("BEGIN IMMEDIATE")

        charge = conn.execute(
            "SELECT charges.amount_cents, orders.customer_id FROM charges"
            " JOIN orders ON orders.id = charges.order_id"
            " JOIN tickets ON tickets.customer_id = orders.customer_id"
            " WHERE charges.id = ? AND tickets.id = ?",
            (request.charge_id, ticket_id),
        ).fetchone()
        if charge is None:
            raise RefundRefused("no such charge for this customer")

        approval = conn.execute(
            "SELECT * FROM approvals WHERE id = ?", (request.approval_id,)
        ).fetchone()
        check_approval(approval, ticket_id, charge["customer_id"], request)

        earlier = conn.execute(
            "SELECT id AS refund_id, approval_id, charge_id, amount_cents, created_at"
            " FROM refunds WHERE idempotency_key = ?",
            (request.idempotency_key,),
        ).fetchone()
        if earlier is not None:
            earlier_dict = dict(earlier)
            # Charge and amount already match, as both match the approval.
            if earlier["approval_id"] != request.approval_id:
                raise RefundRefused("key already used for a different refund")
            del earlier_dict["approval_id"]
            return earlier_dict

        # These come after the retry case: a refund already made stays reported.
        moment = timestamp(now or datetime.now(UTC))
        if approval["expires_at"] <= moment:
            raise RefundRefused("the approval has expired")
        if conn.execute(
            "SELECT 1 FROM refunds WHERE approval_id = ?", (request.approval_id,)
        ).fetchone():
            raise RefundRefused("the approval was already used")

        refunded = conn.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM refunds WHERE charge_id = ?",
            (request.charge_id,),
        ).fetchone()[0]
        remaining = charge["amount_cents"] - refunded
        if request.amount_cents > remaining:
            raise RefundRefused(f"only {remaining} cents remain on this charge")
        if order_state(conn, request.charge_id) != approval["order_state"]:
            raise RefundRefused("the order has changed since approval was requested")

        refund_id = conn.execute(
            "INSERT INTO refunds (approval_id, charge_id, amount_cents,"
            " idempotency_key, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                request.approval_id,
                request.charge_id,
                request.amount_cents,
                request.idempotency_key,
                moment,
            ),
        ).lastrowid
        return {
            "refund_id": refund_id,
            "charge_id": request.charge_id,
            "amount_cents": request.amount_cents,
            "created_at": moment,
        }
