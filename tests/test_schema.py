import sqlite3
from collections.abc import Iterator

import pytest

from shop.db import connect, create_tables


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = connect(":memory:")
    create_tables(conn)
    conn.execute("INSERT INTO customers VALUES (1, 'Asha Rao', 'asha@example.com')")
    conn.execute("INSERT INTO orders VALUES (1, 1, 2500, '2026-01-05T10:00:00Z')")
    conn.execute("INSERT INTO charges VALUES (1, 1, 2500, '2026-01-05T10:00:01Z')")
    conn.execute("INSERT INTO tickets VALUES (1, 1, 'Help', '2026-01-05T11:00:00Z')")
    for run_id in ("run-1", "run-2"):
        conn.execute(
            "INSERT INTO approvals (run_id, ticket_id, customer_id, charge_id,"
            " amount_cents, order_state, created_at, expires_at) VALUES"
            " (?, 1, 1, 1, 2500, '', '2026-01-05T11:00:00Z', '2026-01-06T11:00:00Z')",
            (run_id,),
        )
    yield conn
    conn.close()


def add_refund(
    db: sqlite3.Connection,
    charge_id: int,
    amount_cents: object,
    key: str,
    approval_id: int | None = 1,
) -> None:
    db.execute(
        "INSERT INTO refunds (approval_id, charge_id, amount_cents, idempotency_key,"
        " created_at) VALUES (?, ?, ?, ?, '2026-01-06T09:00:00Z')",
        (approval_id, charge_id, amount_cents, key),
    )


def test_has_the_nine_tables(db: sqlite3.Connection) -> None:
    rows = db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    names = {row["name"] for row in rows}
    assert names == {
        "customers",
        "orders",
        "charges",
        "tickets",
        "refunds",
        "approvals",
        "runs",
        "cancellations",
        "deliveries",
    }


def test_idempotency_key_is_unique(db: sqlite3.Connection) -> None:
    add_refund(db, 1, 1000, "key-1")
    with pytest.raises(sqlite3.IntegrityError):
        add_refund(db, 1, 1000, "key-1")


@pytest.mark.parametrize("amount_cents", [0, -100, 10.5, None])
def test_refund_amount_must_be_positive_whole_cents(
    db: sqlite3.Connection, amount_cents: object
) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        add_refund(db, 1, amount_cents, "key-1")


def test_refund_needs_an_existing_charge(db: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        add_refund(db, 99, 1000, "key-1")


def test_one_approval_pays_one_refund(db: sqlite3.Connection) -> None:
    add_refund(db, 1, 100, "key-1", approval_id=1)
    with pytest.raises(sqlite3.IntegrityError):
        add_refund(db, 1, 100, "key-2", approval_id=1)


@pytest.mark.parametrize("approval_id", [None, 99])
def test_a_refund_needs_an_approval(
    db: sqlite3.Connection, approval_id: int | None
) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        add_refund(db, 1, 100, "key-1", approval_id=approval_id)


SHIPPED, ARRIVED = "2026-01-06T09:00:00Z", "2026-01-08T09:00:00Z"


@pytest.mark.parametrize(
    ("status", "shipped_at", "delivered_at", "signed_by"),
    [
        ("lost", SHIPPED, None, None),  # not a status
        ("not_shipped", SHIPPED, None, None),
        ("in_transit", None, None, None),
        ("in_transit", SHIPPED, ARRIVED, None),
        ("delivered", SHIPPED, None, None),
        ("delivered", ARRIVED, SHIPPED, None),  # arrived before it left
        ("in_transit", SHIPPED, None, "A. Person"),
    ],
)
def test_delivery_records_cannot_contradict_themselves(
    db: sqlite3.Connection,
    status: str,
    shipped_at: str | None,
    delivered_at: str | None,
    signed_by: str | None,
) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO deliveries VALUES (1, ?, ?, ?, ?)",
            (status, shipped_at, delivered_at, signed_by),
        )


@pytest.mark.parametrize(
    "insert",
    [
        "INSERT INTO cancellations VALUES (1, '2026-01-05T12:00:00Z')",
        "INSERT INTO deliveries VALUES (1, 'not_shipped', NULL, NULL, NULL)",
    ],
)
def test_an_order_has_at_most_one_of_each_record(
    db: sqlite3.Connection, insert: str
) -> None:
    db.execute(insert)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(insert)
