import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from shop.approvals import create_approval, decide
from shop.db import connect, create_tables
from shop.refunds import RefundRefused, RefundRequest, refund_charge
from shop.seed import seed

# Ticket 1's customer owns charges 1001 and 1002, each for 4999.

NOW = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)
TOO_LATE = NOW + timedelta(hours=24)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "shop.db"
    conn = connect(path)
    create_tables(conn)
    seed(conn)
    conn.close()
    return path


@pytest.fixture
def db(path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    yield conn
    conn.close()


def ask(db: sqlite3.Connection, charge_id: int = 1001, amount: int = 4999) -> int:
    """A request still waiting for a person."""
    return create_approval(db, uuid4().hex, 1, charge_id, amount, now=NOW)["id"]


def approved(db: sqlite3.Connection, charge_id: int = 1001, amount: int = 4999) -> int:
    approval_id = ask(db, charge_id, amount)
    decide(db, approval_id, True, now=NOW)
    return approval_id


def pay(
    db: sqlite3.Connection,
    approval_id: int,
    charge_id: int = 1001,
    amount: int = 4999,
    key: str = "a",
    ticket_id: int = 1,
    now: datetime = NOW,
) -> dict:
    request = RefundRequest(approval_id, charge_id, amount, key)
    return refund_charge(db, ticket_id, request, now=now)


def refunded(db: sqlite3.Connection) -> list[tuple[int, int]]:
    rows = db.execute("SELECT charge_id, amount_cents FROM refunds ORDER BY id")
    return [tuple(row) for row in rows]


def test_an_approved_refund_is_saved(path: Path, db: sqlite3.Connection) -> None:
    result = pay(db, approved(db))
    assert (result["charge_id"], result["amount_cents"]) == (1001, 4999)
    other = connect(path)
    assert refunded(other) == [(1001, 4999)]
    other.close()


# No money moves without an approval that matches in every way.


@pytest.mark.parametrize("approval_id", [None, "", 0])
def test_an_empty_approval_is_rejected(approval_id: object) -> None:
    with pytest.raises(ValueError, match="approval_id"):
        RefundRequest(approval_id, 1001, 4999, "a")


def test_an_approval_that_does_not_exist(db: sqlite3.Connection) -> None:
    with pytest.raises(RefundRefused, match="no such approval"):
        pay(db, 99)
    assert refunded(db) == []


def test_a_request_nobody_has_decided(db: sqlite3.Connection) -> None:
    with pytest.raises(RefundRefused, match="pending"):
        pay(db, ask(db))
    assert refunded(db) == []


def test_a_rejected_request(db: sqlite3.Connection) -> None:
    approval_id = ask(db)
    decide(db, approval_id, False, now=NOW)
    with pytest.raises(RefundRefused, match="rejected"):
        pay(db, approval_id)
    assert refunded(db) == []


def test_an_expired_approval(db: sqlite3.Connection) -> None:
    with pytest.raises(RefundRefused, match="expired"):
        pay(db, approved(db), now=TOO_LATE)
    assert refunded(db) == []


def test_an_approval_for_another_ticket(db: sqlite3.Connection) -> None:
    db.execute(
        "INSERT INTO tickets VALUES (99, 1, 'Me again.', '2026-11-03T08:45:00Z')"
    )
    db.commit()
    with pytest.raises(RefundRefused, match="ticket"):
        pay(db, approved(db), ticket_id=99)
    assert refunded(db) == []


@pytest.mark.parametrize(("charge_id", "amount"), [(1002, 4999), (1001, 4998)])
def test_an_approval_for_a_different_charge_or_amount(
    db: sqlite3.Connection, charge_id: int, amount: int
) -> None:
    with pytest.raises(RefundRefused, match="does not match"):
        pay(db, approved(db), charge_id=charge_id, amount=amount)
    assert refunded(db) == []


def test_an_approval_whose_customer_no_longer_owns_the_ticket(
    db: sqlite3.Connection,
) -> None:
    approval_id = approved(db)
    db.execute("UPDATE orders SET customer_id = 2 WHERE id = 101")
    db.execute("UPDATE tickets SET customer_id = 2 WHERE id = 1")
    db.commit()
    with pytest.raises(RefundRefused, match="customer"):
        pay(db, approval_id)
    assert refunded(db) == []


def test_an_approval_works_once(db: sqlite3.Connection) -> None:
    approval_id = approved(db, amount=1000)
    pay(db, approval_id, amount=1000, key="a")
    with pytest.raises(RefundRefused, match="already used"):
        pay(db, approval_id, amount=1000, key="b")
    assert refunded(db) == [(1001, 1000)]


# Retries and limits.


def test_a_repeated_call_refunds_once_even_after_expiry(
    db: sqlite3.Connection,
) -> None:
    approval_id = approved(db)
    first = pay(db, approval_id)
    assert pay(db, approval_id, now=TOO_LATE) == first
    assert refunded(db) == [(1001, 4999)]


def test_a_key_cannot_be_reused_for_a_different_refund(
    db: sqlite3.Connection,
) -> None:
    first, second = approved(db, amount=1000), approved(db, amount=1000)
    pay(db, first, amount=1000, key="a")
    with pytest.raises(RefundRefused, match="key"):
        pay(db, second, amount=1000, key="a")
    assert refunded(db) == [(1001, 1000)]


def test_approved_refunds_cannot_add_up_past_the_charge(
    db: sqlite3.Connection,
) -> None:
    first, second = approved(db, amount=3000), approved(db, amount=2000)
    pay(db, first, amount=3000, key="a")
    with pytest.raises(RefundRefused, match="1999 cents remain"):
        pay(db, second, amount=2000, key="b")
    assert refunded(db) == [(1001, 3000)]


@pytest.mark.parametrize("charge_id", [2001, 9999])
def test_only_the_ticket_customers_charges_can_be_refunded(
    db: sqlite3.Connection, charge_id: int
) -> None:
    with pytest.raises(RefundRefused):
        pay(db, approved(db), charge_id=charge_id)
    assert refunded(db) == []


@pytest.mark.parametrize(
    ("charge_id", "amount", "key"),
    [
        (1001, 0, "a"),
        (1001, -1, "a"),
        (1001, 10.5, "a"),
        (1001, "100", "a"),
        (1001, True, "a"),
        (1001, 2**63, "a"),
        ("1001", 100, "a"),
        (1001, 100, ""),
        (1001, 100, None),
    ],
)
def test_bad_input_is_rejected(charge_id, amount, key) -> None:
    with pytest.raises(ValueError):
        RefundRequest(1, charge_id, amount, key)


@pytest.mark.parametrize("keys", [("a", "a"), ("a", "b")])
@pytest.mark.parametrize("approvals", [1, 2])
def test_simultaneous_calls_refund_once(
    path: Path, db: sqlite3.Connection, keys: tuple[str, str], approvals: int
) -> None:
    ids = [approved(db) for _ in range(approvals)]
    start = Barrier(2)

    def attempt(n: int) -> None:
        conn = connect(path)
        start.wait()
        try:
            pay(conn, ids[n % approvals], key=keys[n])
        except RefundRefused:
            pass
        finally:
            conn.close()

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(attempt, range(2)))

    assert refunded(db) == [(1001, 4999)]


