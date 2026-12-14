import sqlite3
from collections.abc import Iterator

import pytest
from conftest import add_refund
from test_loop import FakeClient, finishes

from agent.loop import run_agent
from agent.outcomes import Outcome, RunResult
from agent.reply import HANDOVER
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


def decide(
    db: sqlite3.Connection, ticket_id: int, complaint: str, outcome: str
) -> RunResult:
    client = FakeClient(finishes(complaint=complaint, outcome=outcome, reason="Why."))
    return run_agent(client, "a-model", ReadTools(db, ticket_id))


@pytest.mark.parametrize("outcome", ["needs_customer_answer", "refused"])
def test_no_cancellation_on_record_asks_when_and_how(
    db: sqlite3.Connection, outcome: str
) -> None:
    result = decide(db, 5, "cancelled_but_charged", outcome)
    assert result.outcome == Outcome.NEEDS_CUSTOMER_ANSWER
    assert "no record of a cancellation" in result.reply
    assert "When did you cancel it, and how?" in result.reply


def test_it_does_not_ask_what_the_records_already_show(
    db: sqlite3.Connection,
) -> None:
    result = decide(db, 3, "cancelled_but_charged", "needs_customer_answer")
    assert result.outcome == Outcome.ESCALATED
    assert "When did you cancel" not in result.reply


def test_a_refunded_cancellation_can_be_refused(db: sqlite3.Connection) -> None:
    add_refund(db, 3001, 7900, "a")
    result = decide(db, 3, "cancelled_but_charged", "refused")
    assert result.outcome == Outcome.REFUSED
    assert "already made the refund" in result.reply


@pytest.mark.parametrize("complaint", ["cancelled_but_charged", "other"])
def test_only_a_duplicate_complaint_is_told_it_was_charged_once(
    db: sqlite3.Connection, complaint: str
) -> None:
    result = decide(db, 3, complaint, "refused")
    assert "charged once" not in result.reply
    assert HANDOVER in result.reply


def test_an_unclear_complaint_asks_which_charge(db: sqlite3.Connection) -> None:
    result = decide(db, 2, "other", "needs_customer_answer")
    assert "Which charge is your complaint about" in result.reply


def test_a_parcel_on_its_way_is_not_asked_which_charge(
    db: sqlite3.Connection,
) -> None:
    db.execute(
        "UPDATE deliveries SET shipped_at = '2026-11-15T08:00:00Z' WHERE order_id = 601"
    )
    result = decide(db, 6, "never_arrived", "needs_customer_answer")
    assert "may still arrive" in result.reply
    assert "Which charge" not in result.reply
