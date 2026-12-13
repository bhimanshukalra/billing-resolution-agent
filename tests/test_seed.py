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
    assert reopened.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 2
    reopened.close()
