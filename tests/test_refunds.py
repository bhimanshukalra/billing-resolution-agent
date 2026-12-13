import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from shop.db import connect, create_tables
from shop.refunds import RefundRefused, RefundRequest, refund_charge
from shop.seed import seed

# Ticket 1's customer owns charges 1001 and 1002, each for 4999.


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


def refunded(db: sqlite3.Connection) -> list[tuple[int, int]]:
    rows = db.execute("SELECT charge_id, amount_cents FROM refunds ORDER BY id")
    return [tuple(row) for row in rows]


def test_refund_is_saved(path: Path, db: sqlite3.Connection) -> None:
    result = refund_charge(db, 1, RefundRequest(1001, 4999, "a"))
    assert (result["charge_id"], result["amount_cents"]) == (1001, 4999)
    other = connect(path)
    assert refunded(other) == [(1001, 4999)]
    other.close()


def test_repeated_call_refunds_once(db: sqlite3.Connection) -> None:
    request = RefundRequest(1001, 4999, "a")
    first = refund_charge(db, 1, request)
    assert refund_charge(db, 1, request) == first
    assert refunded(db) == [(1001, 4999)]


@pytest.mark.parametrize(("charge_id", "amount"), [(1002, 1000), (1001, 500)])
def test_key_cannot_be_reused_for_a_different_refund(
    db: sqlite3.Connection, charge_id: int, amount: int
) -> None:
    refund_charge(db, 1, RefundRequest(1001, 1000, "a"))
    with pytest.raises(RefundRefused):
        refund_charge(db, 1, RefundRequest(charge_id, amount, "a"))
    assert refunded(db) == [(1001, 1000)]


def test_refund_above_the_charge_is_refused(db: sqlite3.Connection) -> None:
    with pytest.raises(RefundRefused):
        refund_charge(db, 1, RefundRequest(1001, 5000, "a"))
    assert refunded(db) == []


def test_partial_refunds_cannot_add_up_past_the_charge(
    db: sqlite3.Connection,
) -> None:
    refund_charge(db, 1, RefundRequest(1001, 3000, "a"))
    with pytest.raises(RefundRefused):
        refund_charge(db, 1, RefundRequest(1001, 2000, "b"))
    refund_charge(db, 1, RefundRequest(1001, 1999, "c"))
    assert refunded(db) == [(1001, 3000), (1001, 1999)]


@pytest.mark.parametrize("charge_id", [2001, 9999])
def test_only_the_ticket_customers_charges_can_be_refunded(
    db: sqlite3.Connection, charge_id: int
) -> None:
    with pytest.raises(RefundRefused):
        refund_charge(db, 1, RefundRequest(charge_id, 100, "a"))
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
        RefundRequest(charge_id, amount, key)


@pytest.mark.parametrize("keys", [("a", "a"), ("a", "b")])
def test_simultaneous_calls_refund_once(path: Path, keys: tuple[str, str]) -> None:
    start = Barrier(2)

    def attempt(key: str) -> None:
        conn = connect(path)
        start.wait()
        try:
            refund_charge(conn, 1, RefundRequest(1001, 4999, key))
        except RefundRefused:
            pass
        finally:
            conn.close()

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(attempt, keys))

    conn = connect(path)
    assert refunded(conn) == [(1001, 4999)]
    conn.close()
