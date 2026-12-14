"""A record of each model call: what it asked for, what it got and what it cost."""

# Groq's list price in US dollars per million tokens (input, output), read on
# 2026-12-14. Cached input is cheaper, so this is an upper bound.
PRICES = {
    "openai/gpt-oss-120b": (0.33, 0.71),
    "openai/gpt-oss-20b": (0.17, 0.36),
    "llama3.1:8b": (0.0, 0.0),  # these two run on this machine
    "qwen3:8b": (0.0, 0.0),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """What the call costs at list price, or None if the price is not known."""
    if model not in PRICES:
        return None
    input_price, output_price = PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


def new_entry(step: int, model: str, latency_ms: int) -> dict:
    return {
        "step": step,
        "model": model,
        "latency_ms": latency_ms,  # includes any retries and rate limit waits
        "input_tokens": None,  # these stay None when Groq reports no usage
        "output_tokens": None,
        "cost_usd": None,
        "calls": [],  # one {tool, input, result} for each tool the model asked for
        "error": None,
    }
