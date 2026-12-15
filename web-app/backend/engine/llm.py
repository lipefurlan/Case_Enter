"""Thin wrapper over the OpenAI API (the key comes from the OPENAI_API_KEY env var)."""
from __future__ import annotations

import json
import os

from openai import OpenAI

MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
# the recommendation step can use another model (gpt-4.1-mini sizes orders better in tests)
RECOMMEND_MODEL = os.getenv("OPENAI_RECOMMEND_MODEL", MODEL)   # Felipe kept gpt-4o-mini (14/12)
PRICES = {"gpt-4o-mini": (0.15, 0.60), "gpt-4.1-mini": (0.40, 1.60)}   # US$ per 1M tokens (in, out)
PROMPTS_DIR = os.path.join(os.path.dirname(__file__), "prompts")
_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()
    return _client


def prompt(name: str) -> str:
    with open(os.path.join(PROMPTS_DIR, f"{name}.md"), encoding="utf-8") as f:
        return f.read()


def chat(system: str, user: str, temperature: float = 0.2) -> tuple[str, dict]:
    r = client().chat.completions.create(
        model=MODEL, temperature=temperature,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    return r.choices[0].message.content.strip(), _usage(r, MODEL)


def chat_json(system: str, user: str, schema: dict, name: str, temperature: float = 0.2,
              model: str | None = None) -> tuple[dict, dict]:
    model = model or MODEL
    r = client().chat.completions.create(
        model=model, temperature=temperature,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}},
    )
    return json.loads(r.choices[0].message.content), _usage(r, model)


def _usage(r, model: str) -> dict:
    u = r.usage
    pin, pout = PRICES.get(model, PRICES["gpt-4o-mini"])
    return {"input_tokens": u.prompt_tokens, "output_tokens": u.completion_tokens, "model": model,
            "cost_usd": u.prompt_tokens * pin / 1e6 + u.completion_tokens * pout / 1e6}
