import json

import httpx
import pytest
from groq import APIConnectionError

from agent.client import CARRY_ON, make_client, ollama_client

REPLY = {
    "id": "x",
    "object": "chat.completion",
    "created": 0,
    "model": "a-local-model",
    "choices": [
        {
            "index": 0,
            "finish_reason": "tool_calls",
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "get_charges", "arguments": "{}"},
                    }
                ],
            },
        }
    ],
    "usage": {"prompt_tokens": 30, "completion_tokens": 5, "total_tokens": 35},
}


def ask(client):
    return client.chat.completions.create(
        model="a-local-model", messages=[{"role": "user", "content": "Hi"}]
    )


def test_it_calls_ollama_on_this_machine() -> None:
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json=REPLY)

    response = ask(ollama_client(httpx.MockTransport(answer)))

    assert seen == ["http://localhost:11434/v1/chat/completions"]
    (call,) = response.choices[0].message.tool_calls
    assert (call.function.name, call.function.arguments) == ("get_charges", "{}")
    assert response.usage.total_tokens == 35


def test_a_server_that_is_not_there_raises_the_usual_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(APIConnectionError):
        ask(ollama_client(httpx.MockTransport(refuse)))


def test_the_provider_is_chosen_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    assert "11434" in str(make_client().base_url)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-only")
    assert "groq.com" in str(make_client().base_url)
    monkeypatch.setenv("LLM_PROVIDER", "somewhere-else")
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        make_client()


def sent(messages: list[dict], model: str = "llama-local") -> list[dict]:
    bodies = []

    def answer(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=REPLY)

    client = ollama_client(httpx.MockTransport(answer))
    client.chat.completions.create(model=model, messages=messages)
    return bodies[0]["messages"]


def test_the_local_model_is_always_asked_by_the_user_last() -> None:
    """Ollama lists the tools only on a last message from the user, and drops
    system messages after the first."""
    messages = [
        {"role": "system", "content": "Rules."},
        {"role": "user", "content": "Ticket."},
        {"role": "tool", "tool_call_id": "1", "content": "{}"},
        {"role": "system", "content": "Call a tool."},
    ]
    shown = sent(messages)
    assert shown[:3] == messages[:3]
    assert shown[3] == {"role": "user", "content": "Call a tool."}
    assert [m["role"] for m in shown] == ["system", "user", "tool", "user"]

    shown = sent(messages[:3])
    assert shown[-1] == {"role": "user", "content": CARRY_ON}


def test_a_first_request_is_sent_as_it_is() -> None:
    messages = [
        {"role": "system", "content": "Rules."},
        {"role": "user", "content": "Ticket."},
    ]
    assert sent(messages) == messages


def test_other_local_models_get_the_request_unchanged() -> None:
    messages = [
        {"role": "user", "content": "Ticket."},
        {"role": "tool", "tool_call_id": "1", "content": "{}"},
    ]
    assert sent(messages, "qwen-local") == messages
