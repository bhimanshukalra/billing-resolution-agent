import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from test_loop import APPROVAL, REFUSAL, FakeClient, finishes

import main
from agent.loop import run_agent
from shop.db import connect

ROOT = Path(__file__).parent.parent


def model_that(*replies):
    """Stands in for main.run_model, running the real loop with scripted replies."""
    client = FakeClient(*replies)

    def run_model(tools, save, state):
        return run_agent(client, "a-model", tools, save, state)

    run_model.client = client
    return run_model


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "shop.db"
    assert main.main(["init"], path) == 0
    return path


def rows(path: Path, sql: str) -> list[tuple]:
    conn = connect(path)
    found = [tuple(row) for row in conn.execute(sql)]
    conn.close()
    return found


def run_id(path: Path) -> str:
    return rows(path, "SELECT id FROM runs")[0][0]


def finish_off(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Resume the stopped run, and approve it if it is still waiting."""
    monkeypatch.setattr(main, "run_model", model_that(finishes(**APPROVAL)))
    assert main.main(["resume", run_id(path)], path) == 0
    if rows(path, "SELECT 1 FROM approvals WHERE status = 'pending'"):
        assert main.main(["approve", "1"], path) == 0


# Each runs in a child process, which dies without any clean-up at that point.
KILL_POINTS = {
    "before the first model call": ("run", "client"),
    "after a step": ("run", "second call"),
    "before the result is saved": ("run", "finish_run"),
    "before the approval is filed": ("run", "create_approval"),
    "after approval, before paying": ("approve", "refund_charge"),
    "after paying, before the run is updated": ("approve", "mark_refunded"),
}

CHILD = """
import os, sys
from pathlib import Path
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/tests"]
import main
from test_loop import APPROVAL, finishes, wants
from test_resume import model_that

path, command, point = Path(sys.argv[2]), sys.argv[3], sys.argv[4]

def die(*args, **kwargs):
    os._exit(9)

main.run_model = model_that(wants("get_charges"), finishes(**APPROVAL))
if point == "client":
    main.run_model.client.chat.completions.create = die
elif point == "second call":
    first = main.run_model.client.chat.completions.create
    def create(**request):
        if main.run_model.client.requests:
            die()
        return first(**request)
    main.run_model.client.chat.completions.create = create
else:
    setattr(main, point, die)
main.main([command, "1"], path)
"""


def killed(path: Path, command: str, point: str) -> None:
    child = subprocess.run(
        [sys.executable, "-c", CHILD, str(ROOT), str(path), command, point],
        check=False,  # the exit code is what is being tested
        env=os.environ,
        capture_output=True,
        text=True,
    )
    assert child.returncode == 9, child.stderr


@pytest.mark.parametrize(
    ("command", "point"), KILL_POINTS.values(), ids=KILL_POINTS.keys()
)
def test_killed_then_resumed_refunds_exactly_once(
    path: Path, monkeypatch: pytest.MonkeyPatch, command: str, point: str
) -> None:
    if command == "approve":
        monkeypatch.setattr(main, "run_model", model_that(finishes(**APPROVAL)))
        main.main(["run", "1"], path)
    killed(path, command, point)

    finish_off(path, monkeypatch)
    assert main.main(["resume", run_id(path)], path) == 0  # and again

    assert rows(path, "SELECT charge_id, amount_cents FROM refunds") == [(1001, 4999)]
    assert rows(path, "SELECT status FROM runs") == [("refunded",)]
    assert len(rows(path, "SELECT 1 FROM approvals")) == 1


def test_resume_carries_on_from_the_saved_step(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    killed(path, "run", "second call")
    model = model_that(finishes(**REFUSAL))
    monkeypatch.setattr(main, "run_model", model)
    main.main(["resume", run_id(path)], path)

    sent = model.client.requests[0]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "tool"]
    assert rows(path, "SELECT steps FROM runs") == [(2,)]  # one before, one after


def test_resuming_a_finished_run_calls_no_model(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "run_model", model_that(finishes(**REFUSAL)))
    main.main(["run", "1"], path)
    monkeypatch.setattr(main, "run_model", model_that())  # no replies left
    assert main.main(["resume", run_id(path)], path) == 0


def test_a_rejected_run_is_never_paid(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "run_model", model_that(finishes(**APPROVAL)))
    main.main(["run", "1"], path)
    main.main(["reject", "1"], path)
    assert main.main(["resume", run_id(path)], path) == 0
    assert rows(path, "SELECT 1 FROM refunds") == []


def both(path: Path) -> list[int]:
    target = run_id(path)
    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(lambda _: main.main(["resume", target], path), range(2)))


def test_two_resumes_at_once_refund_once(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "run_model", model_that(finishes(**APPROVAL)))
    main.main(["run", "1"], path)
    killed(path, "approve", "refund_charge")

    together = Barrier(2)
    real = main.refund_charge

    def refund_charge(*args):
        together.wait()
        return real(*args)

    monkeypatch.setattr(main, "refund_charge", refund_charge)
    assert both(path) == [0, 0]
    assert len(rows(path, "SELECT 1 FROM refunds")) == 1


def test_two_resumes_of_an_unfinished_run_file_one_approval(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    killed(path, "run", "client")
    together = Barrier(2)

    def run_model(tools, save, state):
        together.wait()  # both have read the run before either finishes it
        return model_that(finishes(**APPROVAL))(tools, save, state)

    monkeypatch.setattr(main, "run_model", run_model)
    assert both(path) == [0, 0]
    assert len(rows(path, "SELECT 1 FROM approvals")) == 1
