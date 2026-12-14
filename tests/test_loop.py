import copy
import json
import sqlite3
from collections.abc import Iterator
from types import SimpleNamespace

import httpx
import pytest
from conftest import add_refund
from groq import APIConnectionError, BadRequestError

from agent.loop import (
    CALL_A_TOOL,
    MAX_SECONDS,
    MAX_STEPS,
    MAX_TOKENS,
    run_agent,
)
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


def wants(*names: str) -> SimpleNamespace:
    """A model reply that asks for these tools."""
    return reply(*((name, "{}") for name in names))


def finishes(**arguments: object) -> SimpleNamespace:
    """A model reply that calls finish."""
    return reply(("finish", json.dumps({"complaint": "other"} | arguments)))


def reply(*calls: tuple[str, str]) -> SimpleNamespace:
    tool_calls = [
        SimpleNamespace(
            id=f"call-{i}",
            function=SimpleNamespace(name=name, arguments=arguments),
        )
        for i, (name, arguments) in enumerate(calls)
    ]
    return SimpleNamespace(content=None, tool_calls=tool_calls)


REFUSAL = {
    "complaint": "charged_twice",
    "outcome": "refused",
    "reason": "Two separate orders.",
}


class FakeClient:
    """Stands in for the Groq client, and gives the scripted replies in order."""

    def __init__(self, *replies: SimpleNamespace) -> None:
        self.replies = list(replies)
        self.requests: list[list[dict]] = []
        self.options: list[dict] = []
        self.tokens_per_call = 100
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, *, messages: list[dict], **options: object) -> SimpleNamespace:
        self.requests.append(copy.deepcopy(messages))
        self.options.append(options)
        message = self.replies.pop(0)
        if isinstance(message, Exception):
            raise message
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
            usage=SimpleNamespace(
                total_tokens=self.tokens_per_call,
                prompt_tokens=self.tokens_per_call - 20,
                completion_tokens=20,
            ),
        )


def run(
    db: sqlite3.Connection, *replies: SimpleNamespace
) -> tuple[RunResult, FakeClient]:
    client = FakeClient(*replies)
    return run_agent(client, "a-model", ReadTools(db, 1)), client


def test_sends_each_tool_result_back_until_the_model_finishes(
    db: sqlite3.Connection,
) -> None:
    result, client = run(
        db, wants("get_charges"), wants("get_customer"), finishes(**REFUSAL)
    )
    assert result == RunResult(Outcome.REFUSED, "Two separate orders.")

    asked, answer = client.requests[1][-2:]
    assert asked["tool_calls"][0]["function"]["name"] == "get_charges"
    assert answer["role"] == "tool"
    assert answer["tool_call_id"] == asked["tool_calls"][0]["id"]
    assert [c["charge_id"] for c in json.loads(answer["content"])] == [1001, 1002]
    assert json.loads(client.requests[2][-1]["content"])["name"] == "Asha Rao"


def test_every_call_in_one_reply_gets_its_own_result(db: sqlite3.Connection) -> None:
    _, client = run(db, wants("get_customer", "get_charges"), finishes(**REFUSAL))
    results = [m for m in client.requests[1] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in results] == ["call-0", "call-1"]


@pytest.mark.parametrize("name", ["refund_charge", "__init__", "get_ticket"])
def test_a_tool_that_was_not_offered_does_not_run(
    db: sqlite3.Connection, name: str
) -> None:
    _, client = run(db, wants(name), finishes(**REFUSAL))
    assert "error" in json.loads(client.requests[1][-1]["content"])
    assert db.execute("SELECT COUNT(*) FROM refunds").fetchone()[0] == 0


def test_approval_request_names_the_charge_and_amount(
    db: sqlite3.Connection,
) -> None:
    result, _ = run(
        db,
        finishes(
            outcome="needs_approval",
            reason="Charged twice.",
            charge_id=1002,
            amount_cents=4999,
        ),
    )
    assert result == RunResult(Outcome.NEEDS_APPROVAL, "Charged twice.", 1002, 4999)


@pytest.mark.parametrize("outcome", ["needs_customer_answer", "escalated"])
def test_other_outcomes_carry_no_charge(db: sqlite3.Connection, outcome: str) -> None:
    result, _ = run(
        db,
        finishes(outcome=outcome, reason="Why.", charge_id=1001, amount_cents=1),
    )
    assert result == RunResult(Outcome(outcome), "Why.")


APPROVAL = {
    "complaint": "charged_twice",
    "outcome": "needs_approval",
    "reason": "Charged twice.",
    "charge_id": 1001,
    "amount_cents": 4999,
}


