"""
Pipeline: facts (Python) -> macro summary (LLM) -> recommendation (LLM, JSON)
-> verifier (Python, 1 retry) -> letter (LLM) -> number check (Python, 1 retry).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time

from engine import llm
from engine.facts import build_facts
from engine.fit import fit_orders
from engine.verify import allocation_after, verify_letter_numbers, verify_orders

ORDERS_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["orders", "summary"],
    "properties": {
        "summary": {"type": "string", "description": "One sentence in pt-BR with the main idea of this month's plan."},
        "orders": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["action", "asset", "amount_brl", "reason", "evidence"],
            "properties": {
                "action": {"type": "string", "enum": ["buy", "sell", "review"]},
                "asset": {"type": "string"},
                "amount_brl": {"type": ["number", "null"]},
                "reason": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
            }}},
    },
}


def _facts_for_llm(facts: dict) -> str:
    slim = {k: v for k, v in facts.items() if k != "fences"}
    slim["market"] = {k: v for k, v in facts["market"].items() if k != "sources"}
    return json.dumps(slim, ensure_ascii=False)


# The macro report is the same for every client of the month: summarize it once and reuse.
_MACRO_CACHE_FILE = os.path.join(os.path.dirname(__file__), "..", "..", "output", "macro_summary_cache.json")


def _macro_cache() -> dict:
    try:
        with open(_MACRO_CACHE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def summarize_macro(facts: dict, macro_text: str, log: list) -> str:
    # the prompt is part of the key: a new prompt writes a new summary
    key = hashlib.sha256((facts["dates"]["base_date"] + macro_text + llm.prompt("macro")).encode("utf-8")).hexdigest()[:16]
    cache = _macro_cache()
    if key in cache:
        log.append({"step": "macro", "attempt": "reused", "usage": {"input_tokens": 0, "output_tokens": 0},
                    "note": "summary of this month's macro report reused"})
        return cache[key]
    text = _summarize_macro(facts, macro_text, log)
    cache[key] = text
    os.makedirs(os.path.dirname(_MACRO_CACHE_FILE), exist_ok=True)
    with open(_MACRO_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1)
    return text


def _summarize_macro(facts: dict, macro_text: str, log: list) -> str:
    m, d = facts["market"], facts["dates"]
    allowed = {"market": {k: v for k, v in m.items() if isinstance(v, (int, float))}}
    p = llm.prompt("macro").format(
        macro_report_date=d["macro_report_date"], base_date=d["base_date"],
        selic_pct=str(m["selic_pct"]).replace(".", ","), selic_decided_pct=str(m["selic_decided_pct"]).replace(".", ","),
        usd_brl_ptax_base_date=str(m["usd_brl_ptax_base_date"]).replace(".", ","), macro_text=macro_text[:24000])
    problems: list[str] = []
    for attempt in (1, 2):
        msg = p if attempt == 1 else p + "\n\nRemove these numbers, they are not allowed: " + ", ".join(problems)
        text, usage = llm.chat("You are a precise financial writer.", msg, temperature=0.2)
        problems = verify_letter_numbers(text, allowed, [])
        log.append({"step": "macro", "attempt": attempt, "usage": usage, "unknown_numbers": problems})
        if not problems:
            break
    if problems:  # last resort: drop the sentences that still carry numbers we cannot source
        sentences = re.split(r"(?<=[.!?])\s+", text)
        text = " ".join(x for x in sentences if not any(pb in x for pb in problems))
        log.append({"step": "macro", "attempt": "trim", "usage": {"input_tokens": 0, "output_tokens": 0},
                    "removed_numbers": problems})
    return text


def recommend(facts: dict, macro: str, log: list) -> tuple[dict, list[str]]:
    user = (f"FACTS:\n{_facts_for_llm(facts)}\n\nFENCES:\n{json.dumps(facts['fences'], ensure_ascii=False)}"
            f"\n\nMACRO:\n{macro}")
    errors: list[str] = []
    out: dict = {}
    for attempt in (1, 2, 3):
        msg = user if attempt == 1 else (
            user + "\n\nYour previous answer:\n" + json.dumps(out, ensure_ascii=False)
            + "\n\nIt was rejected by the verifier:\n- " + "\n- ".join(errors)
            + "\nAllocation after those orders: " + json.dumps(allocation_after(facts, out["orders"]), ensure_ascii=False)
            + "\nFix every point and answer again.")
        out, usage = llm.chat_json(llm.prompt("recommend"), msg, ORDERS_SCHEMA, "orders", model=llm.RECOMMEND_MODEL)
        errors = verify_orders(facts, out["orders"])
        log.append({"step": "recommend", "attempt": attempt, "usage": usage, "errors": errors})
        if not errors:
            return out, []
    fitted, notes = fit_orders(facts, out["orders"])
    errors2 = verify_orders(facts, fitted)
    log.append({"step": "fit", "attempt": "python", "usage": {"input_tokens": 0, "output_tokens": 0},
                "errors": errors2, "note": "; ".join(notes)})
    if len(errors2) < len(errors):
        return {**out, "orders": fitted}, errors2
    return out, errors


def write_letter(facts: dict, macro: str, rec: dict, log: list) -> tuple[str, list[str]]:
    c = facts["client"]
    system = llm.prompt("letter").format(first_name=c["first_name"], period=facts["dates"]["period"], advisor=c["advisor"])
    user = (f"FACTS:\n{_facts_for_llm(facts)}\n\nMACRO:\n{macro}\n\nORDERS (approved by the verifier):\n"
            f"{json.dumps(rec, ensure_ascii=False)}")
    problems: list[str] = []
    for attempt in (1, 2):
        msg = user if attempt == 1 else (
            user + "\n\nThese numbers in your letter do not exist in FACTS or ORDERS: "
            + ", ".join(problems) + ". Remove them or use the exact values from FACTS.")
        letter, usage = llm.chat(system, msg, temperature=0.3)
        problems = verify_letter_numbers(letter, facts, rec["orders"], extra=[])
        log.append({"step": "letter", "attempt": attempt, "usage": usage, "unknown_numbers": problems})
        if not problems:
            return letter, []
    return letter, problems


def _stats(log: list, t0: float) -> dict:
    tokens_in = sum(s["usage"]["input_tokens"] for s in log)
    tokens_out = sum(s["usage"]["output_tokens"] for s in log)
    return {"seconds": round(time.time() - t0, 1), "input_tokens": tokens_in, "output_tokens": tokens_out,
            "cost_usd": round(sum(s["usage"].get("cost_usd", 0) for s in log), 5)}


def propose(client: dict, files: dict[str, str]) -> dict:
    """Step 1, before any letter: facts + fences (Python), macro summary and orders (LLM), verifier.
    The advisor reviews this and approves (all or some orders) before the letter is written."""
    t0 = time.time()
    log: list = []
    facts = build_facts(client, files)
    macro = summarize_macro(facts, files["macro_text"], log)
    rec, order_errors = recommend(facts, macro, log)
    return {
        "facts": facts, "macro": macro, "recommendation": rec,
        "allocation_after": allocation_after(facts, rec["orders"]),
        "order_errors": order_errors, "log": log, "stats": _stats(log, t0),
    }


def write(plan: dict, approved: list[int] | None = None) -> dict:
    """Step 2: the letter, from the orders the advisor approved."""
    t0 = time.time()
    log = list(plan["log"])
    facts, macro = plan["facts"], plan["macro"]
    orders = plan["recommendation"]["orders"]
    if approved is not None:
        orders = [o for i, o in enumerate(orders) if i in set(approved)]
    rec = {**plan["recommendation"], "orders": orders}
    order_errors = verify_orders(facts, orders) if approved is not None else plan["order_errors"]
    letter, number_problems = write_letter(facts, macro, rec, log)

    warnings = [f"Ordem fora das cercas: {e}" for e in order_errors]
    if number_problems:
        warnings.append("Números da carta que não batem com a ficha: " + ", ".join(number_problems))
    stats = _stats(log, t0)
    stats["seconds"] = round(stats["seconds"] + plan["stats"]["seconds"], 1)
    return {
        "facts": facts, "macro": macro, "recommendation": rec,
        "allocation_after": allocation_after(facts, orders),
        "letter": letter, "warnings": warnings, "log": log, "stats": stats,
    }


def run(client: dict, files: dict[str, str]) -> dict:
    return write(propose(client, files))
