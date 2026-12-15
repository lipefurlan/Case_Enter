"""
Last resort when the LLM keeps missing the arithmetic after 3 tries: keep the assets and the
reasons it chose, and resize its orders so each class lands on the feasible target that facts.py
computed (fences.suggested_class_change_brl). Every change is listed so the advisor sees it.
"""
from __future__ import annotations

import copy


def _cls(facts: dict) -> dict[str, str]:
    m = {b["asset"]: b["asset_class"] for b in facts["fences"]["buy_universe"]}
    m.update({s["asset"]: s["asset_class"] for s in facts["fences"]["sellable_positions"]})
    return m


def fit_orders(facts: dict, orders: list[dict]) -> tuple[list[dict], list[str]]:
    fx = facts["fences"]
    target = fx["suggested_class_change_brl"]
    cls = _cls(facts)
    buy = {b["asset"]: b for b in fx["buy_universe"]}
    sell = {s["asset"]: s for s in fx["sellable_positions"]}
    out = copy.deepcopy(orders)
    notes: list[str] = []

    def net(c):
        n = 0.0
        for o in out:
            if cls.get(o["asset"]) != c or not o.get("amount_brl"):
                continue
            n += o["amount_brl"] if o["action"] == "buy" else -o["amount_brl"] if o["action"] == "sell" else 0
        return n

    def cap(o):
        if o["action"] == "buy":
            m = buy[o["asset"]].get("max_buy_brl")
            return float("inf") if m is None else m
        return sell[o["asset"]]["max_sell_brl"]

    for c, t in target.items():
        if c == "caixa":
            continue
        gap = round(t - net(c), 2)
        if abs(gap) < 500:
            continue
        before = gap
        # grow the class: bigger buys first, then smaller sells, then a new buy
        if gap > 0:
            for o in [o for o in out if cls.get(o["asset"]) == c and o["action"] == "buy"]:
                add = min(gap, cap(o) - o["amount_brl"])
                if add > 0:
                    o["amount_brl"] = round(o["amount_brl"] + add, 2); o["adjusted_by_python"] = True; gap -= add
            for o in [o for o in out if cls.get(o["asset"]) == c and o["action"] == "sell"]:
                cut = min(gap, o["amount_brl"])
                if cut > 0:
                    o["amount_brl"] = round(o["amount_brl"] - cut, 2); o["adjusted_by_python"] = True; gap -= cut
            used = {o["asset"] for o in out}
            for b in fx["buy_universe"]:
                if gap <= 0.5:
                    break
                if b["asset_class"] != c or b["asset"] in used:
                    continue
                m = b.get("max_buy_brl")
                amt = gap if m is None else min(gap, m)
                if amt <= 0:
                    continue
                out.append({"action": "buy", "asset": b["asset"], "amount_brl": round(amt, 2),
                            "reason": "Completa a alocação desta classe para chegar à faixa do seu perfil.",
                            "evidence": [c], "adjusted_by_python": True})
                gap -= amt
        # shrink the class: smaller buys first, then bigger sells
        else:
            gap = -gap
            for o in [o for o in out if cls.get(o["asset"]) == c and o["action"] == "buy"]:
                cut = min(gap, o["amount_brl"])
                o["amount_brl"] = round(o["amount_brl"] - cut, 2); o["adjusted_by_python"] = True; gap -= cut
            for o in [o for o in out if cls.get(o["asset"]) == c and o["action"] == "sell"]:
                add = min(gap, cap(o) - o["amount_brl"])
                if add > 0:
                    o["amount_brl"] = round(o["amount_brl"] + add, 2); o["adjusted_by_python"] = True; gap -= add
            gap = -gap
        notes.append(f"{c}: ajuste de R$ {before - gap:,.2f} no tamanho das ordens".replace(",", "X").replace(".", ",").replace("X", "."))
    out = [o for o in out if o["action"] == "review" or (o.get("amount_brl") or 0) > 0.5]
    return out, notes
