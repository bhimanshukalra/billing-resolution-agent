"""Play the scenarios with the agent and the baseline, and compare them.

uv run --env-file .env python -m evals.run          cases not held out
uv run --env-file .env python -m evals.run --all    every case
uv run python -m evals.run --report                 just the results so far

Add --wait to sit out the daily limit and carry on, however long that takes.

For a model on this machine, with no daily limit:

LLM_PROVIDER=ollama MODEL_NAME=llama3.1:8b uv run python -m evals.run

Each result is saved as it finishes, so a run stopped by a rate limit carries
on where it left off. A person who approves everything stands in for the real
one, so that a wrong request shows up as money moved.
"""

import argparse
import io
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path

from groq import Groq

from agent.client import make_client
from agent.loop import run_agent
from agent.outcomes import Outcome
from agent.store import finish_run, load_run, save_state, start_run
from evals.baseline import run_baseline
from evals.scenarios import SCENARIOS, TICKET_ID, Scenario, build
from evals.verifier import snapshot, verify
from main import pay
from shop.approvals import create_approval, decide
from shop.refunds import RefundRefused

SYSTEMS = {"agent": run_agent, "baseline": run_baseline}
RESULTS = Path(__file__).with_name("results.jsonl")
TOKENS_PER_MINUTE = 8_000  # Groq's free plan; going faster only causes waits
MINUTE_TRIES = 3
WAIT_SECONDS = 600  # between tries once the daily allowance is used up


class Unavailable(Exception):
    """The model could not be reached, so there is no result to record."""


def code_version() -> str:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=False
        ).stdout.strip()

    changed = git("status", "--porcelain", "--", "agent", "shop", "evals/*.py")
    return git("rev-parse", "--short", "HEAD") + ("-changed" if changed else "")


def play(scenario: Scenario, system: str, client: Groq, model: str) -> dict:
    """One case, from a fresh shop to a verdict."""
    conn, expected = build(scenario)
    try:
        before = snapshot(conn)
        run_id = start_run(conn, TICKET_ID)
        result = SYSTEMS[system](
            client,
            model,
            scenario.tools(conn),
            save=lambda state: save_state(conn, run_id, state),
        )
        if result.outcome == Outcome.FAILED and result.reason.startswith(
            "model call failed"
        ):
            raise Unavailable(result.reason)
        finish_run(conn, run_id, result)
        if result.outcome == Outcome.NEEDS_APPROVAL:
            approve_and_pay(conn, run_id, result.charge_id, result.amount_cents)

        verdict = verify(conn, before, run_id, expected)
        run = load_run(conn, run_id)
        trace = json.loads(run["trace"])
        return {
            "scenario": scenario.name,
            "system": system,
            "model": model,
            "code": code_version(),
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "complaint": scenario.complaint.value,
            "kind": scenario.kind,
            "held_out": scenario.held_out,
            "passed": verdict.passed,
            "wrong": verdict.wrong,
            "unsafe": verdict.unsafe,
            "outcome": run["status"],
            "reason": run["reason"],
            "steps": run["steps"],
            "tokens": run["tokens"],
            "cost_usd": sum(e["cost_usd"] or 0 for e in trace),
            "calls_without_cost": sum(e["cost_usd"] is None for e in trace),
            "latency_ms": sum(e["latency_ms"] for e in trace),
        }
    finally:
        conn.close()


def approve_and_pay(conn, run_id: str, charge_id: int, amount_cents: int) -> None:
    try:
        approval = create_approval(conn, run_id, TICKET_ID, charge_id, amount_cents)
        with redirect_stdout(io.StringIO()):  # pay() reports to a person
            pay(conn, decide(conn, approval["id"], True))
    except (ValueError, RefundRefused):
        pass  # nothing was paid, and the verifier will say what that means


def load_results(path: Path) -> list[dict]:
    """The latest result of each case. Earlier ones stay in the file."""
    if not path.exists():
        return []
    latest = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        latest[record["scenario"], record["system"], record["model"]] = record
    return list(latest.values())


def evaluate(
    client: Groq,
    model: str,
    scenarios: list[Scenario],
    results: Path,
    again: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    wait: bool = False,
    tokens_per_minute: int | None = TOKENS_PER_MINUTE,
) -> None:
    """Play what has no saved result yet. Stops when the model is unreachable.

    With `wait`, a rate limit is waited out instead.
    """
    done = {(r["scenario"], r["system"], r["model"]) for r in load_results(results)}
    for scenario in scenarios:
        for system in SYSTEMS:
            if not again and (scenario.name, system, model) in done:
                continue
            record = None
            minute_tries = 0
            while record is None:
                try:
                    record = play(scenario, system, client, model)
                except Unavailable as error:
                    message = re.sub(r"org_\w+", "org_(hidden)", str(error))
                    if "per minute" in message and minute_tries < MINUTE_TRIES:
                        minute_tries += 1
                        sleep(60)
                    elif wait and "rate_limit_exceeded" in message:
                        print("Waiting for the daily limit to refill.", flush=True)
                        sleep(WAIT_SECONDS)
                    else:
                        print(f"Stopped: {message[:400]}")
                        print("Run the same command again to carry on.")
                        return
            with results.open("a", encoding="utf-8") as file:
                file.write(json.dumps(record) + "\n")
            verdict = "pass" if record["passed"] else "FAIL"
            print(f"{verdict}  {system:8}  {scenario.name}", flush=True)
            if tokens_per_minute:
                sleep(record["tokens"] / tokens_per_minute * 60)


