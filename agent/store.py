"""Saving runs to the database."""

import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

from agent.outcomes import RunResult
from agent.state import State
from shop.approvals import timestamp


def now() -> str:
    return timestamp(datetime.now(UTC))


def start_run(conn: sqlite3.Connection, ticket_id: int) -> str:
    run_id = uuid4().hex
    moment = now()
    with conn:
        conn.execute(
            "INSERT INTO runs (id, ticket_id, created_at, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (run_id, ticket_id, moment, moment),
        )
    return run_id


def update_running(
    conn: sqlite3.Connection, run_id: str, values: dict[str, object]
) -> None:
    """Change a run that has no result yet. A finished run is never rewritten."""
    values = values | {"updated_at": now()}
    # The column names come from this module, never from outside it.
    columns = ", ".join(f"{name} = ?" for name in values)
    with conn:
        changed = conn.execute(
            f"UPDATE runs SET {columns} WHERE id = ? AND status = 'running'",
            (*values.values(), run_id),
        ).rowcount
    if not changed:
        raise ValueError(f"run {run_id} is not running")


def save_state(conn: sqlite3.Connection, run_id: str, state: State) -> None:
    update_running(
        conn,
        run_id,
        {
            "messages": json.dumps(state.messages),
            "steps": state.steps,
            "tokens": state.tokens,
            "trace": json.dumps(state.trace),
        },
    )


def finish_run(conn: sqlite3.Connection, run_id: str, result: RunResult) -> None:
    update_running(
        conn,
        run_id,
        {
            "status": result.outcome.value,
            "reason": result.reason,
            "charge_id": result.charge_id,
            "amount_cents": result.amount_cents,
            "reply": result.reply,
        },
    )


def load_run(conn: sqlite3.Connection, run_id: str) -> dict:
    row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise LookupError(f"no run {run_id}")
    return dict(row)


def mark_refunded(conn: sqlite3.Connection, run_id: str, reply: str) -> None:
    """Record that the approved refund was paid. Safe to repeat."""
    with conn:
        conn.execute(
            "UPDATE runs SET status = 'refunded', reply = ?, updated_at = ?"
            " WHERE id = ? AND status = 'needs_approval'",
            (reply, now(), run_id),
        )


def close_unpaid(
    conn: sqlite3.Connection, run_id: str, reason: str, reply: str
) -> None:
    """Hand over a run whose refund will not be paid. A paid run is left alone."""
    with conn:
        conn.execute(
            "UPDATE runs SET status = 'escalated', reason = ?, reply = ?,"
            " updated_at = ? WHERE id = ? AND status = 'needs_approval'",
            (reason, reply, now(), run_id),
        )