# Nothing about the order may have changed since the approval was requested.


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE charges SET amount_cents = 6000 WHERE id = 1001",
        "UPDATE orders SET total_cents = 9998 WHERE id = 101",
        "INSERT INTO charges VALUES (1003, 101, 4999, '2026-11-03T09:00:00Z')",
        "DELETE FROM charges WHERE id = 1002",
    ],
)
def test_an_order_that_changed_after_approval(
    db: sqlite3.Connection, change: str
) -> None:
    approval_id = approved(db)
    db.execute(change)
    db.commit()
    with pytest.raises(RefundRefused, match="changed"):
        pay(db, approval_id)
    assert refunded(db) == []


def test_an_order_that_changed_before_the_decision(db: sqlite3.Connection) -> None:
    approval_id = ask(db)
    db.execute("UPDATE orders SET total_cents = 9998 WHERE id = 101")
    db.commit()
    decide(db, approval_id, True, now=NOW)
    with pytest.raises(RefundRefused, match="changed"):
        pay(db, approval_id)


def test_both_halves_of_a_duplicate_are_not_refunded(db: sqlite3.Connection) -> None:
    first, second = approved(db, charge_id=1001), approved(db, charge_id=1002)
    pay(db, first, charge_id=1001, key="a")
    with pytest.raises(RefundRefused, match="changed"):
        pay(db, second, charge_id=1002, key="b")
    assert refunded(db) == [(1001, 4999)]


