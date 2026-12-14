import json
import sqlite3
from pathlib import Path

import pytest
from test_loop import NO_TOOL_CALL, REFUSAL, FakeClient, failing, finishes, wants

import main
from agent.loop import run_agent
from agent.state import State
from agent.trace import cost_usd
from shop.db import connect, create_tables
from shop.seed import seed
from shop.tools import ReadTools

MODEL = "openai/gpt-oss-120b"


@pytest.fixture
def db():
    conn = connect(":memory:")
    create_tables(conn)
    seed(conn)
    yield conn
    conn.close()


def traced(db: sqlite3.Connection, client: FakeClient, tools=None) -> list[dict]:
    """The trace as it was last saved."""
    saved: list[dict] = []
    run_agent(
        client,
        MODEL,
        tools or ReadTools(db, 1),
        save=lambda state: saved.__setitem__(
            slice(None), json.loads(json.dumps(state.trace))
        ),
    )
    return saved


def test_cost_comes_from_the_list_price() -> None:
    assert cost_usd(MODEL, 1_000_000, 1_000_000) == pytest.approx(1.04)
    assert cost_usd("some-other-model", 1, 1) is None  # unknown, not free


def test_each_model_call_is_traced(db: sqlite3.Connection) -> None:
    first, second = traced(db, FakeClient(wants("get_charges"), finishes(**REFUSAL)))

    assert (first["step"], first["model"]) == (1, MODEL)
    assert (first["input_tokens"], first["output_tokens"]) == (80, 20)
    assert first["cost_usd"] == pytest.approx(cost_usd(MODEL, 80, 20))
    assert first["latency_ms"] >= 0
    assert first["error"] is None
    (call,) = first["calls"]
    assert (call["tool"], call["input"]) == ("get_charges", "{}")
    assert [c["charge_id"] for c in call["result"]] == [1001, 1002]

    assert second["step"] == 2
    assert second["calls"][0]["tool"] == "finish"
    assert json.loads(second["calls"][0]["input"]) == REFUSAL
    assert second["calls"][0]["result"] == {"accepted": "refused"}


def test_a_rejected_reply_is_traced(db: sqlite3.Connection) -> None:
    first, _ = traced(db, FakeClient(NO_TOOL_CALL, finishes(**REFUSAL)))
    assert first["calls"] == []
    assert "rejected" in first["error"]
    assert first["input_tokens"] is None  # Groq reports none, so none is made up


def test_a_failed_tool_is_traced(db: sqlite3.Connection) -> None:
    tools = failing(ReadTools(db, 1), 2)
    (only,) = traced(db, FakeClient(wants("get_charges")), tools)
    assert "failed twice" in only["error"]
    assert only["calls"][0]["result"] is None


def test_a_tool_failure_leaves_a_conversation_that_can_be_continued(
    db: sqlite3.Connection,
) -> None:
    saved: list[State] = []
    run_agent(
        FakeClient(wants("get_charges")),
        MODEL,
        failing(ReadTools(db, 1), 2),
        save=saved.append,
    )
    assert [m["role"] for m in saved[-1].messages] == ["system", "user"]


def test_the_trace_is_kept_across_a_resume_and_can_be_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "shop.db"
    main.main(["init"], path)
    capsys.readouterr()

    class Killed(FakeClient):
        def create(self, **request):
            if self.requests:
                raise KeyboardInterrupt
            return super().create(**request)

    def with_client(client):
        return lambda tools, save, state: run_agent(client, MODEL, tools, save, state)

    monkeypatch.setattr(main, "run_model", with_client(Killed(wants("get_charges"))))
    with pytest.raises(KeyboardInterrupt):
        main.main(["run", "2"], path)
    run_id = capsys.readouterr().out.split()[1]
    monkeypatch.setattr(main, "run_model", with_client(FakeClient(finishes(**REFUSAL))))
    main.main(["resume", run_id], path)
    capsys.readouterr()

    assert main.main(["trace", run_id], path) == 0
    shown = capsys.readouterr().out
    assert "Step 1" in shown and "Step 2" in shown
    assert "get_charges" in shown and "finish" in shown
    assert "Total: 2 model calls, 200 tokens" in shown
