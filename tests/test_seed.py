import sqlite3
from collections.abc import Iterator

import pytest

from shop.db import connect, create_tables
from shop.seed import seed


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = connect(":memory:")
    create_tables(conn)
    seed(conn)
    yield conn
    conn.close()


def charges_for_ticket(db: sqlite3.Connection, ticket_id: int) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT charges.order_id, charges.amount_cents, orders.total_cents"
        " FROM tickets"
        " JOIN orders ON orders.customer_id = tickets.customer_id"
        " JOIN charges ON charges.order_id = orders.id"
        " WHERE tickets.id = ?",
        (ticket_id,),
    ).fetchall()


def test_ticket_1_is_one_order_charged_twice(db: sqlite3.Connection) -> None:
    charges = charges_for_ticket(db, 1)
    assert len(charges) == 2
    assert len({c["order_id"] for c in charges}) == 1
    assert [c["amount_cents"] for c in charges] == [charges[0]["total_cents"]] * 2


def test_ticket_2_is_two_orders_charged_once_each(db: sqlite3.Connection) -> None:
    charges = charges_for_ticket(db, 2)
    assert len(charges) == 2
    assert len({c["order_id"] for c in charges}) == 2
    assert len({c["amount_cents"] for c in charges}) == 1
    assert all(c["amount_cents"] == c["total_cents"] for c in charges)


def test_no_money_has_been_refunded_yet(db: sqlite3.Connection) -> None:
    assert db.execute("SELECT COUNT(*) FROM refunds").fetchone()[0] == 0


def test_seed_is_saved(tmp_path) -> None:
    path = tmp_path / "shop.db"
    conn = connect(path)
    create_tables(conn)
    seed(conn)
    conn.close()

    reopened = connect(path)
    assert reopened.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 7
    reopened.close()


def records_for_ticket(db: sqlite3.Connection, ticket_id: int) -> sqlite3.Row:
    (row,) = db.execute(
        "SELECT cancellations.cancelled_at, deliveries.status, deliveries.shipped_at,"
        " deliveries.signed_by, charges.amount_cents, orders.total_cents"
        " FROM tickets"
        " JOIN orders ON orders.customer_id = tickets.customer_id"
        " JOIN charges ON charges.order_id = orders.id"
        " JOIN deliveries ON deliveries.order_id = orders.id"
        " LEFT JOIN cancellations ON cancellations.order_id = orders.id"
        " WHERE tickets.id = ?",
        (ticket_id,),
    ).fetchall()
    assert row["amount_cents"] == row["total_cents"]
    return row


def test_ticket_3_was_cancelled_before_it_shipped(db: sqlite3.Connection) -> None:
    records = records_for_ticket(db, 3)
    assert records["cancelled_at"] and records["status"] == "not_shipped"


def test_ticket_4_was_cancelled_after_it_shipped(db: sqlite3.Connection) -> None:
    records = records_for_ticket(db, 4)
    assert records["cancelled_at"] > records["shipped_at"]


def test_ticket_5_says_cancelled_but_nothing_records_it(
    db: sqlite3.Connection,
) -> None:
    assert records_for_ticket(db, 5)["cancelled_at"] is None


def test_ticket_6_never_arrived_and_the_records_agree(
    db: sqlite3.Connection,
) -> None:
    assert records_for_ticket(db, 6)["status"] == "in_transit"


def test_ticket_7_never_arrived_but_someone_signed(db: sqlite3.Connection) -> None:
    records = records_for_ticket(db, 7)
    assert records["status"] == "delivered" and records["signed_by"]


def test_every_order_has_a_delivery_record(db: sqlite3.Connection) -> None:
    missing = db.execute(
        "SELECT COUNT(*) FROM orders LEFT JOIN deliveries"
        " ON deliveries.order_id = orders.id WHERE deliveries.order_id IS NULL"
    )
    assert missing.fetchone()[0] == 0
