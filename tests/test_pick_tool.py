import json
import sqlite3
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from agent.pick_tool import NoValidTool, pick_tool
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


class FakeClient:
    """Stands in for the Groq client, and replies with the tools it was given."""

    def __init__(self, *names: str) -> None:
        self.calls = [
            SimpleNamespace(function=SimpleNamespace(name=name, arguments="{}"))
            for name in names
        ]
        self.request: dict = {}
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **request: object) -> SimpleNamespace:
        self.request = request
        message = SimpleNamespace(tool_calls=self.calls or None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.mark.parametrize(
    "name",
    [
        "get_customer",
        "get_charges",
        "get_policy",
        "get_cancellation",
        "get_delivery",
    ],
)
def test_returns_the_tool_the_model_chose(db: sqlite3.Connection, name: str) -> None:
    assert pick_tool(FakeClient(name), "a-model", ReadTools(db, 1)) == name


@pytest.mark.parametrize(
    "names",
    [
        ("refund_charge",),
        ("__init__",),
        ("get_ticket",),
        (),
        ("get_charges", "get_customer"),
    ],
)
def test_anything_but_one_offered_tool_is_rejected(
    db: sqlite3.Connection, names: tuple[str, ...]
) -> None:
    with pytest.raises(NoValidTool):
        pick_tool(FakeClient(*names), "a-model", ReadTools(db, 1))


def test_model_sees_only_this_ticket_and_the_read_tools(
    db: sqlite3.Connection,
) -> None:
    client = FakeClient("get_charges")
    pick_tool(client, "a-model", ReadTools(db, 1))

    offered = [tool["function"]["name"] for tool in client.request["tools"]]
    assert offered == [
        "get_customer",
        "get_charges",
        "get_policy",
        "get_cancellation",
        "get_delivery",
    ]
    sent = json.dumps(client.request["messages"])
    assert "charged twice for my order" in sent
    assert "same evening" not in sent  # the other customer's ticket
