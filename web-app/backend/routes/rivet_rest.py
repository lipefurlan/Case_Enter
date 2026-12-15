"""The two endpoints the Rivet graph (XP Advisor Letter.rivet-project) calls.

They keep the graph small: all the plumbing (reading files, numbers, the monthly macro cache,
parsing JSON) happens here, and each call returns plain text ready to go into a prompt.

  POST /api/rivet/facts  body: the client id as plain text  -> the facts sheet as text
  POST /api/rivet/check  body: {client_id, orders[, letter]} -> "" if all good, else the problems
"""
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from dao.client_dao import ClientDAO
from engine import pipeline
from engine.facts import build_facts
from engine.fit import fit_orders
from engine.verify import verify_letter_numbers, verify_orders

router = APIRouter(prefix="/api/rivet", tags=["rivet"])
_dao = ClientDAO()


def _facts(client_id: str) -> tuple[dict, dict]:
    try:
        client = _dao.get_client(client_id.strip())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Client not found.")
    files = _dao.get_client_files(client_id.strip())
    return build_facts(client.model_dump(), files), files


@router.post("/facts", response_class=PlainTextResponse)
async def facts_sheet(request: Request):
    """Everything the prompts need, as one text: client, macro summary of the month, facts and fences.
    The macro summary is written once a month (LLM, in Python) and reused for every client."""
    client_id = (await request.body()).decode("utf-8")
    facts, files = _facts(client_id)
    macro = pipeline.summarize_macro(facts, files["macro_text"], [])
    c, d = facts["client"], facts["dates"]
    return (
        f"CLIENT: {c['name']} (first name: {c['first_name']}) | ADVISOR: {c['advisor']} | "
        f"RISK PROFILE: {c['risk_profile']} | PERIOD: {d['period']}\n\n"
        f"MACRO SUMMARY (same for every client this month):\n{macro}\n\n"
        f"FACTS (computed by code, every number is correct):\n{pipeline._facts_for_llm(facts)}\n\n"
        f"FENCES (what may be bought or sold, and the size rules):\n{json.dumps(facts['fences'], ensure_ascii=False)}"
        f"\n\n{pipeline.sizing_targets(facts)}"
    )


class CheckBody(BaseModel):
    client_id: str
    orders: str      # the Recommendation chat's JSON answer, as text
    letter: str = ""   # optional: without it only the orders are checked


@router.post("/check", response_class=PlainTextResponse)
async def check(body: CheckBody):
    """Empty answer = passed. Otherwise one line per problem, written for the LLM to fix."""
    facts, _ = _facts(body.client_id)
    try:
        parsed = json.loads(body.orders)
        orders = parsed.get("orders", []) if isinstance(parsed, dict) else parsed
    except ValueError:
        return "- The orders are not valid JSON."
    errors = verify_orders(facts, orders)
    problems = [f"- {e}" for e in errors]
    if errors and not body.letter:
        # same fallback as the app: keep the assets and reasons the LLM chose, resize the amounts
        fitted, _ = fit_orders(facts, orders)
        if len(verify_orders(facts, fitted)) < len(errors):
            problems.append("- Python already computed amounts that pass every check, keeping your assets and reasons. "
                            "Answer with exactly these orders (you may only improve the wording of the reasons): "
                            + json.dumps({"summary": parsed.get("summary", "") if isinstance(parsed, dict) else "",
                                          "orders": fitted}, ensure_ascii=False))
    problems += [f"- The letter says {n}, which is not in FACTS or ORDERS. Remove it or use the exact value from FACTS."
                 for n in verify_letter_numbers(body.letter, facts, orders)] if body.letter else []
    return "\n".join(problems)