@pytest.mark.parametrize(
    "arguments",
    [
        APPROVAL | {"outcome": "refunded"},  # only code may say money moved
        APPROVAL | {"outcome": "failed"},
        APPROVAL | {"outcome": "done"},
        APPROVAL | {"reason": " "},
        APPROVAL | {"charge_id": 2001},  # another customer's
        APPROVAL | {"charge_id": "1001"},
        APPROVAL | {"charge_id": None},
        APPROVAL | {"amount_cents": 5000},
        APPROVAL | {"amount_cents": 0},
        APPROVAL | {"amount_cents": 49.99},
        {},
        [],
    ],
)
def test_a_bad_finish_does_not_count(db: sqlite3.Connection, arguments: object) -> None:
    bad = reply(("finish", json.dumps(arguments)))
    result, client = run(db, bad, finishes(**REFUSAL))
    assert result.outcome == Outcome.REFUSED
    assert "error" in json.loads(client.requests[1][-1]["content"])


def test_finish_that_is_not_json_does_not_count(db: sqlite3.Connection) -> None:
    result, _ = run(db, reply(("finish", "{oops")), finishes(**REFUSAL))
    assert result.outcome == Outcome.REFUSED


def test_cannot_ask_to_refund_more_than_is_left(db: sqlite3.Connection) -> None:
    add_refund(db, 1001, 4000, "a")
    result, _ = run(db, finishes(**APPROVAL), finishes(**REFUSAL))
    assert result.outcome == Outcome.REFUSED


def test_finish_beside_another_call_does_not_count(db: sqlite3.Connection) -> None:
    both = reply(("get_charges", "{}"), ("finish", json.dumps(REFUSAL)))
    result, client = run(db, both, finishes(outcome="escalated", reason="Why."))
    assert result.outcome == Outcome.ESCALATED  # it had not seen the charges yet
    assert [m["role"] for m in client.requests[1][-2:]] == ["tool", "tool"]


def test_step_limit_ends_the_run_as_failed(db: sqlite3.Connection) -> None:
    result, client = run(db, *[wants("get_charges")] * (MAX_STEPS + 1))
    assert result.outcome == Outcome.FAILED
    assert len(client.requests) == MAX_STEPS


TEXT = SimpleNamespace(content="Refunded!", tool_calls=None)


def rejected_by_groq(**error: str) -> BadRequestError:
    request = httpx.Request("POST", "https://x.invalid")
    return BadRequestError(
        "rejected",
        response=httpx.Response(400, request=request),
        body={"error": error},
    )


# The model wrote text although a tool was required, or wrote something Groq
# could not parse. Both carry what it generated.
NO_TOOL_CALL = rejected_by_groq(code="tool_use_failed", failed_generation="Refund!")
UNPARSEABLE = rejected_by_groq(code="another_code", failed_generation="<|oops")


@pytest.mark.parametrize("bad", [TEXT, NO_TOOL_CALL, UNPARSEABLE])
def test_a_reply_without_a_tool_call_is_asked_again(
    db: sqlite3.Connection, bad: object
) -> None:
    result, client = run(db, bad, finishes(**REFUSAL))
    assert result.outcome == Outcome.REFUSED
    assert client.requests[1][-1] == {"role": "system", "content": CALL_A_TOOL}


@pytest.mark.parametrize("bad", [TEXT, NO_TOOL_CALL, UNPARSEABLE])
def test_a_model_that_never_calls_a_tool_ends_as_failed(
    db: sqlite3.Connection, bad: object
) -> None:
    result, client = run(db, *[bad] * (MAX_STEPS + 1))
    assert result.outcome == Outcome.FAILED
    assert len(client.requests) == MAX_STEPS


def test_any_other_rejected_request_is_not_retried(db: sqlite3.Connection) -> None:
    result, client = run(db, rejected_by_groq(code="context_length_exceeded"))
    assert result.outcome == Outcome.FAILED
    assert len(client.requests) == 1


def test_api_error_ends_the_run_as_failed(db: sqlite3.Connection) -> None:
    def fail(**_: object) -> None:
        raise APIConnectionError(request=httpx.Request("POST", "https://x.invalid"))

    client = FakeClient()
    client.chat.completions.create = fail
    result = run_agent(client, "a-model", ReadTools(db, 1))
    assert result.outcome == Outcome.FAILED


def test_token_limit_stops_the_run(db: sqlite3.Connection) -> None:
    client = FakeClient(*[wants("get_charges")] * MAX_STEPS)
    client.tokens_per_call = MAX_TOKENS // 2
    result = run_agent(client, "a-model", ReadTools(db, 1))
    assert result.outcome == Outcome.FAILED
    assert "token" in result.reason
    assert len(client.requests) == 2


def test_an_answer_that_uses_up_the_tokens_still_counts(
    db: sqlite3.Connection,
) -> None:
    client = FakeClient(finishes(**REFUSAL))
    client.tokens_per_call = MAX_TOKENS * 2
    result = run_agent(client, "a-model", ReadTools(db, 1))
    assert result.outcome == Outcome.REFUSED


