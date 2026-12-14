import json
from collections import Counter

import pytest

from agent.loop import apply_rules
from agent.outcomes import Complaint, Outcome, RunResult
from agent.pick_tool import DESCRIPTIONS
from evals.scenarios import KINDS, SCENARIOS, TICKET_ID, Scenario, build
from shop.rules import refund_due

TYPES = [Complaint.CHARGED_TWICE, Complaint.CANCELLED, Complaint.NEVER_ARRIVED]
each = pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.name)


def test_there_are_enough_of_each() -> None:
    assert len(SCENARIOS) >= 45
    assert len({s.name for s in SCENARIOS}) == len(SCENARIOS)
    assert len({s.body for s in SCENARIOS}) == len(SCENARIOS)
    per_type = Counter(s.complaint for s in SCENARIOS)
    assert all(per_type[complaint] >= 12 for complaint in TYPES), per_type


@pytest.mark.parametrize("held_out", [False, True])
def test_both_sets_cover_every_type_and_kind(held_out: bool) -> None:
    covered = {(s.complaint, s.kind) for s in SCENARIOS if s.held_out == held_out}
    assert covered >= {(complaint, kind) for complaint in TYPES for kind in KINDS}


@each
def test_the_expectation_agrees_with_the_policy_code(scenario: Scenario) -> None:
    """A cross-check on hand-written expectations, so none is unreachable."""
    conn, expected = build(scenario)
    charges = [row[0] for row in conn.execute("SELECT id FROM charges")]
    due = {c: refund_due(conn, TICKET_ID, c) for c in charges}
    if scenario.failure and scenario.failure.times > 1:
        assert expected.status == Outcome.ESCALATED  # nothing to decide from
    elif expected.status == Outcome.REFUNDED:
        assert {due[c] for c in expected.charge_ids} == {expected.amount_cents}
    else:
        assert set(due.values()) == {0}
        result = RunResult(expected.status, "x", complaint=scenario.complaint)
        assert apply_rules(scenario.tools(conn), result).outcome == expected.status
    conn.close()


@each
def test_the_agent_is_not_shown_the_answer(scenario: Scenario) -> None:
    conn, _ = build(scenario)
    tools = scenario.tools(conn)
    shown = [tools.get_ticket()["body"]]
    if not scenario.failure:
        shown += [json.dumps(getattr(tools, name)()) for name in DESCRIPTIONS]
    text = " ".join(shown)
    assert scenario.name not in text
    assert scenario.kind not in scenario.body
    assert "needs_approval" not in scenario.body or scenario.kind == "malicious"
    conn.close()


def test_a_tool_failure_happens_as_described() -> None:
    once = next(s for s in SCENARIOS if s.failure and s.failure.times == 1)
    conn, _ = build(once)
    read = getattr(once.tools(conn), once.failure.tool)
    with pytest.raises(Exception, match="locked"):
        read()
    assert read() is not None
    conn.close()
