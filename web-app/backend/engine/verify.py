"""
Deterministic checks on what the LLM produced.

verify_orders: every order must stay inside the fences computed in facts.py.
verify_letter_numbers: every R$ amount and percentage in the letter must exist in the facts or the orders;
    numbers next to a label (CDI, Selic, IPCA, dólar, patrimônio) must match that label's own fact.
"""
from __future__ import annotations

import re

TOL_PCT = 0.06          # percentage points
TOL_BRL_REL = 0.006     # 0.6% of the amount (allows "R$ 1.926" for 1.925,97)


def _post_allocation(facts: dict, orders: list[dict]) -> dict[str, float]:
    alloc = {a["class"]: a["value_brl"] for a in facts["allocation"]}
    buy_cls = {b["asset"]: b["asset_class"] for b in facts["fences"]["buy_universe"]}
    sell_cls = {s["asset"]: s["asset_class"] for s in facts["fences"]["sellable_positions"]}
    for o in orders:
        amt = o.get("amount_brl") or 0.0
        if o["action"] == "buy" and o["asset"] in buy_cls:
            alloc[buy_cls[o["asset"]]] += amt
            alloc["caixa"] -= amt
        elif o["action"] == "sell" and o["asset"] in sell_cls:
            alloc[sell_cls[o["asset"]]] -= amt
            alloc["caixa"] += amt
    return alloc


def verify_orders(facts: dict, orders: list[dict]) -> list[str]:
    errors = []
    fences = facts["fences"]
    total = facts["totals"]["patrimony_brl"]
    buy = {b["asset"]: b for b in fences["buy_universe"]}
    sell = {s["asset"]: s for s in fences["sellable_positions"]}
    alert_ids = {a["id"] for a in facts["alerts"]}
    fact_keys: set[str] = {"macro"} | {a["class"] for a in facts["allocation"]}

    def keys(o):
        if isinstance(o, dict):
            for k, v in o.items():
                fact_keys.add(k)
                keys(v)
        elif isinstance(o, list):
            for v in o:
                keys(v)
    keys(facts)

    buys = sells = 0.0
    for i, o in enumerate(orders, 1):
        tag = f"Order {i} ({o['action']} {o['asset']})"
        amt = o.get("amount_brl") or 0.0
        if o["action"] in ("buy", "sell") and amt <= 0:
            errors.append(f"{tag}: amount_brl must be positive.")
        if o["action"] == "buy":
            if o["asset"] not in buy:
                errors.append(f"{tag}: asset is not in buy_universe.")
            elif buy[o["asset"]].get("max_buy_brl") is not None and amt > buy[o["asset"]]["max_buy_brl"] + 0.01:
                errors.append(f"{tag}: R$ {amt:.2f} is above max_buy_brl R$ {buy[o['asset']]['max_buy_brl']:.2f}.")
            buys += amt
        elif o["action"] == "sell":
            if o["asset"] not in sell:
                errors.append(f"{tag}: asset is not a position of the client.")
            elif amt > sell[o["asset"]]["max_sell_brl"] + 0.01:
                errors.append(f"{tag}: sells more than the position (R$ {sell[o['asset']]['max_sell_brl']:.2f}).")
            sells += amt
        if not o.get("reason", "").strip():
            errors.append(f"{tag}: missing reason.")
        if not any(e in alert_ids or e.split(".")[-1].split("[")[0] in fact_keys for e in o.get("evidence", [])):
            errors.append(f"{tag}: evidence must cite an alert id or a fact key.")

    if buys > fences["cash_available_brl"] + sells + 0.01:
        errors.append(f"Total buys R$ {buys:.2f} exceed cash R$ {fences['cash_available_brl']:.2f} + sells R$ {sells:.2f}.")

    after = _post_allocation(facts, orders)
    for a in facts["allocation"]:
        lo, hi = a["target_pct"]
        new_pct = after[a["class"]] / total * 100
        if a["class"] == "caixa" and after["caixa"] < -0.01:
            errors.append("Cash would end negative.")
        new_brl = after[a["class"]]
        # idle cash can always be invested in Tesouro Selic, so cash must land inside its band
        # (2 pp of slack); the other classes may stay outside if the orders move them toward the band.
        if a["class"] == "caixa" and new_pct > hi + 2:
            errors.append(f"Class 'caixa' would end at {new_pct:.1f}% (R$ {new_brl:,.2f}), above the {hi}% cap: "
                          f"invest at least R$ {new_brl - (hi + 2) / 100 * total:,.2f} more of the cash "
                          f"(Tesouro Selic or CDB pós have no cap besides cash).")
        elif new_pct > hi + 0.05 and not (a["pct"] > hi and new_pct <= a["pct"] + 0.01):
            errors.append(f"Class '{a['class']}' would end at {new_pct:.1f}% (R$ {new_brl:,.2f}), above the {hi}% upper bound: "
                          f"reduce it by at least R$ {new_brl - hi / 100 * total:,.2f} (sell more of it or buy less of it).")
        if new_pct < lo - 0.05 and not (a["pct"] < lo and new_pct >= a["pct"] - 0.01):
            errors.append(f"Class '{a['class']}' would end at {new_pct:.1f}% (R$ {new_brl:,.2f}), below the {lo}% lower bound: "
                          f"add at least R$ {lo / 100 * total - new_brl:,.2f} to it (buy assets of this class or sell less of it).")
    return errors