def test_a_change_to_another_order_does_not_block(db: sqlite3.Connection) -> None:
    approval_id = approved(db)
    db.execute("INSERT INTO orders VALUES (102, 1, 100, '2026-11-03T09:00:00Z')")
    db.execute("INSERT INTO charges VALUES (1020, 102, 100, '2026-11-03T09:00:01Z')")
    db.commit()
    pay(db, approval_id)
    assert refunded(db) == [(1001, 4999)]


def test_simultaneous_refunds_of_one_order_pay_once(
    path: Path, db: sqlite3.Connection
) -> None:
    ids = {1001: approved(db, charge_id=1001), 1002: approved(db, charge_id=1002)}
    start = Barrier(2)

    def attempt(charge_id: int) -> None:
        conn = connect(path)
        start.wait()
        try:
            pay(
                conn,
                ids[charge_id],
                charge_id=charge_id,
                key=str(charge_id),
            )
        except RefundRefused:
            pass
        finally:
            conn.close()

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(attempt, ids))

    assert len(refunded(db)) == 1


DELIVERED = (
    "UPDATE deliveries SET status = 'delivered',"
    " delivered_at = '2026-11-20T12:00:00Z' WHERE order_id = "
)


@pytest.mark.parametrize(
    "change",
    [
        "INSERT INTO cancellations VALUES (101, '2026-11-03T09:00:00Z')",
        DELIVERED + "101",
        (
            "UPDATE deliveries SET shipped_at = '2026-11-02T18:00:00Z'"
            " WHERE order_id = 101"
        ),
        "DELETE FROM deliveries WHERE order_id = 101",
    ],
)
def test_order_records_that_changed_after_approval(
    db: sqlite3.Connection, change: str
) -> None:
    approval_id = approved(db)
    db.execute(change)
    db.commit()
    with pytest.raises(RefundRefused, match="changed"):
        pay(db, approval_id)
    assert refunded(db) == []


@pytest.mark.parametrize(
    ("ticket_id", "charge_id", "amount", "change"),
    [
        (6, 6001, 6400, DELIVERED + "601"),  # the lost parcel turns up
        (7, 7001, 8800, None),  # nothing is due on a delivered parcel
        (3, 3001, 7900, "DELETE FROM cancellations WHERE order_id = 301"),
        (
            4,
            4001,
            11000,
            (
                "UPDATE cancellations SET cancelled_at = '2026-11-06T12:00:00Z'"
                " WHERE order_id = 401"
            ),
        ),
    ],
)
def test_a_refund_is_not_paid_once_its_grounds_are_gone(
    db: sqlite3.Connection,
    ticket_id: int,
    charge_id: int,
    amount: int,
    change: str | None,
) -> None:
    if change is None:  # the policy stops this one before it can be approved
        with pytest.raises(ValueError, match="policy"):
            create_approval(db, "run", ticket_id, charge_id, amount, now=NOW)
        return
    approval_id = create_approval(db, "run", ticket_id, charge_id, amount, now=NOW)
    decide(db, approval_id["id"], True, now=NOW)
    db.execute(change)
    db.commit()
    with pytest.raises(RefundRefused, match="changed"):
        pay(
            db,
            approval_id["id"],
            charge_id=charge_id,
            amount=amount,
            ticket_id=ticket_id,
        )
    assert refunded(db) == []


def test_records_of_another_order_do_not_block(db: sqlite3.Connection) -> None:
    approval_id = approved(db)
    db.execute(DELIVERED + "601")
    db.commit()
    pay(db, approval_id)
    assert refunded(db) == [(1001, 4999)]
