import sqlite3
from collections.abc import Iterator

import pytest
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


def decide(db: sqlite3.Connection, ticket_id: int, **finish: object) -> RunResult:
    client = FakeClient(
        finishes(**({"complaint": "never_arrived", "reason": "Why."} | finish))
    )
    result = run_agent(client, "a-model", ReadTools(db, ticket_id))
    assert len(client.requests) == 1  # code decides without asking again
    return result


def shipped_just_before_ticket_6(db: sqlite3.Connection) -> None:
    db.execute(
        "UPDATE deliveries SET shipped_at = '2026-11-15T08:00:00Z' WHERE order_id = 601"
    )


@pytest.mark.parametrize("outcome", ["refused", "needs_customer_answer", "escalated"])
def test_a_parcel_marked_delivered_goes_to_a_person(
    db: sqlite3.Connection, outcome: str
) -> None:
    result = decide(db, 7, outcome=outcome)
    assert result.outcome == Outcome.ESCALATED
    assert HANDOVER in result.reply


def test_the_reason_says_when_code_changed_the_outcome(
    db: sqlite3.Connection,
) -> None:
    assert "Code changed" in decide(db, 7, outcome="refused").reason
    assert decide(db, 7, outcome="escalated").reason == "Why."


def test_a_lost_parcel_cannot_be_refused(db: sqlite3.Connection) -> None:
    assert decide(db, 6, outcome="refused").outcome == Outcome.ESCALATED


def test_a_lost_parcel_can_be_refunded(db: sqlite3.Connection) -> None:
    result = decide(db, 6, outcome="needs_approval", charge_id=6001, amount_cents=6400)
    assert (result.outcome, result.amount_cents) == (Outcome.NEEDS_APPROVAL, 6400)


def test_an_order_never_sent_goes_to_a_person(db: sqlite3.Connection) -> None:
    assert decide(db, 5, outcome="refused").outcome == Outcome.ESCALATED


def test_a_parcel_still_on_its_way_can_be_refused(db: sqlite3.Connection) -> None:
    shipped_just_before_ticket_6(db)
    result = decide(db, 6, outcome="refused")
    assert result.outcome == Outcome.REFUSED
    assert "may still arrive" in result.reply
    assert "did not mean to place" not in result.reply


def test_other_complaints_are_left_to_the_model(db: sqlite3.Connection) -> None:
    result = decide(db, 7, outcome="refused", complaint="other")
    assert result.outcome == Outcome.REFUSED
