import json
import sqlite3
from collections.abc import Iterator

import pytest
from conftest import add_refund

from shop.db import connect, create_tables
from shop.seed import seed
from shop.tools import ReadTools


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = connect(":memory:")
    create_tables(conn)
    seed(conn)
    yield conn
    conn.close()


def test_get_ticket_returns_the_ticket_of_this_run(db: sqlite3.Connection) -> None:
    ticket = ReadTools(db, ticket_id=1).get_ticket()
    assert ticket["id"] == 1
    assert "charged twice" in ticket["body"]


def test_get_customer_returns_who_raised_the_ticket(db: sqlite3.Connection) -> None:
    assert ReadTools(db, ticket_id=2).get_customer() == {
        "id": 2,
        "name": "Daniel Okafor",
        "email": "daniel@example.com",
    }


def test_get_charges_includes_the_order(db: sqlite3.Connection) -> None:
    assert ReadTools(db, ticket_id=1).get_charges()[0] == {
        "charge_id": 1001,
        "amount_cents": 4999,
        "charged_at": "2026-11-02T10:15:04Z",
        "refunded_cents": 0,
        "order_id": 101,
        "order_total_cents": 4999,
        "ordered_at": "2026-11-02T10:15:00Z",
    }


@pytest.mark.parametrize(
    ("ticket_id", "charge_ids"), [(1, [1001, 1002]), (2, [2001, 2002])]
)
def test_get_charges_never_returns_another_customers(
    db: sqlite3.Connection, ticket_id: int, charge_ids: list[int]
) -> None:
    charges = ReadTools(db, ticket_id).get_charges()
    assert [c["charge_id"] for c in charges] == charge_ids


def test_get_charges_adds_up_refunds(db: sqlite3.Connection) -> None:
    for amount, key in [(1000, "a"), (500, "b")]:
        add_refund(db, 1001, amount, key)
    charges = ReadTools(db, ticket_id=1).get_charges()
    assert [c["refunded_cents"] for c in charges] == [1500, 0]


def test_unknown_ticket_is_refused(db: sqlite3.Connection) -> None:
    with pytest.raises(LookupError):
        ReadTools(db, ticket_id=99)


def test_results_can_be_sent_to_the_model_as_json(db: sqlite3.Connection) -> None:
    tools = ReadTools(db, ticket_id=1)
    json.dumps([tools.get_ticket(), tools.get_customer(), tools.get_charges()])


def test_get_policy_returns_the_refund_policy(db: sqlite3.Connection) -> None:
    policy = ReadTools(db, ticket_id=1).get_policy()["policy"]
    for heading in ("Charged twice", "Cancelled but charged", "Never arrived"):
        assert f"## {heading}" in policy
    assert "10.00" in policy  # the fee that makes a refund partial


def test_the_policy_names_nobody_and_no_order(db: sqlite3.Connection) -> None:
    """It gives rules. It must not give away the answer to a seeded ticket."""
    policy = ReadTools(db, ticket_id=1).get_policy()["policy"]
    for (name,) in db.execute("SELECT name FROM customers"):
        assert name.split()[0] not in policy
    for (number,) in db.execute("SELECT id FROM orders UNION SELECT id FROM charges"):
        assert str(number) not in policy
