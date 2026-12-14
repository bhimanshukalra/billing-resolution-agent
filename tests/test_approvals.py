import json
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from conftest import add_refund

from shop.approvals import (
    create_approval,
    decide,
    order_state,
    pending_approvals,
)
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
        "order_state": order_state(db, 1002),
        "status": "pending",
        "created_at": "2026-11-03T09:00:00Z",
        "expires_at": "2026-11-04T09:00:00Z",
        "decided_at": None,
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
    add_refund(db, 1002, 4000, "a")
    db.commit()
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


LATER = NOW + timedelta(hours=1)
TOO_LATE = NOW + timedelta(hours=24)


@pytest.fixture
def pending(db: sqlite3.Connection) -> int:
    return create_approval(db, "run-1", 1, 1002, 4999, now=NOW)["id"]


@pytest.mark.parametrize(
    ("approve", "status"), [(True, "approved"), (False, "rejected")]
)
def test_a_person_decides(
    db: sqlite3.Connection, pending: int, approve: bool, status: str
) -> None:
    decided = decide(db, pending, approve, now=LATER)
    assert (decided["status"], decided["decided_at"]) == (
        status,
        "2026-11-03T10:00:00Z",
    )
    assert db.execute("SELECT COUNT(*) FROM refunds").fetchone()[0] == 0


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("second", [True, False])
def test_a_decision_cannot_be_changed(
    db: sqlite3.Connection, pending: int, first: bool, second: bool
) -> None:
    decide(db, pending, first, now=LATER)
    with pytest.raises(ValueError, match="already"):
        decide(db, pending, second, now=LATER)
    status = db.execute("SELECT status FROM approvals").fetchone()[0]
    assert status == ("approved" if first else "rejected")


def test_an_expired_request_cannot_be_decided(
    db: sqlite3.Connection, pending: int
) -> None:
    with pytest.raises(ValueError, match="expired"):
        decide(db, pending, True, now=TOO_LATE)
    assert db.execute("SELECT status FROM approvals").fetchone()[0] == "pending"


def test_an_unknown_request_cannot_be_decided(db: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="no approval"):
        decide(db, 99, True)


def test_lists_only_what_can_still_be_decided(
    db: sqlite3.Connection, pending: int
) -> None:
    assert [a["id"] for a in pending_approvals(db, now=LATER)] == [pending]
    assert pending_approvals(db, now=TOO_LATE) == []
    decide(db, pending, False, now=LATER)
    assert pending_approvals(db, now=LATER) == []


def test_the_stored_state_covers_the_order_and_its_records(
    db: sqlite3.Connection,
) -> None:
    records = [None, "in_transit", "2026-11-02T16:00:00Z", None, None]
    assert json.loads(order_state(db, 1002)) == [
        [101, 1, 4999, charge, 4999, 0, *records] for charge in (1001, 1002)
    ]
