import json
import sqlite3
from collections.abc import Iterator

import pytest
from test_loop import APPROVAL, REFUSAL, FakeClient, finishes, wants

from agent.loop import run_agent
from agent.outcomes import Outcome, RunResult
from agent.store import finish_run, load_run, save_state, start_run
from shop.db import connect, create_tables
from shop.seed import seed
from shop.tools import ReadTools


@pytest.fixture
def db(tmp_path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "shop.db")
    create_tables(conn)
    seed(conn)
    yield conn
    conn.close()


def run_saving(db: sqlite3.Connection, client: FakeClient) -> str:
    run_id = start_run(db, 1)
    run_agent(
        client,
        "a-model",
        ReadTools(db, 1),
        save=lambda state: save_state(db, run_id, state),
    )
    return run_id


def test_a_new_run_is_saved_as_running(db: sqlite3.Connection) -> None:
    run = load_run(db, start_run(db, 1))
    assert (run["ticket_id"], run["status"], run["steps"]) == (1, "running", 0)


def test_every_step_is_saved_as_it_happens(db: sqlite3.Connection) -> None:
    saved = []
    client = FakeClient(wants("get_charges"), finishes(**REFUSAL))
    run_agent(
        client,
        "a-model",
        ReadTools(db, 1),
        save=lambda s: saved.append((s.steps, s.tokens, len(s.messages))),
    )
    # before the first call, after the tool result, and after finish, which is
    # left out of the conversation because nothing replies to it
    assert saved == [(0, 0, 2), (1, 100, 4), (2, 200, 4)]


def test_a_run_killed_part_way_keeps_what_it_did(
    db: sqlite3.Connection, tmp_path
) -> None:
    class Killed(FakeClient):
        def create(self, **request):
            if self.requests:
                raise KeyboardInterrupt
            return super().create(**request)

    run_id = start_run(db, 1)
    with pytest.raises(KeyboardInterrupt):
        run_agent(
            Killed(wants("get_charges")),
            "a-model",
            ReadTools(db, 1),
            save=lambda state: save_state(db, run_id, state),
        )

    other = connect(tmp_path / "shop.db")  # what a new process would see
    run = load_run(other, run_id)
    other.close()
    assert (run["status"], run["steps"], run["tokens"]) == ("running", 1, 100)
    messages = json.loads(run["messages"])
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool"]


def test_the_result_is_saved(db: sqlite3.Connection) -> None:
    run_id = run_saving(db, FakeClient(finishes(**APPROVAL)))
    result = RunResult(Outcome.NEEDS_APPROVAL, "Charged twice.", 1001, 4999, "Hi")
    finish_run(db, run_id, result)
    run = load_run(db, run_id)
    assert (run["status"], run["charge_id"], run["amount_cents"], run["reply"]) == (
        "needs_approval",
        1001,
        4999,
        "Hi",
    )


def test_a_finished_run_cannot_be_changed(db: sqlite3.Connection) -> None:
    run_id = run_saving(db, FakeClient(finishes(**REFUSAL)))
    finish_run(db, run_id, RunResult(Outcome.REFUSED, "No."))
    with pytest.raises(ValueError, match="not running"):
        finish_run(db, run_id, RunResult(Outcome.ESCALATED, "Later."))
    with pytest.raises(ValueError, match="not running"):
        run_agent(
            FakeClient(finishes(**REFUSAL)),
            "a-model",
            ReadTools(db, 1),
            save=lambda state: save_state(db, run_id, state),
        )
    assert load_run(db, run_id)["status"] == "refused"


def test_unknown_run(db: sqlite3.Connection) -> None:
    with pytest.raises(LookupError):
        load_run(db, "nope")
