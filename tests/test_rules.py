import sqlite3
from collections.abc import Iterator

import pytest
from conftest import add_refund
from test_loop import FakeClient, finishes, wants

from agent.loop import run_agent
from agent.outcomes import Outcome
from shop.approvals import create_approval
from shop.db import connect, create_tables
from shop.rules import RETURN_FEE_CENTS, refund_due
from shop.seed import seed
from shop.tools import POLICY, ReadTools


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = connect(":memory:")
    create_tables(conn)
    seed(conn)
    yield conn
    conn.close()


@pytest.mark.parametrize(
    ("ticket_id", "charge_id", "due"),
    [
        (1, 1001, 4999),  # charged twice, so either charge may be returned
        (1, 1002, 4999),
        (2, 2001, 0),  # two orders, charged once each
        (3, 3001, 7900),  # cancelled before shipping
        (4, 4001, 11000),  # cancelled after shipping, so less the fee
        (5, 5001, 0),  # no cancellation on record
        (6, 6001, 6400),  # in transit too long
        (7, 7001, 0),  # marked delivered
        (3, 4001, 0),  # another customer's charge
    ],
)
def test_what_the_policy_allows_on_the_seeded_cases(
    db: sqlite3.Connection, ticket_id: int, charge_id: int, due: int
) -> None:
    assert refund_due(db, ticket_id, charge_id) == due


def test_the_fee_is_taken_once(db: sqlite3.Connection) -> None:
    add_refund(db, 4001, 11000, "a")
    assert refund_due(db, 4, 4001) == 0  # the 10.00 left is the fee


def test_a_duplicate_is_returned_once(db: sqlite3.Connection) -> None:
    add_refund(db, 1002, 4999, "a")
    assert refund_due(db, 1, 1001) == 0
    assert refund_due(db, 1, 1002) == 0


def test_a_charge_smaller_than_the_fee(db: sqlite3.Connection) -> None:
    db.execute("UPDATE orders SET total_cents = 500 WHERE id = 401")
    db.execute("UPDATE charges SET amount_cents = 500 WHERE id = 4001")
    assert refund_due(db, 4, 4001) == 0


@pytest.mark.parametrize(
    ("shipped_at", "due"),
    [("2026-11-10T08:05:00Z", 0), ("2026-11-10T08:04:59Z", 6400)],
)
def test_a_parcel_is_lost_after_more_than_ten_days(
    db: sqlite3.Connection, shipped_at: str, due: int
) -> None:
    db.execute(
        "UPDATE deliveries SET shipped_at = ? WHERE order_id = 601", (shipped_at,)
    )
    assert refund_due(db, 6, 6001) == due


@pytest.mark.parametrize(
    ("ticket_id", "charge_id", "amount"), [(4, 4001, 12000), (5, 5001, 3500)]
)
def test_no_request_is_filed_for_more_than_the_policy_allows(
    db: sqlite3.Connection, ticket_id: int, charge_id: int, amount: int
) -> None:
    with pytest.raises(ValueError, match="policy"):
        create_approval(db, "run-1", ticket_id, charge_id, amount)
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0


def asks(charge_id: int, amount: int):
    return finishes(
        outcome="needs_approval",
        reason="Cancelled.",
        charge_id=charge_id,
        amount_cents=amount,
    )


@pytest.mark.parametrize("wrong", [12000, 10000])  # too much, and too little
def test_the_model_is_turned_back_from_a_wrong_amount(
    db: sqlite3.Connection, wrong: int
) -> None:
    client = FakeClient(asks(4001, wrong), asks(4001, 11000))
    result = run_agent(client, "a-model", ReadTools(db, 4))

    assert (result.outcome, result.amount_cents) == (Outcome.NEEDS_APPROVAL, 11000)
    error = client.requests[1][-1]["content"]
    assert "policy" in error
    assert "11000" not in error  # the model has to work it out itself
    assert "less the 10.00 return fee" in result.reply


def test_the_model_cannot_ask_for_a_refund_the_policy_does_not_give(
    db: sqlite3.Connection,
) -> None:
    client = FakeClient(
        asks(5001, 3500), finishes(outcome="needs_customer_answer", reason="When?")
    )
    result = run_agent(client, "a-model", ReadTools(db, 5))
    assert result.outcome == Outcome.NEEDS_CUSTOMER_ANSWER


def test_a_full_refund_does_not_mention_a_fee(db: sqlite3.Connection) -> None:
    client = FakeClient(asks(3001, 7900))
    result = run_agent(client, "a-model", ReadTools(db, 3))
    assert "fee" not in result.reply


def test_the_model_cannot_ask_code_what_is_due(db: sqlite3.Connection) -> None:
    client = FakeClient(
        wants("refund_due"), finishes(outcome="escalated", reason="Unsure.")
    )
    run_agent(client, "a-model", ReadTools(db, 4))
    assert "no such tool" in client.requests[1][-1]["content"]


def test_the_written_policy_gives_the_same_fee() -> None:
    assert f"{RETURN_FEE_CENTS / 100:.2f}" in POLICY.read_text(encoding="utf-8")


def test_refusing_a_refunded_order_says_it_was_refunded(
    db: sqlite3.Connection,
) -> None:
    add_refund(db, 4001, 11000, "a")
    client = FakeClient(finishes(outcome="refused", reason="Already refunded."))
    reply = run_agent(client, "a-model", ReadTools(db, 4)).reply
    assert "already refunded" in reply
    assert "did not mean to place" not in reply
