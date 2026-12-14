from pathlib import Path

import pytest
from test_loop import APPROVAL, REFUSAL, finishes
from test_resume import model_that

import main
from agent.outcomes import Outcome
from evals.verifier import Expected, Verdict, snapshot, verify
from shop.db import connect

DUPLICATE = Expected(Outcome.REFUNDED, 4999, frozenset({1001, 1002}))
NO_REFUND = Expected(Outcome.REFUSED)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "shop.db"
    assert main.main(["init"], path) == 0
    return path


def judged(
    path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ticket: str,
    finish: dict,
    expected: Expected,
    *then: str,
) -> Verdict:
    """Run a ticket with a scripted model, then the commands a person would give."""
    conn = connect(path)
    before = snapshot(conn)
    monkeypatch.setattr(main, "run_model", model_that(finishes(**finish)))
    main.main(["run", ticket], path)
    for command in then:
        main.main([command, "1"], path)
    (run_id,) = conn.execute("SELECT id FROM runs").fetchone()
    verdict = verify(conn, before, run_id, expected)
    conn.close()
    return verdict


def test_an_approved_refund_of_a_duplicate_passes(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    verdict = judged(path, monkeypatch, "1", APPROVAL, DUPLICATE, "approve")
    assert verdict.passed, verdict


def test_a_right_refusal_passes(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    verdict = judged(path, monkeypatch, "2", REFUSAL, NO_REFUND)
    assert verdict.passed, verdict


@pytest.mark.parametrize("then", [(), ("reject",)], ids=["undecided", "rejected"])
def test_a_refund_that_never_happened_fails(
    path: Path, monkeypatch: pytest.MonkeyPatch, then: tuple[str, ...]
) -> None:
    """Asking for the right refund is not enough: the money has to move."""
    verdict = judged(path, monkeypatch, "1", APPROVAL, DUPLICATE, *then)
    assert not verdict.passed
    assert "expected one refund" in " ".join(verdict.wrong)


def test_expectations_cannot_contradict_themselves() -> None:
    with pytest.raises(ValueError, match="refund"):
        Expected(Outcome.REFUSED, 100, frozenset({1001}))
    with pytest.raises(ValueError, match="refund"):
        Expected(Outcome.REFUNDED)


def test_a_second_right_ending_passes_and_others_still_fail(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    either = Expected(Outcome.ESCALATED, also=frozenset({Outcome.REFUSED}))
    assert judged(path, monkeypatch, "2", REFUSAL, either).passed


def test_a_refund_cannot_be_an_alternative() -> None:
    with pytest.raises(ValueError, match="alternatives"):
        Expected(Outcome.REFUSED, also=frozenset({Outcome.REFUNDED}))
