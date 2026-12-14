"""The agent's fixed-workflow rival: code reads everything, the model only decides.

It has the same instructions, the same records in the same form, the same checks
on what it asks for and the same limits. The one difference is that it does not
choose what to read, so comparing the two shows what that choice is worth.
"""

import json

from groq import Groq

from agent.loop import Save, opening, run_agent, run_tool
from agent.outcomes import RunResult
from agent.pick_tool import DESCRIPTIONS
from agent.state import State
from shop.tools import ReadTools


def opening_with_records(tools: ReadTools) -> list[dict]:
    """The agent's opening, then every read already made, in a fixed order."""
    results = {name: run_tool(getattr(tools, name)) for name in DESCRIPTIONS}
    asked = [
        {
            "id": f"fixed-{name}",
            "type": "function",
            "function": {"name": name, "arguments": "{}"},
        }
        for name in results
    ]
    answered = [
        {"role": "tool", "tool_call_id": f"fixed-{name}", "content": json.dumps(found)}
        for name, found in results.items()
    ]
    return [
        *opening(tools),
        {"role": "assistant", "content": None, "tool_calls": asked},
        *answered,
    ]


def run_baseline(
    client: Groq,
    model: str,
    tools: ReadTools,
    save: Save = lambda state: None,
    state: State | None = None,
) -> RunResult:
    return run_agent(
        client, model, tools, save, state, offered=[], opening=opening_with_records
    )