def allocation_after(facts: dict, orders: list[dict]) -> list[dict]:
    after = _post_allocation(facts, orders)
    total = facts["totals"]["patrimony_brl"]
    return [{"class": a["class"], "label": a["label"], "pct_before": a["pct"],
             "pct_after": round(after[a["class"]] / total * 100, 2), "target_pct": a["target_pct"]}
            for a in facts["allocation"]]


# ------------------------------------------------------------------ letter numbers

def _num(s: str) -> float:
    s = s.strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    return float(s)


def _collect(obj, out: list[float]):
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect(v, out)
    # strings (alert texts, names, dates) are not a source of numbers for the letter


def _g(d: dict, path: str):
    for k in path.split("."):
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


# A number right after one of these words must match that specific fact, not just any number
# in the facts. Example of the bug this catches: "o CDI do período foi de 3,3%" (3,3% is the
# stock return; the CDI was 1,0%). Keys: regex of the label -> (fact paths for %, fact paths for R$).
LABELS = [
    (r"\bCDI\b", ["market.cdi_period_pct", "equities_month.vs_cdi_pp"], ["market.cash_missed_cdi_brl"]),
    (r"\bSelic\b", ["market.selic_pct", "market.selic_decided_pct"], []),
    (r"\b(IPCA|infla[çc][ãa]o)\b", ["market.ipca_april_pct"], []),
    (r"\b(d[óo]lar|c[âa]mbio|PTAX)\b", [], ["market.usd_brl_ptax_base_date", "market.usd_brl_live"]),
    (r"\bpatrim[ôo]nio\b", [], ["totals.patrimony_brl"]),
]
WINDOW = 45  # characters before the number, inside the same sentence


def _bound(facts: dict, paths: list[str]) -> list[float]:
    vals = []
    for p in paths:
        v = _g(facts, p)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            vals.append(float(v))
    return vals


def _label_for(letter: str, start: int):
    """The label closest before the number, in the same sentence and within WINDOW chars."""
    lo = max(0, start - WINDOW)
    chunk = letter[lo:start]
    # a label only covers its own clause: stop at sentence ends, line breaks, ";" and ", "
    cut = max(chunk.rfind(". "), chunk.rfind("\n"), chunk.rfind(";"), chunk.rfind(", "))
    if cut >= 0:
        chunk = chunk[cut + 1:]
    best = None
    for i, (rx, pcts, brls) in enumerate(LABELS):
        for m in re.finditer(rx, chunk, flags=re.I):
            if best is None or m.end() > best[0]:
                best = (m.end(), i)
    if best is None:
        return None
    # another number between the label and this one means the label belongs to that number
    between = chunk[best[0]:]
    if re.search(r"\d", between):
        return None
    return LABELS[best[1]]


def verify_letter_numbers(letter: str, facts: dict, orders: list[dict], extra: list[float] = ()) -> list[str]:
    known: list[float] = []
    _collect(facts, known)
    _collect(orders, known)
    known += list(extra)
    order_amounts = [float(o["amount_brl"]) for o in orders if isinstance(o.get("amount_brl"), (int, float))]
    problems = []
    # product names carry numbers that are not facts ("CDB ... (100% do CDI)"): blank them out
    names = {o.get("asset", "") for o in orders} | {b.get("asset", "") for b in _g(facts, "fences.buy_universe") or []}
    for n in sorted((n for n in names if n and re.search(r"\d", n)), key=len, reverse=True):
        letter = letter.replace(n, " " * len(n))
    letter = re.sub(r"\d+(?:,\d+)?\s?%\s+do\s+CDI", lambda m: " " * len(m.group(0)), letter)

    for m in re.finditer(r"R\$\s?(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)(\s?mil)?", letter):
        v = _num(m.group(1)) * (1000 if m.group(2) else 1)
        tol = 1000 if m.group(2) else max(0.01, v * TOL_BRL_REL)
        lab = _label_for(letter, m.start())
        pool = _bound(facts, lab[2]) if lab and lab[2] else None
        if pool:   # labelled: must match its own fact (or an approved order amount)
            pool = pool + order_amounts
            if not any(abs(v - abs(k)) <= tol for k in pool):
                problems.append(m.group(0).strip())
        elif not any(abs(v - abs(k)) <= max(tol, 1.0) for k in known):
            problems.append(m.group(0).strip())

    for m in re.finditer(r"(-?\d+(?:,\d+)?)\s?%", letter):
        v = abs(_num(m.group(1)))
        lab = _label_for(letter, m.start())
        pool = _bound(facts, lab[1]) if lab and lab[1] else None
        if not any(abs(v - abs(k)) <= TOL_PCT for k in (pool if pool else known)):
            problems.append(m.group(0).strip())
    return sorted(set(problems))
