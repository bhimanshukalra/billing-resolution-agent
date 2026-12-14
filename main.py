"""Run the agent on a ticket, and approve or reject what it asks for.

uv run main.py init
uv run --env-file .env main.py run 1
uv run main.py pending
uv run main.py approve 1
"""

import argparse
import os
import sys
from pathlib import Path

from groq import Groq

from agent.loop import Save, run_agent
from agent.outcomes import Outcome, RunResult
from agent.pick_tool import MAX_RETRIES, TIMEOUT_S
from agent.reply import draft_reply, money
from agent.store import finish_run, save_state, start_run
from shop.approvals import create_approval, decide, pending_approvals
from shop.db import connect, create_tables
from shop.refunds import RefundRefused, RefundRequest, refund_charge
from shop.seed import seed
from shop.tools import ReadTools

DATABASE = Path("shop.db")


def run_model(tools: ReadTools, save: Save) -> RunResult:
    client = Groq(timeout=TIMEOUT_S, max_retries=MAX_RETRIES)  # reads GROQ_API_KEY
    return run_agent(client, os.environ["MODEL_NAME"], tools, save)


def run(conn, ticket_id: int) -> None:
    tools = ReadTools(conn, ticket_id)  # refuses an unknown ticket
    run_id = start_run(conn, ticket_id)
    print(f"Run {run_id}")
    result = run_model(tools, lambda state: save_state(conn, run_id, state))
    finish_run(conn, run_id, result)
    print(f"{result.outcome}: {result.reason}")
    print(f"\nDraft reply:\n{result.reply}")
    if result.outcome == Outcome.NEEDS_APPROVAL:
        approval = create_approval(
            conn, run_id, ticket_id, result.charge_id, result.amount_cents
        )
        print(f"\nWaiting for approval {approval['id']}.")


def pay(conn, approval: dict) -> None:
    """Carry out an approved refund, and draft the reply that says so."""
    request = RefundRequest(
        approval["id"],
        approval["charge_id"],
        approval["amount_cents"],
        f"approval-{approval['id']}",  # so a retry cannot pay twice
    )
    refund_charge(conn, approval["ticket_id"], request)
    result = RunResult(Outcome.REFUNDED, "", request.charge_id, request.amount_cents)
    tools = ReadTools(conn, approval["ticket_id"])
    print(f"Refunded {money(request.amount_cents)}.")
    print(
        f"\nDraft reply:\n{draft_reply(result, tools.get_customer(), tools.get_charges())}"
    )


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
        elif args.command == "pending":
            show_pending(conn)
        else:
            decided = decide(conn, args.id, args.command == "approve")
            print(f"Approval {decided['id']} {decided['status']}.")
            if decided["status"] == "approved":
                pay(conn, decided)
    except (LookupError, ValueError, RefundRefused) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
