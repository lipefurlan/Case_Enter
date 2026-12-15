"""
Builds the facts sheet: every number the letter may use, computed in Python.

The LLM never does arithmetic. It receives this sheet, the alerts and the
fences (what it may buy, what may be sold, size limits) and decides inside them.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import urllib.request
from datetime import date, datetime

from engine.portfolio_parser import Portfolio, parse_portfolio

SNAPSHOT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "market_snapshot.json")
CLASS_LABEL = {"renda_fixa": "Renda fixa", "multimercado": "Multimercado", "acoes": "Ações e fundos de ações", "caixa": "Caixa"}


def load_snapshot() -> dict:
    with open(SNAPSHOT_PATH, encoding="utf-8") as f:
        return json.load(f)


def _d(br: str) -> date:
    return datetime.strptime(br, "%d/%m/%Y").date()


def r2(x: float) -> float:
    return round(x + 0.0, 2)


def brl(x: float) -> str:
    return "R$ " + f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pct_br(x: float) -> str:
    return f"{x:.1f}".replace(".", ",") + "%"


def live_ptax(timeout: float = 4.0) -> dict | None:
    """Today's USD/BRL PTAX from the Central Bank (Olinda API). Shows live data entering the flow."""
    try:
        for back in range(0, 7):
            d = date.fromordinal(date.today().toordinal() - back)
            url = ("https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
                   f"CotacaoDolarDia(dataCotacao=@d)?@d='{d.strftime('%m-%d-%Y')}'&$format=json")
            with urllib.request.urlopen(url, timeout=timeout) as r:
                vals = json.load(r).get("value", [])
            if vals:
                return {"date": d.isoformat(), "sell": vals[-1]["cotacaoVenda"], "source": "BCB Olinda PTAX (live)"}
    except Exception:
        return None
    return None


def parse_risk_profile(text: str) -> str:
    m = re.search(r"Classifica\w+ do Perfil de Investimento:\s*(\w+)", text)
    return m.group(1).strip() if m else "Moderado"


def _suggest_changes(allocation: list[dict], total: float) -> dict:
    """Moves every class into its band with the smallest change, then sends leftover cash to
    renda fixa and ações (up to their upper bounds). Returns net R$ change per class (+ buy, - sell)."""
    now = {a["class"]: a["value_brl"] for a in allocation}
    band = {a["class"]: (a["target_pct"][0] / 100 * total, a["target_pct"][1] / 100 * total) for a in allocation}
    new = dict(now)
    for c in new:
        if c == "caixa":
            continue
        lo, hi = band[c]
        new[c] = min(max(new[c], lo), hi)
    new["caixa"] = total - sum(v for c, v in new.items() if c != "caixa")
    cash_hi = band["caixa"][1]
    for c in ("renda_fixa", "acoes", "multimercado"):
        if new["caixa"] <= cash_hi:
            break
        room = band[c][1] - new[c]
        move = min(room, new["caixa"] - cash_hi)
        new[c] += move
        new["caixa"] -= move
    return {c: r2(new[c] - now[c]) for c in now}


