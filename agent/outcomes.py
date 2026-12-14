"""How a run can end, and the check on what the model says when it ends one."""

import json
from dataclasses import dataclass, field
from enum import StrEnum


class Outcome(StrEnum):
    REFUNDED = "refunded"  # set by code, only after money has moved
    REFUSED = "refused"
    NEEDS_APPROVAL = "needs_approval"
    NEEDS_CUSTOMER_ANSWER = "needs_customer_answer"
    ESCALATED = "escalated"
    FAILED = "failed"  # set by code: the run did not finish properly


MODEL_OUTCOMES = [
    Outcome.REFUSED,
    Outcome.NEEDS_APPROVAL,
    Outcome.NEEDS_CUSTOMER_ANSWER,
    Outcome.ESCALATED,
]


class Complaint(StrEnum):
    CHARGED_TWICE = "charged_twice"
    CANCELLED = "cancelled_but_charged"
    NEVER_ARRIVED = "never_arrived"
    OTHER = "other"


@dataclass(frozen=True)
class RunResult:
    outcome: Outcome
    reason: str
    charge_id: int | None = None  # these two only with NEEDS_APPROVAL
    amount_cents: int | None = None
    reply: str = field(default="", compare=False)  # the draft for the customer
    complaint: Complaint | None = field(default=None, compare=False)


FINISH_TOOL = {
    "type": "function",
    "function": {
        "name": "finish",
        "description": "End the investigation. Call it once, on its own.",
        "parameters": {
            "type": "object",
            "properties": {
                "complaint": {
                    "type": "string",
                    "enum": [complaint.value for complaint in Complaint],
                    "description": "What the ticket is complaining about.",
                },
                "outcome": {
                    "type": "string",
                    "enum": [outcome.value for outcome in MODEL_OUTCOMES],
                    "description": (
                        "refused: the records answer the complaint and no refund "
                        "is due. needs_approval: a refund is due, and a person "
                        "must approve it. needs_customer_answer: something you "
                        "need is not in the records. escalated: a person must "
                        "take over."
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": (
                        "What the records show. For needs_customer_answer, "
                        "include the question."
                    ),
                },
                "charge_id": {
                    "type": "integer",
                    "description": "The charge to refund. Only for needs_approval.",
                },
                "amount_cents": {
                    "type": "integer",
                    "description": "How much to refund. Only for needs_approval.",
                },
            },
            "required": ["complaint", "outcome", "reason"],
        },
    },
}


def read_finish(arguments: str, charges: list[dict]) -> RunResult:
    """Turn the model's finish call into a result, or raise ValueError.

    `charges` are the ticket customer's charges, as get_charges returns them.
    """
    values = json.loads(arguments)
    if not isinstance(values, dict):
        values = {}  # rejected below, for having no outcome

    outcome = values.get("outcome")
    if outcome not in MODEL_OUTCOMES:
        raise ValueError(f"outcome must be one of {[o.value for o in MODEL_OUTCOMES]}")
    reason = values.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason is required")
    complaint = values.get("complaint")
    if complaint not in list(Complaint):
        raise ValueError(f"complaint must be one of {[c.value for c in Complaint]}")
    complaint = Complaint(complaint)
    if outcome != Outcome.NEEDS_APPROVAL:
        return RunResult(Outcome(outcome), reason, complaint=complaint)

    charge_id = values.get("charge_id")
    amount = values.get("amount_cents")
    if type(charge_id) is not int or type(amount) is not int:
        raise ValueError("charge_id and amount_cents must be whole numbers")
    charge = next((c for c in charges if c["charge_id"] == charge_id), None)
    if charge is None:
        raise ValueError("no such charge for this customer")
    remaining = charge["amount_cents"] - charge["refunded_cents"]
    if not 0 < amount <= remaining:
        raise ValueError(f"amount_cents must be from 1 to {remaining}")
    return RunResult(
        Outcome.NEEDS_APPROVAL, reason, charge_id, amount, complaint=complaint
    )
