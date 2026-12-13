import sqlite3
from collections.abc import Iterator

import pytest

from agent.outcomes import Outcome, RunResult
from agent.reply import HANDOVER, draft_reply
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


def reply_for(db: sqlite3.Connection, ticket_id: int, result: RunResult) -> str:
    tools = ReadTools(db, ticket_id)
    return draft_reply(result, tools.get_customer(), tools.get_charges())


MODEL_TEXT = "I have refunded you and given a free month."


@pytest.mark.parametrize("outcome", list(Outcome))
def test_the_models_own_words_never_reach_the_customer(
    db: sqlite3.Connection, outcome: Outcome
) -> None:
    reply = reply_for(db, 1, RunResult(outcome, MODEL_TEXT, 1002, 4999))
    assert "free month" not in reply
    assert reply.startswith("Hi Asha Rao,")


@pytest.mark.parametrize("outcome", [o for o in Outcome if o != Outcome.REFUNDED])
def test_only_a_refunded_run_says_money_was_returned(
    db: sqlite3.Connection, outcome: Outcome
) -> None:
    reply = reply_for(db, 1, RunResult(outcome, "x", 1002, 4999))
    assert "We have refunded" not in reply


def test_approval_reply_says_what_is_waiting(db: sqlite3.Connection) -> None:
    result = RunResult(Outcome.NEEDS_APPROVAL, "x", 1002, 4999)
    reply = reply_for(db, 1, result)
    assert "Order 101: 49.99 on 2 November 2026 at 10:15 UTC" in reply
    assert "refund of 49.99 for order 101 is waiting for approval" in reply
    assert "No money has been refunded yet." in reply


def test_refunded_reply_states_the_amount(db: sqlite3.Connection) -> None:
    reply = reply_for(db, 1, RunResult(Outcome.REFUNDED, "x", 1002, 4999))
    assert "We have refunded 49.99 for order 101." in reply


def test_refusal_explains_the_separate_orders(db: sqlite3.Connection) -> None:
    reply = reply_for(db, 2, RunResult(Outcome.REFUSED, "x"))
    assert "Order 201: 25.00 on 4 November 2026 at 18:02 UTC" in reply
    assert "Order 202: 25.00 on 4 November 2026 at 18:06 UTC" in reply
    assert "Each of these orders was charged once" in reply
    assert "101" not in reply  # another customer's order


def test_a_refusal_the_records_contradict_is_not_sent(
    db: sqlite3.Connection,
) -> None:
    reply = reply_for(db, 1, RunResult(Outcome.REFUSED, "x"))
    assert "charged once" not in reply
    assert HANDOVER in reply


@pytest.mark.parametrize("outcome", [Outcome.ESCALATED, Outcome.FAILED])
def test_unfinished_runs_hand_over(db: sqlite3.Connection, outcome: Outcome) -> None:
    assert HANDOVER in reply_for(db, 1, RunResult(outcome, "x"))


def test_earlier_refunds_are_mentioned(db: sqlite3.Connection) -> None:
    db.execute(
        "INSERT INTO refunds (charge_id, amount_cents, idempotency_key, created_at)"
        " VALUES (2001, 5, 'a', '2026-11-05T09:00:00Z')"
    )
    reply = reply_for(db, 2, RunResult(Outcome.REFUSED, "x"))
    assert "0.05 already refunded" in reply