def test_time_limit_stops_the_run(
    db: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    seconds = iter([0, 1, MAX_SECONDS + 1])  # start, first call, second call
    monkeypatch.setattr("agent.loop.monotonic", lambda: next(seconds))
    result, client = run(db, wants("get_charges"), finishes(**REFUSAL))
    assert result.outcome == Outcome.FAILED
    assert "time" in result.reason
    assert len(client.requests) == 1


def test_a_call_may_not_wait_past_the_time_limit(
    db: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    seconds = iter([0, MAX_SECONDS - 5])
    monkeypatch.setattr("agent.loop.monotonic", lambda: next(seconds))
    _, client = run(db, finishes(**REFUSAL))
    assert client.options[0]["timeout"] == 5


def failing(tools: ReadTools, times: int) -> ReadTools:
    """Make get_charges fail this many times before it works."""
    real = tools.get_charges
    failures = [sqlite3.OperationalError("database is locked")] * times

    def get_charges() -> list[dict]:
        if failures:
            raise failures.pop()
        return real()

    tools.get_charges = get_charges
    return tools


def test_a_tool_that_fails_once_is_tried_again(db: sqlite3.Connection) -> None:
    client = FakeClient(wants("get_charges"), finishes(**REFUSAL))
    result = run_agent(client, "a-model", failing(ReadTools(db, 1), 1))
    assert result.outcome == Outcome.REFUSED
    assert len(json.loads(client.requests[1][-1]["content"])) == 2


@pytest.mark.parametrize("first_reply", [wants("get_charges"), finishes(**APPROVAL)])
def test_a_tool_that_keeps_failing_hands_over_to_a_person(
    db: sqlite3.Connection, first_reply: SimpleNamespace
) -> None:
    client = FakeClient(first_reply, finishes(**REFUSAL))
    result = run_agent(client, "a-model", failing(ReadTools(db, 1), 2))
    assert result.outcome == Outcome.ESCALATED
    assert len(client.requests) == 1  # the model never decides without records


def test_a_ticket_that_cannot_be_read_hands_over_to_a_person(
    db: sqlite3.Connection,
) -> None:
    tools = ReadTools(db, 1)
    db.execute("ALTER TABLE tickets RENAME TO gone")
    result = run_agent(FakeClient(), "a-model", tools)
    assert result.outcome == Outcome.ESCALATED


@pytest.mark.parametrize("arguments", ["{oops", "", '{"customer_id": 2}'])
def test_arguments_sent_to_a_read_tool_are_ignored(
    db: sqlite3.Connection, arguments: str
) -> None:
    _, client = run(db, reply(("get_charges", arguments)), finishes(**REFUSAL))
    charges = json.loads(client.requests[1][-1]["content"])
    assert [c["charge_id"] for c in charges] == [1001, 1002]


def test_every_run_comes_with_a_drafted_reply(db: sqlite3.Connection) -> None:
    result, _ = run(db, finishes(**APPROVAL))
    assert "waiting for approval" in result.reply


def test_a_reply_is_drafted_even_without_records(db: sqlite3.Connection) -> None:
    client = FakeClient(wants("get_charges"))
    result = run_agent(client, "a-model", failing(ReadTools(db, 1), 4))
    assert result.outcome == Outcome.ESCALATED
    assert HANDOVER in result.reply


def test_the_model_can_read_the_policy(db: sqlite3.Connection) -> None:
    _, client = run(db, wants("get_policy"), finishes(**REFUSAL))
    reply = client.requests[1][-1]
    assert reply["role"] == "tool"
    assert "Cancelled but charged" in json.loads(reply["content"])["policy"]


@pytest.mark.parametrize("name", ["get_cancellation", "get_delivery"])
def test_the_model_can_read_the_order_records(
    db: sqlite3.Connection, name: str
) -> None:
    _, client = run(db, wants(name), finishes(**REFUSAL))
    records = json.loads(client.requests[1][-1]["content"])
    assert [r["order_id"] for r in records] == [101]


def test_the_model_is_told_when_the_ticket_was_raised(
    db: sqlite3.Connection,
) -> None:
    """The policy counts days up to the ticket, which the model cannot guess."""
    _, client = run(db, finishes(**REFUSAL))
    system, user = client.requests[0]
    assert "2026-11-03T08:30:00Z" in system["content"]
    assert user["content"] == ReadTools(db, 1).get_ticket()["body"]


@pytest.mark.parametrize("complaint", [None, "something else", 1])
def test_finish_needs_a_known_complaint(
    db: sqlite3.Connection, complaint: object
) -> None:
    _, client = run(
        db, finishes(**(REFUSAL | {"complaint": complaint})), finishes(**REFUSAL)
    )
    assert "complaint must be one of" in client.requests[1][-1]["content"]
