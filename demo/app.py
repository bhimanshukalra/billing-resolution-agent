"""Serve the one-screen page: run a preset complaint, then approve or reject.

cd web && npm install && npm run build && cd ..
uv run --env-file .env uvicorn --factory demo.app:create_app

Each visitor gets a private copy of the made-up shop. Refunds go through the
same approval check as the command line: the page sends only a yes or a no.
"""

import json
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from secrets import token_hex

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt

import main
from agent.loop import MAX_TOKENS
from agent.store import load_run, start_run
from agent.trace import PRICES
from demo.limits import LimitReached, Limits, Usage
from shop.approvals import decide, find_approval
from shop.db import connect, create_tables
from shop.refunds import RefundRefused
from shop.seed import TICKETS, seed
from shop.tools import ReadTools

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "web" / "dist"
VISITOR = re.compile(r"[0-9a-f]{32}")
# The token limit stops new calls, so the last one can go past it by this much.
LAST_CALL_TOKENS = 8_000
MODEL_UNAVAILABLE = "The model could not be reached. Please try again later."
CALL_FAILED = "This call did not succeed."
NO_TOOL_CALL = "the reply had no tool call"
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}


class NewRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: StrictInt


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approve: StrictBool


def public_reason(reason: str | None) -> str | None:
    """The provider's errors name our account and billing, so visitors get neither.

    The database keeps the full text.
    """
    if reason and reason.startswith("model call failed"):
        return MODEL_UNAVAILABLE
    return reason


def public_error(error: str | None) -> str | None:
    """A trace step's error. Only the loop's own words are passed on."""
    return error if error in (None, NO_TOOL_CALL) else CALL_FAILED


def view(conn: sqlite3.Connection, run_id: str, message: str = "") -> dict:
    """Everything the screen shows about one run."""
    run = load_run(conn, run_id)
    tools = ReadTools(conn, run["ticket_id"])
    approval = find_approval(conn, run_id)
    trace = json.loads(run["trace"])
    for entry in trace:
        entry["error"] = public_error(entry["error"])
    return {
        "message": message,
        "run": {
            key: run[key]
            for key in ("id", "ticket_id", "status", "reply", "steps", "tokens")
        }
        | {"reason": public_reason(run["reason"])},
        "ticket": tools.get_ticket(),
        "customer": tools.get_customer(),
        "charges": tools.get_charges(),
        "cancellations": tools.get_cancellation(),
        "deliveries": tools.get_delivery(),
        "approval": approval
        and {
            key: approval[key]
            for key in ("id", "status", "charge_id", "amount_cents", "expires_at")
        },
        "trace": trace,
        "totals": {
            "cost_usd": sum(e["cost_usd"] or 0 for e in trace),
            "calls_without_cost": sum(e["cost_usd"] is None for e in trace),
            "latency_ms": sum(e["latency_ms"] for e in trace),
        },
    }


def create_app(data: Path | None = None, limits: Limits | None = None) -> FastAPI:
    data = data or ROOT / "demo-data"
    shops = data / "visitors"
    shops.mkdir(parents=True, exist_ok=True)
    usage = Usage(data / "usage.db", limits or Limits())
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def visitor_of(request: Request) -> str | None:
        """Only an id we could have issued, as it becomes part of a file name."""
        found = request.cookies.get("visitor", "")
        return found if VISITOR.fullmatch(found) else None

    @contextmanager
    def shop(visitor: str | None) -> Iterator[sqlite3.Connection]:
        """The visitor's own shop. Someone with none has no runs or requests."""
        path = shops / f"{visitor}.db"
        if visitor is None or not path.exists():
            raise HTTPException(404, "Nothing of that kind here. Run a complaint.")
        conn = connect(path)
        try:
            yield conn
        finally:
            conn.close()

    def create_shop(visitor: str) -> None:
        path = shops / f"{visitor}.db"
        if not path.exists():
            conn = connect(path)
            create_tables(conn)
            seed(conn)
            conn.close()

    @app.middleware("http")
    async def secure(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.get("/api/tickets")
    def tickets() -> list[dict]:
        conn = connect(":memory:")
        create_tables(conn)
        seed(conn)
        found = [
            {
                "id": ticket_id,
                "body": body,
                "customer": ReadTools(conn, ticket_id).get_customer()["name"],
            }
            for ticket_id, _, body, _ in TICKETS
        ]
        conn.close()
        return found

    @app.post("/api/runs", status_code=201)
    def run_complaint(new: NewRun, request: Request, response: Response) -> dict:
        if new.ticket_id not in {ticket[0] for ticket in TICKETS}:
            raise HTTPException(404, "There is no such complaint.")
        price = PRICES.get(os.environ.get("MODEL_NAME", ""))
        if price is None:  # without a price the budget cannot be kept
            raise HTTPException(503, "The demo is not set up to run a model.")
        visitor = visitor_of(request) or token_hex(16)
        address = request.client.host if request.client else "unknown"
        worst = (MAX_TOKENS + LAST_CALL_TOKENS) * max(price) / 1_000_000
        try:
            reserved = usage.reserve(visitor, address, worst)
        except LimitReached as error:
            raise HTTPException(429, str(error)) from error

        response.set_cookie(
            "visitor",
            visitor,
            max_age=86_400,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
        create_shop(visitor)
        with shop(visitor) as conn:
            run_id = start_run(conn, new.ticket_id)
            main.resume(conn, run_id)
            shown = view(conn, run_id)
        if not shown["totals"]["calls_without_cost"]:
            usage.settle(reserved, shown["totals"]["cost_usd"])
        return shown

    @app.get("/api/runs/{run_id}")
    def show_run(run_id: str, request: Request) -> dict:
        with shop(visitor_of(request)) as conn:
            try:
                return view(conn, run_id)
            except LookupError as error:
                raise HTTPException(404, str(error)) from error

    @app.post("/api/approvals/{approval_id}/decision")
    def decide_approval(approval_id: int, choice: Decision, request: Request) -> dict:
        with shop(visitor_of(request)) as conn:
            found = conn.execute(
                "SELECT run_id FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
            if found is None:
                raise HTTPException(404, "There is no such request.")
            try:
                decided = decide(conn, approval_id, choice.approve)
            except ValueError as error:  # already decided, or expired
                raise HTTPException(409, str(error)) from error
            message = ""
            if decided["status"] == "approved":
                try:
                    main.pay(conn, decided)
                except RefundRefused as error:
                    message = f"The approved refund was not paid: {error}."
            else:
                main.hand_over(conn, decided, f"Approval {approval_id} was rejected.")
            return view(conn, found["run_id"], message)

    if PAGE.is_dir():
        app.mount("/", StaticFiles(directory=PAGE, html=True), name="page")
    return app