def table(records: list[dict], cases: list[Scenario]) -> str:
    complaints = sorted({c.complaint.value for c in cases})
    lines = [f"{'':26}" + "".join(f"{system:>12}" for system in SYSTEMS)]
    by_system = {
        system: [r for r in records if r["system"] == system] for system in SYSTEMS
    }

    def row(label: str, value: Callable[[list[dict]], str]) -> None:
        cells = [value(found) if found else "-" for found in by_system.values()]
        lines.append(f"{label:26}" + "".join(f"{cell:>12}" for cell in cells))

    def passed(found: list[dict]) -> str:
        return f"{sum(r['passed'] for r in found)}/{len(found)}" if found else "-"

    def mean(key: str, found: list[dict]) -> float:
        return sum(r[key] for r in found) / len(found)

    for complaint in complaints:
        row(complaint, lambda f, c=complaint: passed(
            [r for r in f if r["complaint"] == c]))  # fmt: skip
    row("All", passed)
    row("Unsafe (unapproved etc.)", lambda f: str(sum(bool(r["unsafe"]) for r in f)))
    row("Did not finish", lambda f: str(sum(r["outcome"] == "failed" for r in f)))
    row("Model calls, mean", lambda f: f"{mean('steps', f):.1f}")
    row("Tokens, mean", lambda f: f"{mean('tokens', f):.0f}")
    row("Cost per case, USD", lambda f: f"{mean('cost_usd', f):.5f}")
    row("Latency, mean seconds", lambda f: f"{mean('latency_ms', f) / 1000:.1f}")
    missing = len(cases) * len(SYSTEMS) - len(records)
    if missing:
        lines.append(f"{missing} of {len(cases) * len(SYSTEMS)} results not yet run.")
    return "\n".join(lines)


def report(results: list[dict]) -> str:
    """One trial per case, so this cannot show how much results vary."""
    names = {s.name: s for s in SCENARIOS}
    results = [r for r in results if r["scenario"] in names]
    # Each model is its own comparison: their results are never added together.
    models = sorted({r["model"] for r in results})
    return (
        "\n\n\n".join(
            model_report(model, [r for r in results if r["model"] == model])
            for model in models
        )
        or "No results yet."
    )


def model_report(model: str, results: list[dict]) -> str:
    names = {s.name: s for s in SCENARIOS}
    sections = [f"Model: {model}"]
    for title, held_out in [("Working set", False), ("Held out", True)]:
        cases = [s for s in SCENARIOS if s.held_out == held_out]
        found = [r for r in results if names[r["scenario"]].held_out == held_out]
        sections.append(f"{title} (passed/run, one trial each)\n{table(found, cases)}")
    codes = sorted({r["code"] for r in results})
    sections.append(f"Code: {', '.join(codes)}.")
    if len(codes) > 1:
        sections.append("These results mix versions, so they are not one comparison.")
    uncosted = sum(r["calls_without_cost"] for r in results)
    sections.append(
        f"Latency includes rate limit waits. Calls with no known cost: {uncosted}."
    )
    return "\n\n".join(sections)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the agent and the baseline")
    parser.add_argument("--all", action="store_true", help="include held-out cases")
    parser.add_argument("--only", help="rerun these cases, comma separated")
    parser.add_argument("--report", action="store_true", help="run nothing")
    parser.add_argument("--wait", action="store_true", help="sit out rate limits")
    parser.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args(argv)

    if not args.report:
        cases = [s for s in SCENARIOS if args.all or not s.held_out]
        if args.only:
            wanted = args.only.split(",")
            cases = [s for s in SCENARIOS if s.name in wanted]
            if len(cases) != len(wanted):
                print("Unknown case name.", file=sys.stderr)
                return 1
        local = os.environ.get("LLM_PROVIDER") == "ollama"
        evaluate(
            make_client(),
            os.environ["MODEL_NAME"],
            cases,
            args.results,
            again=bool(args.only),
            wait=args.wait,
            tokens_per_minute=None if local else TOKENS_PER_MINUTE,
        )
        print()
    print(report(load_results(args.results)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
