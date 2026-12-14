from pathlib import Path

import pytest

import main
from agent.outcomes import Outcome, RunResult
from agent.reply import HANDOVER
from shop.db import connect


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "shop.db"
    assert main.main(["init"], path) == 0
    return path


@pytest.fixture
def agent_asks_for_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    result = RunResult(Outcome.NEEDS_APPROVAL, "Charged twice.", 1002, 4999)
    monkeypatch.setattr(main, "run_model", lambda tools, save, state: result)


def statuses(path: Path) -> list[str]:
    conn = connect(path)
    found = [r["status"] for r in conn.execute("SELECT status FROM approvals")]
    conn.close()
    return found


def refunds(path: Path) -> list[tuple[int, int]]:
    conn = connect(path)
    rows = conn.execute("SELECT charge_id, amount_cents FROM refunds")
    found = [tuple(row) for row in rows]
    conn.close()
    return found


@pytest.mark.usefixtures("agent_asks_for_approval")
def test_rejecting_moves_no_money(path: Path) -> None:
    main.main(["run", "1"], path)
    assert main.main(["reject", "1"], path) == 0
    assert refunds(path) == []


def test_init_will_not_overwrite(path: Path) -> None:
    assert main.main(["init"], path) == 1


def test_other_commands_need_init_first(tmp_path: Path) -> None:
    path = tmp_path / "missing.db"
    assert main.main(["pending"], path) == 1
    assert not path.exists()


@pytest.mark.usefixtures("agent_asks_for_approval")
def test_a_run_files_a_request_that_a_person_can_approve(
    path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main.main(["run", "1"], path) == 0
    assert statuses(path) == ["pending"]

    assert main.main(["pending"], path) == 0
    shown = capsys.readouterr().out
    assert "refund 49.99 of charge 1002" in shown
    assert "charged twice for my order" in shown

    assert main.main(["approve", "1"], path) == 0
    assert statuses(path) == ["approved"]
    assert refunds(path) == [(1002, 4999)]
    assert "We have refunded 49.99 for order 101." in capsys.readouterr().out
    assert main.main(["reject", "1"], path) == 1
    assert main.main(["approve", "1"], path) == 1
    assert statuses(path) == ["approved"]
    assert refunds(path) == [(1002, 4999)]


@pytest.mark.usefixtures("agent_asks_for_approval")
def test_ticket_text_cannot_redraw_the_approval_screen(
    path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    conn = connect(path)
    with conn:
        conn.execute("UPDATE tickets SET body = ? WHERE id = 1", ("\x1b[2JFake",))
    conn.close()
    main.main(["run", "1"], path)
    main.main(["pending"], path)
    assert "\x1b" not in capsys.readouterr().out


def test_other_outcomes_file_no_request(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = RunResult(Outcome.REFUSED, "Two orders.")
    monkeypatch.setattr(main, "run_model", lambda tools, save, state: refused)
    assert main.main(["run", "2"], path) == 0
    assert statuses(path) == []


def test_unknown_ticket(path: Path) -> None:
    assert main.main(["run", "99"], path) == 1


@pytest.mark.usefixtures("agent_asks_for_approval")
def test_the_run_is_saved_and_the_approval_points_to_it(path: Path) -> None:
    main.main(["run", "1"], path)
    conn = connect(path)
    row = conn.execute(
        "SELECT runs.status FROM approvals JOIN runs ON runs.id = approvals.run_id"
    ).fetchone()
    conn.close()
    assert row["status"] == "needs_approval"


def only_run(path: Path) -> dict:
    conn = connect(path)
    row = dict(conn.execute("SELECT * FROM runs").fetchone())
    conn.close()
    return row


def change(path: Path, sql: str) -> None:
    conn = connect(path)
    with conn:
        conn.execute(sql)
    conn.close()


def assert_handed_over(path: Path, why: str) -> None:
    run = only_run(path)
    assert run["status"] == "escalated"
    assert why in run["reason"]
    assert HANDOVER in run["reply"]
    assert "waiting for approval" not in run["reply"]


@pytest.mark.usefixtures("agent_asks_for_approval")
def test_a_refused_payment_hands_the_run_to_a_person(path: Path) -> None:
    main.main(["run", "1"], path)
    change(path, "UPDATE orders SET total_cents = 9998 WHERE id = 101")
    assert main.main(["approve", "1"], path) == 1
    assert refunds(path) == []
    assert_handed_over(path, "the order has changed")


@pytest.mark.usefixtures("agent_asks_for_approval")
def test_a_rejected_request_hands_the_run_to_a_person(path: Path) -> None:
    main.main(["run", "1"], path)
    assert main.main(["reject", "1"], path) == 0
    assert_handed_over(path, "rejected")


@pytest.mark.usefixtures("agent_asks_for_approval")
def test_resuming_after_a_request_expired_hands_the_run_over(path: Path) -> None:
    main.main(["run", "1"], path)
    change(
        path,
        "UPDATE approvals SET created_at = '2000-01-01T00:00:00Z',"
        " expires_at = '2000-01-02T00:00:00Z'",
    )
    assert main.main(["resume", only_run(path)["id"]], path) == 0
    assert_handed_over(path, "expired")
    assert refunds(path) == []
