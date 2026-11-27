"""Context windows and token prices for the meter. The service's own reported cost always wins; unknown model → tokens only.

Matched by substring of the model id, first match wins. Prices are USD per 1M tokens (input, output). Keep this list short:
it is a fallback, not a catalogue.
"""
from __future__ import annotations

KNOWN = [
    # (substring, context, price_in, price_out) — most specific first; dots count as dashes (claude-opus-4.6 = claude-opus-4-6)
    ("claude-fable", 1000000, 10.0, 50.0),
    ("claude-mythos", 1000000, 10.0, 50.0),
    ("claude-opus-5-5", 1000000, 4.0, 20.0),
    ("claude-opus-5", 1000000, 5.0, 25.0),
    ("claude-opus-4-8", 1000000, 5.0, 25.0),
    ("claude-opus-4-7", 1000000, 5.0, 25.0),
    ("claude-opus-4-6", 1000000, 5.0, 25.0),
    ("claude-opus", 200000, 15.0, 75.0),
    ("claude-sonnet-5", 1000000, 2.0, 10.0),
    ("claude-sonnet-4-6", 1000000, 3.0, 15.0),
    ("claude-sonnet", 200000, 3.0, 15.0),
    ("claude-haiku", 200000, 1.0, 5.0),
    ("gpt-4-1-mini", 1000000, 0.4, 1.6),
    ("gpt-4-1", 1000000, 2.0, 8.0),
    ("gpt-4o-mini", 128000, 0.15, 0.6),
    ("gpt-4o", 128000, 2.5, 10.0),
    ("gemini", 1000000, None, None),
    ("qwen3", 32000, None, None),
    ("deepseek", 64000, None, None),
]


def lookup(model_id: str) -> tuple:
    """(context, price_in, price_out) for a model id; (0, None, None) when unknown."""
    low = model_id.lower().replace(".", "-")
    for sub, ctx, pin, pout in KNOWN:
        if sub in low:
            return ctx, pin, pout
    return 0, None, None


def cost(price_in, price_out, tokens_in: int, tokens_out: int):
    """USD for the tokens, or None when the prices are unknown."""
    if price_in is None or price_out is None:
        return None
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000
