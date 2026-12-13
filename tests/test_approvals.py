import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest

from shop.approvals import create_approval
from shop.db import connect, create_tables
from shop.seed import seed

NOW = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = connect(":memory:")
    create_tables(conn)
    seed(conn)
    yield conn
    conn.close()


def count(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]


def test_records_what_is_to_be_approved(db: sqlite3.Connection) -> None:
    approval = create_approval(db, "run-1", 1, 1002, 4999, now=NOW)
    assert approval == {
        "id": 1,
        "run_id": "run-1",
        "ticket_id": 1,
        "customer_id": 1,
        "charge_id": 1002,
        "amount_cents": 4999,
        "status": "pending",
        "created_at": "2026-11-03T09:00:00Z",
        "expires_at": "2026-11-04T09:00:00Z",
    }


def test_creating_one_moves_no_money(db: sqlite3.Connection) -> None:
    create_approval(db, "run-1", 1, 1002, 4999)
    assert db.execute("SELECT COUNT(*) FROM refunds").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("ticket_id", "charge_id", "amount"),
    [
        (99, 1002, 4999),  # no such ticket
        (1, 2001, 100),  # another customer's charge
        (1, 9999, 100),
        (1, 1002, 5000),  # more than the charge
        (1, 1002, 0),
        (1, 1002, 49.99),
    ],
)
def test_impossible_requests_are_not_recorded(
    db: sqlite3.Connection, ticket_id: int, charge_id: int, amount: object
) -> None:
    with pytest.raises(ValueError):
        create_approval(db, "run-1", ticket_id, charge_id, amount)
    assert count(db) == 0


def test_cannot_ask_for_more_than_is_left(db: sqlite3.Connection) -> None:
    db.execute(
        "INSERT INTO refunds (charge_id, amount_cents, idempotency_key, created_at)"
        " VALUES (1002, 4000, 'a', '2026-11-03T08:00:00Z')"
    )
    with pytest.raises(ValueError):
        create_approval(db, "run-1", 1, 1002, 1000)


@pytest.mark.parametrize("run_id", ["", None])
def test_needs_a_run(db: sqlite3.Connection, run_id: object) -> None:
    with pytest.raises(ValueError):
        create_approval(db, run_id, 1, 1002, 4999)


def test_one_approval_per_run(db: sqlite3.Connection) -> None:
    create_approval(db, "run-1", 1, 1002, 4999)
    with pytest.raises(sqlite3.IntegrityError):
        create_approval(db, "run-1", 1, 1001, 4999)
    assert count(db) == 1
