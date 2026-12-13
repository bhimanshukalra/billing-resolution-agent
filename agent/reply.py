"""The reply to the customer, built from the records and how the run ended.

The model's own text is never used, so a reply cannot claim or promise
something because a model or a ticket said so.
"""

from collections import Counter
from datetime import datetime

from agent.outcomes import Outcome, RunResult

HANDOVER = "A colleague needs to look at your ticket before we can give you an answer."


def money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def when(timestamp: str) -> str:
    time = datetime.fromisoformat(timestamp)
    return f"{time.day} {time:%B %Y} at {time:%H:%M} UTC"


def listing(charges: list[dict]) -> str:
    lines = []
    for charge in charges:
        line = (
            f"- Order {charge['order_id']}: {money(charge['amount_cents'])}"
            f" on {when(charge['charged_at'])}"
        )
        if charge["refunded_cents"]:
            line += f" ({money(charge['refunded_cents'])} already refunded)"
        lines.append(line)
    return "\n".join(lines)


def body(result: RunResult, charges: list[dict]) -> str:
    """What to say for this outcome, using only what the records show."""
    order_id = next(
        (c["order_id"] for c in charges if c["charge_id"] == result.charge_id), None
    )
    shown = f"These are the charges on your account:\n{listing(charges)}"

    match result.outcome:
        case Outcome.NEEDS_APPROVAL if order_id is not None:
            return (
                f"{shown}\n\nA refund of {money(result.amount_cents)} for order "
                f"{order_id} is waiting for approval. No money has been refunded yet."
            )
        case Outcome.REFUNDED if order_id is not None:
            return (
                f"We have refunded {money(result.amount_cents)} for order {order_id}."
            )
        case Outcome.REFUSED:
            per_order = Counter(c["order_id"] for c in charges)
            # Only say this if it is true, whatever the model concluded.
            if charges and max(per_order.values()) == 1:
                return (
                    f"{shown}\n\nEach of these orders was charged once, so we have "
                    "not made a refund. If you did not mean to place one of them, "
                    "please reply and tell us which."
                )
            return HANDOVER
        case Outcome.NEEDS_CUSTOMER_ANSWER:
            return (
                f"{shown}\n\nWhich charge is your complaint about, and what do you "
                "think is wrong with it?"
            )
        case _:
            return HANDOVER


def draft_reply(result: RunResult, customer: dict, charges: list[dict]) -> str:
    return f"Hi {customer['name']},\n\n{body(result, charges)}"
