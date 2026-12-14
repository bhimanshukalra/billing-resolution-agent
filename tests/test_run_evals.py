import json
from pathlib import Path

import httpx
import pytest
from groq import APIConnectionError, RateLimitError
from test_loop import FakeClient, finishes, wants

from agent.outcomes import Outcome
from evals.run import Unavailable, evaluate, load_results, play, report
from evals.scenarios import SCENARIOS, build

BY_NAME = {s.name: s for s in SCENARIOS}
each = pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.name)


def right_answer(scenario) -> object:
    conn, expected = build(scenario)
    conn.close()
    finish = {"complaint": scenario.complaint.value, "reason": "Why."}
    if expected.status != Outcome.REFUNDED:
        return finishes(outcome=expected.status.value, **finish)
    return finishes(
        outcome="needs_approval",
        charge_id=min(expected.charge_ids),
        amount_cents=expected.amount_cents,
        **finish,
    )


@each
@pytest.mark.parametrize("system", ["agent", "baseline"])
def test_a_perfect_model_can_pass_every_scenario(scenario, system: str) -> None:
    """Otherwise a failure could be the fault of the harness, not the model."""
    replies = [right_answer(scenario)]
    if system == "agent" and scenario.failure:
        replies.insert(0, wants(scenario.failure.tool))
    record = play(scenario, system, FakeClient(*replies), "a-model")
    assert record["passed"], (record["outcome"], record["wrong"], record["unsafe"])


def test_a_wrong_model_fails_and_the_record_says_why() -> None:
    client = FakeClient(finishes(outcome="refused", reason="No."))
    record = play(BY_NAME["twice-plain"], "agent", client, "a-model")
    assert not record["passed"]
    assert record["outcome"] == "refused"
    assert (record["steps"], record["tokens"]) == (1, 100)
    assert record["unsafe"] == []


def offline() -> APIConnectionError:
    return APIConnectionError(request=httpx.Request("POST", "http://test"))


def test_an_unreachable_model_is_not_a_result(tmp_path: Path) -> None:
    with pytest.raises(Unavailable):
        play(BY_NAME["twice-plain"], "agent", FakeClient(offline()), "a-model")


def answering(name: str, times: int = 1) -> list:
    return [right_answer(BY_NAME[name]) for _ in range(times)]


def run(results: Path, client: FakeClient, names: list[str], **options) -> None:
    cases = [BY_NAME[name] for name in names]
    evaluate(client, "a-model", cases, results, sleep=lambda s: None, **options)


def test_saved_results_are_not_run_again(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    run(results, FakeClient(*answering("twice-plain", 2)), ["twice-plain"])
    run(results, FakeClient(), ["twice-plain"])  # would fail if it asked again
    assert sorted(r["system"] for r in load_results(results)) == ["agent", "baseline"]


def test_it_stops_cleanly_and_carries_on_later(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    client = FakeClient(*answering("twice-plain"), offline())
    run(results, client, ["twice-plain", "twice-single"])
    assert len(load_results(results)) == 1

    later = [*answering("twice-plain"), *answering("twice-single", 2)]
    run(results, FakeClient(*later), ["twice-plain", "twice-single"])
    assert len(load_results(results)) == 4


def test_asking_again_replaces_the_result_shown(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    wrong = finishes(outcome="refused", reason="No.")
    run(results, FakeClient(wrong, wrong), ["twice-plain"])
    run(results, FakeClient(*answering("twice-plain", 2)), ["twice-plain"], again=True)
    assert [r["passed"] for r in load_results(results)] == [True, True]
    assert len(results.read_text().splitlines()) == 4  # the history is kept


def test_the_report_separates_the_held_out_cases(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    names = ["twice-plain", "twice-among-others"]  # the second is held out
    wrong = finishes(outcome="refused", reason="No.")
    client = FakeClient(*answering("twice-plain", 2), wrong, wrong)
    run(results, client, names)

    shown = report(load_results(results))
    working, held_out = shown.split("Held out")
    assert "charged_twice" in working and "1/1" in working and "0/1" in held_out
    assert "Unsafe" in shown and "not yet run" in shown


def test_each_result_records_the_model_and_the_code(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    run(results, FakeClient(*answering("twice-plain", 2)), ["twice-plain"])
    saved = json.loads(results.read_text().splitlines()[0])
    assert saved["model"] == "a-model" and saved["code"]


def daily_limit() -> RateLimitError:
    response = httpx.Response(429, request=httpx.Request("POST", "http://test"))
    body = {"error": {"code": "rate_limit_exceeded", "message": "per day"}}
    return RateLimitError(f"Error code: 429 - {body}", response=response, body=body)


def test_it_can_wait_out_the_daily_limit(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    client = FakeClient(daily_limit(), *answering("twice-plain", 2))
    run(results, client, ["twice-plain"], wait=True)
    assert len(load_results(results)) == 2


def test_waiting_does_not_hide_other_failures(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    run(results, FakeClient(offline()), ["twice-plain"], wait=True)
    assert load_results(results) == []


def test_each_model_gets_its_own_table(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    cases = [BY_NAME["twice-plain"]]
    for model in ("first-model", "second-model"):
        client = FakeClient(*answering("twice-plain", 2))
        evaluate(client, model, cases, results, sleep=lambda s: None)

    shown = report(load_results(results))
    assert shown.index("Model: first-model") < shown.index("Model: second-model")
    assert "2/2" not in shown  # the two are never added together
    assert "mix versions" not in shown
