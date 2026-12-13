import copy
import json
import sqlite3
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from agent.loop import MAX_STEPS, StepLimitReached, run_agent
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


def wants(*names: str) -> SimpleNamespace:
    """A model reply that asks for these tools."""
    calls = [
        SimpleNamespace(
            id=f"call-{i}", function=SimpleNamespace(name=name, arguments="{}")
        )
        for i, name in enumerate(names)
    ]
    return SimpleNamespace(content=None, tool_calls=calls)


def says(text: str) -> SimpleNamespace:
    """A model reply that ends the run."""
    return SimpleNamespace(content=text, tool_calls=None)


class FakeClient:
    """Stands in for the Groq client, and gives the scripted replies in order."""

    def __init__(self, *replies: SimpleNamespace) -> None:
        self.replies = list(replies)
        self.requests: list[list[dict]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, *, messages: list[dict], **_: object) -> SimpleNamespace:
        self.requests.append(copy.deepcopy(messages))
        message = self.replies.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def test_sends_each_tool_result_back_until_the_model_answers(
    db: sqlite3.Connection,
) -> None:
    client = FakeClient(wants("get_charges"), wants("get_customer"), says("Done."))
    assert run_agent(client, "a-model", ReadTools(db, 1)) == "Done."

    asked, result = client.requests[1][-2:]
    assert asked["tool_calls"][0]["function"]["name"] == "get_charges"
    assert result["role"] == "tool"
    assert result["tool_call_id"] == asked["tool_calls"][0]["id"]
    assert [c["charge_id"] for c in json.loads(result["content"])] == [1001, 1002]
    assert json.loads(client.requests[2][-1]["content"])["name"] == "Asha Rao"


def test_every_call_in_one_reply_gets_its_own_result(db: sqlite3.Connection) -> None:
    client = FakeClient(wants("get_customer", "get_charges"), says("Done."))
    run_agent(client, "a-model", ReadTools(db, 1))
    results = [m for m in client.requests[1] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in results] == ["call-0", "call-1"]


@pytest.mark.parametrize("name", ["refund_charge", "__init__", "get_ticket"])
def test_a_tool_that_was_not_offered_does_not_run(
    db: sqlite3.Connection, name: str
) -> None:
    client = FakeClient(wants(name), says("Done."))
    run_agent(client, "a-model", ReadTools(db, 1))
    assert "error" in json.loads(client.requests[1][-1]["content"])
    assert db.execute("SELECT COUNT(*) FROM refunds").fetchone()[0] == 0


def test_stops_a_model_that_never_answers(db: sqlite3.Connection) -> None:
    client = FakeClient(*[wants("get_charges")] * (MAX_STEPS + 1))
    with pytest.raises(StepLimitReached):
        run_agent(client, "a-model", ReadTools(db, 1))
    assert len(client.requests) == MAX_STEPS
