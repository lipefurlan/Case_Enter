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
    "type": "object", "additionalProperties": False, "required": ["sizing_plan", "orders", "summary"],
    "properties": {
        # written first, so the model does the per-class arithmetic before it writes the orders
        "sizing_plan": {"type": "string", "description": "Scratchpad, in English, before the orders. For each class of SIZING TARGETS: the orders you will place in it with their R$, their net sum, and the target it must hit. Then: total buys minus total sells, against the caixa target. Fix the amounts here until every line passes."},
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



def _r(v: float) -> str:
    return f"R$ {abs(v):,.0f}".replace(",", ".")


def _class_net(facts: dict, orders: list[dict]) -> dict[str, float]:
    from engine.fit import _cls
    cls = _cls(facts)
    net = {c: 0.0 for c in facts["fences"]["class_room"]}
    for o in orders:
        c, a = cls.get(o.get("asset")), o.get("amount_brl") or 0
        if not c or o.get("action") not in ("buy", "sell"):
            continue
        d = a if o["action"] == "buy" else -a
        net[c] += d
        net["caixa"] -= d
    return net


def sizing_targets(facts: dict) -> str:
    """The per-class amounts in plain words, at the end of the message where the model reads them last."""
    room, sug = facts["fences"]["class_room"], facts["fences"]["suggested_class_change_brl"]
    lines = ["SIZING TARGETS (net change per class that your orders must produce; buys add, sells subtract):"]
    for c, r in room.items():
        lo, hi = r["change_to_enter_band_brl"]
        t = sug.get(c, 0)
        if c == "caixa":
            lines.append(f"- caixa: must fall by at least {_r(-hi)} (target {_r(-t)}). So: total buys minus total sells >= {_r(-hi)}.")
        elif abs(t) < 1000 and lo <= 0 <= hi:
            lines.append(f"- {c}: already inside its band. No orders needed.")
        elif t > 0:
            lines.append(f"- {c}: buy a net total of about {_r(t)} (anything between {_r(max(lo, 0))} and {_r(hi)} passes).")
        else:
            lines.append(f"- {c}: reduce by a net total of about {_r(t)} (anything between {_r(-hi)} and {_r(-lo)} passes).")
    lines.append("Every real you sell becomes cash: buy it back in another class, or caixa goes up. Add up your orders per class before answering.")
    return "\n".join(lines)


def sizing_gaps(facts: dict, orders: list[dict]) -> str:
    """For the retry: what each class got from the orders against what it needs, with the R$ to add or remove."""
    room, net = facts["fences"]["class_room"], _class_net(facts, orders)
    out = []
    for c, r in room.items():
        lo, hi = r["change_to_enter_band_brl"]
        n = net[c]
        if lo - 1 <= n <= hi + 1:
            out.append(f"- {c}: your orders give {'+' if n >= 0 else '-'}{_r(n)}. OK, keep it.")
        elif n < lo:
            out.append(f"- {c}: your orders give {'+' if n >= 0 else '-'}{_r(n)}; it needs at least {'+' if lo >= 0 else '-'}{_r(lo)}. "
                       + (f"Buy {_r(lo - n)} more in this class." if c != "caixa" else f"Sell {_r(lo - n)} more or buy less."))
        else:
            out.append(f"- {c}: your orders give {'+' if n >= 0 else '-'}{_r(n)}; it can take at most {'+' if hi >= 0 else '-'}{_r(hi)}. "
                       + (f"Buy {_r(n - hi)} less or sell {_r(n - hi)} more in this class." if c != "caixa" else f"Buy {_r(n - hi)} more in other classes."))
    return "PER CLASS, WHAT YOUR ORDERS DID:\n" + "\n".join(out)


def recommend(facts: dict, macro: str, log: list) -> tuple[dict, list[str]]:
    user = (f"FACTS:\n{_facts_for_llm(facts)}\n\nFENCES:\n{json.dumps(facts['fences'], ensure_ascii=False)}"
            f"\n\nMACRO:\n{macro}\n\n{sizing_targets(facts)}")
    errors: list[str] = []
    out: dict = {}
    for attempt in (1, 2, 3):
        msg = user if attempt == 1 else (
            user + "\n\nYour previous answer:\n" + json.dumps(out, ensure_ascii=False)
            + "\n\nIt was rejected by the verifier:\n- " + "\n- ".join(errors)
            + "\n\n" + sizing_gaps(facts, out["orders"])
            + "\nKeep the assets and reasons that are fine; change only the amounts (or add one order) to fix each class. Answer again.")
        out, usage = llm.chat_json(llm.prompt("recommend"), msg, ORDERS_SCHEMA, "orders", model=llm.RECOMMEND_MODEL)
        errors = verify_orders(facts, out["orders"])
        log.append({"step": "recommend", "attempt": attempt, "usage": usage, "errors": errors,
                    "sizing_plan": out.get("sizing_plan", "")})
        if not errors:
            out.pop("sizing_plan", None)   # the model's arithmetic scratchpad stays in the log, not in the plan
            return out, []
    out.pop("sizing_plan", None)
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
