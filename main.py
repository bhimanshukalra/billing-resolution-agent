"""Run the agent on a ticket, and approve or reject what it asks for.

uv run main.py init
uv run --env-file .env main.py run 1
uv run main.py pending
uv run main.py approve 1
uv run --env-file .env main.py resume RUN_ID
uv run main.py trace RUN_ID
"""

import argparse
import json
import os
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from groq import Groq

from agent.loop import Save, run_agent
from agent.outcomes import Outcome, RunResult
from agent.pick_tool import MAX_RETRIES, TIMEOUT_S
from agent.reply import draft_reply, money
from agent.state import State
from agent.store import (
    close_unpaid,
    finish_run,
    load_run,
    mark_refunded,
    save_state,
    start_run,
)
from shop.approvals import (
    create_approval,
    decide,
    find_approval,
    pending_approvals,
    timestamp,
)
from shop.db import connect, create_tables
from shop.refunds import RefundRefused, RefundRequest, refund_charge
from shop.seed import seed
from shop.tools import ReadTools

DATABASE = Path("shop.db")


def run_model(tools: ReadTools, save: Save, state: State) -> RunResult:
    client = Groq(timeout=TIMEOUT_S, max_retries=MAX_RETRIES)  # reads GROQ_API_KEY
    return run_agent(client, os.environ["MODEL_NAME"], tools, save, state)


def run(conn, ticket_id: int) -> None:
    ReadTools(conn, ticket_id)  # refuses an unknown ticket before saving a run
    run_id = start_run(conn, ticket_id)
    print(f"Run {run_id}", flush=True)  # needed to resume, so show it at once
    resume(conn, run_id)


def investigate(conn, saved: dict) -> None:
    """Carry a running run on to its result, from wherever it was saved."""
    run_id = saved["id"]
    state = State(
        json.loads(saved["messages"]),
        saved["steps"],
        saved["tokens"],
        json.loads(saved["trace"]),
    )
    tools = ReadTools(conn, saved["ticket_id"])
    try:
        result = run_model(tools, lambda s: save_state(conn, run_id, s), state)
        finish_run(conn, run_id, result)
    except ValueError:
        # Another process may have finished this run first. Its result stands.
        if load_run(conn, run_id)["status"] == "running":
            raise


def file_approval(conn, saved: dict) -> dict:
    """The run's approval request, filing it now if that has not happened."""
    approval = find_approval(conn, saved["id"])
    if approval:
        return approval
    try:
        return create_approval(
            conn,
            saved["id"],
            saved["ticket_id"],
            saved["charge_id"],
            saved["amount_cents"],
        )
    except sqlite3.IntegrityError:  # another process filed it just now
        return find_approval(conn, saved["id"])


def resume(conn, run_id: str) -> None:
    """Do whatever a run still needs. Safe to repeat, and to run twice at once."""
    saved = load_run(conn, run_id)
    if saved["status"] == "running":
        investigate(conn, saved)
        saved = load_run(conn, run_id)

    print(f"{saved['status']}: {saved['reason']}")
    print(f"\nDraft reply:\n{saved['reply']}")
    if saved["status"] != Outcome.NEEDS_APPROVAL:
        return
    approval = file_approval(conn, saved)
    if approval["status"] == "approved":
        pay(conn, approval)  # it stopped between the approval and the payment
    elif approval["status"] == "rejected":
        hand_over(conn, approval, f"Approval {approval['id']} was rejected.")
    elif approval["expires_at"] <= timestamp(datetime.now(UTC)):
        hand_over(conn, approval, f"Approval {approval['id']} expired undecided.")
    else:
        print(f"\nWaiting for approval {approval['id']}.")


def hand_over(conn, approval: dict, why: str) -> None:
    """Close a run whose refund will not be paid, so a person can take it on.

    Its draft reply still said the refund was waiting, so it is replaced.
    """
    tools = ReadTools(conn, approval["ticket_id"])
    result = RunResult(Outcome.ESCALATED, why)
    reply = draft_reply(result, tools.get_customer(), tools.get_charges())
    close_unpaid(conn, approval["run_id"], why, reply)
    print(f"Handed over to a person. {why}")
    print(f"\nDraft reply:\n{reply}")