def build_facts(client: dict, files: dict[str, str], with_live: bool = True) -> dict:
    snap = load_snapshot()
    base = date.fromisoformat(snap["base_date"])
    pf: Portfolio = parse_portfolio(files["portfolio_text"])
    profile = parse_risk_profile(files["risk_profile_text"])
    total = pf.total

    prices = {row["Asset"].strip(): row for row in csv.DictReader(io.StringIO(files["profitability_csv"]))}
    divs = {row["ticker"].strip(): {k.strip(): (v or "").strip() for k, v in row.items()}
            for row in csv.DictReader(io.StringIO(files["dividend_csv"]))}

    # ---- allocation by class (base: whole patrimony, cash included)
    by_class = {"renda_fixa": 0.0, "multimercado": 0.0, "acoes": 0.0, "caixa": pf.cash}
    for p in pf.positions:
        by_class[p.asset_class] += p.value
    targets = snap["moderate_targets_pct"]
    allocation = []
    for cls, val in by_class.items():
        lo, hi = targets[cls]
        pct = val / total * 100
        gap_to_low = max(0.0, lo / 100 * total - val)
        excess_over_high = max(0.0, val - hi / 100 * total)
        allocation.append({
            "class": cls, "label": CLASS_LABEL[cls], "value_brl": r2(val), "pct": r2(pct),
            "target_pct": [lo, hi], "status": "below" if pct < lo else "above" if pct > hi else "inside",
            "brl_to_reach_low": r2(gap_to_low), "brl_over_high": r2(excess_over_high),
        })

    # ---- stocks: month return weighted by the real quantities (not an average of 12 tickers)
    stocks = []
    for p in pf.positions:
        if p.kind != "stock":
            continue
        row = prices.get(p.name)
        div = divs.get(p.name, {})
        item = {"ticker": p.name, "value_brl": r2(p.value), "pct_of_total": r2(p.value / total * 100),
                "quantity": p.quantity, "return_since_purchase_pct": p.return_since_purchase_pct,
                "dividend_yield_pct": float(div["dy_percent"]) if div.get("dy_percent") else None,
                "dividend_class": div.get("classification")}
        if row and p.quantity:
            cur, last = float(row["Current price"]), float(row["Last month price"])
            item.update({"price_now": cur, "price_last_month": last,
                         "month_return_pct": r2((cur / last - 1) * 100),
                         "month_pnl_brl": r2(p.quantity * (cur - last)),
                         "value_last_month_brl": r2(p.quantity * last)})
        # a move above 50% in one month is more likely a data problem (e.g. HAPV3: the CSV says +76%,
        # the market moved about +30% in April 2025). Kept out of the totals and charts until validated.
        item["price_needs_validation"] = abs(item.get("month_return_pct") or 0) > 50
        stocks.append(item)
    with_month = [s for s in stocks if "month_pnl_brl" in s and not s["price_needs_validation"]]
    eq_pnl = sum(s["month_pnl_brl"] for s in with_month)
    eq_base = sum(s["value_last_month_brl"] for s in with_month)
    equities_month = {"pnl_brl": r2(eq_pnl), "base_brl": r2(eq_base),
                      "return_pct": r2(eq_pnl / eq_base * 100) if eq_base else None,
                      "vs_cdi_pp": r2(eq_pnl / eq_base * 100 - snap["cdi_period_pct"]) if eq_base else None,
                      "excluded_pending_price_validation": [s["ticker"] for s in stocks if s["price_needs_validation"]],
                      # per stock contribution in R$, for the chart in the client PDF
                      "contributions": sorted(({"ticker": s["ticker"], "pnl_brl": s["month_pnl_brl"],
                                                "return_pct": s["month_return_pct"], "value_brl": s["value_brl"]} for s in with_month),
                                              key=lambda c: c["pnl_brl"], reverse=True)}

    # ---- cash: what it failed to earn at CDI over the period
    cash_missed = pf.cash * snap["cdi_period_pct"] / 100

    # ---- alerts (each one has an id the LLM must cite)
    alerts = []
    cash_pct = pf.cash / total * 100
    if cash_pct > targets["caixa"][1]:
        alerts.append({"id": "cash_high", "severity": "high",
                       "text": f"Caixa em {pct_br(cash_pct)} do patrimônio ({brl(pf.cash)}); alvo até {targets['caixa'][1]}%.",
                       "brl": r2(pf.cash), "brl_above_target": r2(pf.cash - targets["caixa"][1] / 100 * total),
                       "missed_cdi_brl": r2(cash_missed)})
    for p in pf.positions:
        if p.kind == "bond" and p.maturity and _d(p.maturity) < base:
            alerts.append({"id": f"matured:{p.name}", "severity": "high",
                           "text": f"{p.name} venceu em {p.maturity}, mas ainda aparece com {brl(p.value)} na carteira. Confirmar se o valor foi resgatado.",
                           "asset": p.name, "brl": r2(p.value)})
        if p.value / total * 100 > snap["rules"]["max_single_position_pct"]:
            alerts.append({"id": f"concentration:{p.name}", "severity": "medium",
                           "text": f"{p.name} é {pct_br(p.value / total * 100)} do patrimônio (limite {snap['rules']['max_single_position_pct']}%).",
                           "asset": p.name, "brl": r2(p.value),
                           "brl_over_limit": r2(p.value - snap["rules"]["max_single_position_pct"] / 100 * total)})
    stale = [p for p in pf.positions if p.kind == "fund" and p.quote_date
             and (base - _d(p.quote_date)).days > snap["rules"]["stale_quote_days"]]
    if stale:
        alerts.append({"id": "stale_fund_quotes", "severity": "low",
                       "text": f"{len(stale)} fundos têm cota de {stale[0].quote_date}: o retorno deles no mês não pode ser calculado e a carta não deve citá-lo.",
                       "assets": [p.name for p in stale]})
    for s in stocks:
        if s["dividend_class"] in ("no_dividend", "irregular") and profile.lower() == "moderado":
            alerts.append({"id": f"no_dividend:{s['ticker']}", "severity": "medium",
                           "text": f"{s['ticker']} não paga dividendo regular; o perfil Moderado pede ações de empresas consolidadas pagadoras de dividendos.",
                           "asset": s["ticker"], "brl": s["value_brl"]})
        if s["price_needs_validation"]:
            alerts.append({"id": f"price_check:{s['ticker']}", "severity": "medium",
                           "text": f"{s['ticker']} variou {pct_br(s['month_return_pct'])} no mês segundo o CSV de preços, o que não bate com o mercado; ficou fora do resultado das ações até validar o preço.",
                           "asset": s["ticker"]})
        if s["ticker"] in snap["rules"]["ticker_changes"]:
            alerts.append({"id": f"ticker_change:{s['ticker']}", "severity": "low",
                           "text": f"{s['ticker']} hoje negocia como {snap['rules']['ticker_changes'][s['ticker']]}.",
                           "asset": s["ticker"]})

    # ---- fences: what the LLM is allowed to do
    held = {p.name for p in pf.positions}
    max_stock = snap["rules"]["max_single_stock_pct"] / 100 * total
    buy_stocks = []
    for t, d in divs.items():
        if d.get("classification") != "regular" or t not in prices:
            continue
        current = next((s["value_brl"] for s in stocks if s["ticker"] == t), 0.0)
        cur, last = float(prices[t]["Current price"]), float(prices[t]["Last month price"])
        buy_stocks.append({"asset": t, "asset_class": "acoes", "dividend_yield_pct": float(d["dy_percent"]),
                           "month_return_pct": r2((cur / last - 1) * 100), "held": t in held,
                           "max_buy_brl": r2(max(0.0, max_stock - current))})
    buy_stocks.sort(key=lambda x: -x["dividend_yield_pct"])
    sellable = [{"asset": p.name, "asset_class": p.asset_class, "kind": p.kind, "max_sell_brl": r2(p.value)}
                for p in pf.positions]
    fences = {
        "buy_universe": [{"asset": x["name"], "asset_class": x["asset_class"], "note": x["note"],
                          "max_buy_brl": None} for x in snap["fixed_income_products"]] + buy_stocks,
        "sellable_positions": sellable,
        "cash_available_brl": r2(pf.cash),
        # how much each class can move (in R$) and still land inside its band
        "class_room": {a["class"]: {
            "now_brl": a["value_brl"],
            "band_brl": [r2(a["target_pct"][0] / 100 * total), r2(a["target_pct"][1] / 100 * total)],
            "change_to_enter_band_brl": [r2(a["target_pct"][0] / 100 * total - a["value_brl"]),
                                         r2(a["target_pct"][1] / 100 * total - a["value_brl"])],
        } for a in allocation},
        # a feasible target the LLM can aim at: net R$ change per class (Python does the arithmetic,
        # the LLM picks the assets and the reasons)
        "suggested_class_change_brl": _suggest_changes(allocation, total),
        "rules": [
            f"Buy only assets listed in buy_universe. Stocks must be regular dividend payers (already filtered).",
            f"No single stock above {snap['rules']['max_single_stock_pct']}% of total patrimony (max_buy_brl already accounts for current holdings).",
            "Total buys cannot exceed cash_available_brl plus the proceeds of the sells you recommend.",
            "After the orders, every asset class must stay inside its target band, unless it already was outside and the orders move it toward the band.",
            "Sells cannot exceed max_sell_brl of the position.",
            "Moves should be gradual: the profile asks to avoid abrupt moves. Prefer a few clear orders (at most 6).",
            "Every order must cite at least one alert id or fact that justifies it.",
        ],
    }

    facts = {
        "client": {"id": client["id"], "name": client["name"], "first_name": client["name"].split()[0],
                   "advisor": client["advisor_name"], "risk_profile": profile},
        "dates": {"base_date": snap["base_date"], "period": snap["period"]["label_pt"],
                  "letter_month": snap["letter_month_pt"], "statement_date": pf.statement_date,
                  "macro_report_date": snap["macro_report_date"]},
        "totals": {"patrimony_brl": r2(total), "invested_brl": r2(pf.invested), "cash_brl": r2(pf.cash),
                   "cash_pct": r2(cash_pct)},
        "allocation": allocation,
        "equities_month": equities_month,
        "stocks": stocks,
        "funds": [{"name": p.name, "asset_class": p.asset_class, "value_brl": r2(p.value),
                   "pct_of_total": r2(p.value / total * 100),
                   "return_since_purchase_pct": p.return_since_purchase_pct, "quote_date": p.quote_date}
                  for p in pf.positions if p.kind == "fund"],
        "bonds": [{"name": p.name, "value_brl": r2(p.value), "invested_brl": p.invested, "rate": p.rate,
                   "purchase_date": p.purchase_date, "maturity": p.maturity}
                  for p in pf.positions if p.kind == "bond"],
        "market": {"cdi_period_pct": snap["cdi_period_pct"], "ipca_april_pct": snap["ipca_april_pct"],
                   "selic_pct": snap["selic_on_base_date_pct"],
                   "selic_decided_pct": snap["selic_decided_on_base_date_pct"],
                   "usd_brl_ptax_base_date": snap["usd_brl_ptax_base_date"],
                   "cash_missed_cdi_brl": r2(cash_missed),
                   "sources": snap["sources"]},
        "alerts": alerts,
        "fences": fences,
    }
    if with_live:
        facts["market"]["usd_brl_live"] = live_ptax()
    return facts
