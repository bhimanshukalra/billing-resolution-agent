"""Where the model runs: Groq's service, or Ollama on this machine.

LLM_PROVIDER picks one, and MODEL_NAME names the model there. Ollama does not
support `tool_choice`, so a local model can answer without calling a tool. The
loop then asks again.

Ollama's llama3.1 template lists the tools only when the last message is from
the user, and drops system messages after the first. So a request for a llama
model always ends with a user message. Other models get it unchanged.
"""

import json
import os

import httpx
from groq import DefaultHttpxClient, Groq

from agent.pick_tool import MAX_RETRIES, TIMEOUT_S

OLLAMA_URL = "http://localhost:11434"
CARRY_ON = "Carry on with the ticket above by calling a tool, or finish."


def ollama_path(request: httpx.Request) -> None:
    """The Groq client asks for Groq's path. Ollama serves the same API at /v1."""
    path = request.url.path.replace("/openai/v1/", "/v1/")
    request.url = request.url.copy_with(path=path)


def ending_with_the_user(messages: list[dict]) -> list[dict]:
    later = [
        {**m, "role": "user"} if m["role"] == "system" and i else m
        for i, m in enumerate(messages)
    ]
    if later[-1]["role"] != "user":
        later.append({"role": "user", "content": CARRY_ON})
    return later


def for_ollama(request: httpx.Request) -> None:
    ollama_path(request)
    body = json.loads(request.content)
    if body["model"].startswith("llama"):
        body["messages"] = ending_with_the_user(body["messages"])
    content = json.dumps(body).encode()
    request.stream = httpx.ByteStream(content)
    request._content = content  # what was read is cached on the request
    request.headers["content-length"] = str(len(content))


def ollama_client(transport: httpx.BaseTransport | None = None) -> Groq:
    http_client = DefaultHttpxClient(
        event_hooks={"request": [for_ollama]},
        **({"transport": transport} if transport else {}),
    )
    return Groq(
        base_url=OLLAMA_URL,
        api_key="ollama",  # ignored, and no real key is ever sent to it
        http_client=http_client,
        timeout=TIMEOUT_S,
        max_retries=0,
    )


def make_client() -> Groq:
    provider = os.environ.get("LLM_PROVIDER", "groq")
    if provider == "ollama":
        return ollama_client()
    if provider == "groq":
        return Groq(timeout=TIMEOUT_S, max_retries=MAX_RETRIES)  # reads GROQ_API_KEY
    raise ValueError(f"LLM_PROVIDER must be groq or ollama, not {provider!r}")