def pay(conn, approval: dict) -> None:
    """Carry out an approved refund, and draft the reply that says so."""
    request = RefundRequest(
        approval["id"],
        approval["charge_id"],
        approval["amount_cents"],
        f"approval-{approval['id']}",  # so a retry cannot pay twice
    )
    try:
        refund_charge(conn, approval["ticket_id"], request)
    except RefundRefused as error:
        hand_over(conn, approval, f"The approved refund was not paid: {error}.")
        raise
    result = RunResult(Outcome.REFUNDED, "", request.charge_id, request.amount_cents)
    tools = ReadTools(conn, approval["ticket_id"])
    reply = draft_reply(result, tools.get_customer(), tools.get_charges())
    mark_refunded(conn, approval["run_id"], reply)
    print(f"Refunded {money(request.amount_cents)}.")
    print(f"\nDraft reply:\n{reply}")


def show_trace(conn, run_id: str) -> None:
    saved = load_run(conn, run_id)
    entries = json.loads(saved["trace"])
    print(f"Run {run_id}: ticket {saved['ticket_id']}, {saved['status']}")
    for entry in entries:
        cost = entry["cost_usd"]
        print(
            f"\nStep {entry['step']}: {entry['model']}, {entry['latency_ms']} ms, "
            f"{entry['input_tokens']} in, {entry['output_tokens']} out, "
            f"{'cost unknown' if cost is None else f'${cost:.6f}'}"
        )
        # As JSON, so text from the model or a customer cannot control the terminal.
        for call in entry["calls"]:
            print(f"  {json.dumps(call['tool'])} {json.dumps(call['input'])}")
            print(f"    -> {json.dumps(call['result'])}")
        if entry["error"]:
            print(f"  error: {json.dumps(entry['error'])}")
    costs = [e["cost_usd"] for e in entries if e["cost_usd"] is not None]
    print(
        f"\nTotal: {len(entries)} model calls, {saved['tokens']} tokens, "
        f"${sum(costs):.6f} at list price, "
        f"{sum(e['latency_ms'] for e in entries)} ms waiting for the model"
    )
    if len(costs) < len(entries):
        print(f"Calls with no known cost: {len(entries) - len(costs)}")


def show_pending(conn) -> None:
    """Show each request with the records, so a person can judge it for themselves."""
    requests = pending_approvals(conn)
    if not requests:
        print("Nothing is waiting for approval.")
    for request in requests:
        tools = ReadTools(conn, request["ticket_id"])
        print(
            f"Approval {request['id']}: refund {money(request['amount_cents'])} "
            f"of charge {request['charge_id']}, expires {request['expires_at']}"
        )
        # The customer wrote these. repr() stops them controlling the terminal.
        print(f"  Customer: {tools.get_customer()['name']!r}")
        print(f"  Ticket {request['ticket_id']}: {tools.get_ticket()['body']!r}")
        for charge in tools.get_charges():
            print(
                f"  Charge {charge['charge_id']}: order {charge['order_id']}, "
                f"{money(charge['amount_cents'])} at {charge['charged_at']}, "
                f"{money(charge['refunded_cents'])} refunded"
            )


def main(argv: list[str] | None = None, database: Path = DATABASE) -> int:
    parser = argparse.ArgumentParser(description="Billing complaint agent")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create the mock shop")
    commands.add_parser("pending", help="list requests waiting for a decision")
    for name, what in [("run", "ticket"), ("approve", "id"), ("reject", "id")]:
        commands.add_parser(name).add_argument(what, type=int)
    commands.add_parser("resume", help="carry on a stopped run").add_argument("run_id")
    commands.add_parser("trace", help="show each step of a run").add_argument("run_id")
    args = parser.parse_args(argv)

    if args.command == "init":
        if database.exists():
            print(f"{database} already exists. Delete it to start again.")
            return 1
    elif not database.exists():
        print(f"{database} is missing. Run init first.", file=sys.stderr)
        return 1

    conn = connect(database)
    try:
        if args.command == "init":
            create_tables(conn)
            seed(conn)
            print(f"Created {database}.")
        elif args.command == "run":
            run(conn, args.ticket)
        elif args.command == "resume":
            resume(conn, args.run_id)
        elif args.command == "trace":
            show_trace(conn, args.run_id)
        elif args.command == "pending":
            show_pending(conn)
        else:
            decided = decide(conn, args.id, args.command == "approve")
            print(f"Approval {decided['id']} {decided['status']}.")
            if decided["status"] == "approved":
                pay(conn, decided)
            else:
                hand_over(conn, decided, f"Approval {decided['id']} was rejected.")
    except (LookupError, ValueError, RefundRefused) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
