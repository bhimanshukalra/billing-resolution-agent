import json
import sqlite3
from collections.abc import Iterator

import pytest
from test_loop import APPROVAL, REFUSAL, FakeClient, failing, finishes, wants

from agent.loop import run_agent
from agent.outcomes import Outcome
from agent.pick_tool import DESCRIPTIONS
from evals.baseline import run_baseline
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


def records(messages: list[dict]) -> set[str]:
    return {m["content"] for m in messages if m["role"] == "tool"}


@pytest.mark.parametrize("ticket_id", [1, 4, 7])
def test_it_is_given_exactly_what_the_agent_can_read(
    db: sqlite3.Connection, ticket_id: int
) -> None:
    """An agent that reads everything must see the same, no more and no less."""
    finish = finishes(outcome="escalated", reason="Why.")
    agent = FakeClient(*[wants(name) for name in DESCRIPTIONS], finish)
    run_agent(agent, "a-model", ReadTools(db, ticket_id))
    baseline = FakeClient(finish)
    run_baseline(baseline, "a-model", ReadTools(db, ticket_id))

    seen_by_agent, seen_by_baseline = agent.requests[-1], baseline.requests[0]
    assert seen_by_baseline[:2] == seen_by_agent[:2]  # instructions and ticket
    assert records(seen_by_baseline) == records(seen_by_agent)


def test_it_reads_in_a_fixed_order_and_can_only_finish(
    db: sqlite3.Connection,
) -> None:
    client = FakeClient(finishes(**REFUSAL))
    run_baseline(client, "a-model", ReadTools(db, 2))

    assert len(client.requests) == 1
    offered = [tool["function"]["name"] for tool in client.options[0]["tools"]]
    assert offered == ["finish"]
    asked = client.requests[0][2]
    assert [c["function"]["name"] for c in asked["tool_calls"]] == list(DESCRIPTIONS)


def test_it_cannot_ask_for_another_read(db: sqlite3.Connection) -> None:
    client = FakeClient(wants("get_charges"), finishes(**REFUSAL))
    run_baseline(client, "a-model", ReadTools(db, 2))
    assert json.loads(client.requests[1][-1]["content"]) == {"error": "no such tool"}


def test_it_is_checked_by_the_same_code_as_the_agent(
    db: sqlite3.Connection,
) -> None:
    client = FakeClient(
        finishes(**(APPROVAL | {"charge_id": 4001, "amount_cents": 12000})),
        finishes(complaint="never_arrived", outcome="refused", reason="No."),
    )
    result = run_baseline(client, "a-model", ReadTools(db, 4))
    assert "policy does not allow" in client.requests[1][-1]["content"]
    assert result.outcome == Outcome.ESCALATED  # no parcel is still on its way


def test_a_record_that_cannot_be_read_hands_over(db: sqlite3.Connection) -> None:
    client = FakeClient()
    result = run_baseline(client, "a-model", failing(ReadTools(db, 1), 2))
    assert result.outcome == Outcome.ESCALATED
    assert client.requests == []
