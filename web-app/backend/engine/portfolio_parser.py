"""
Reads the XP portfolio statement (text exported from the PDF) into a structured model.

No ticker or fund name is hardcoded: stocks are found by their ticker pattern,
funds by their fund-type suffix, and the class of each fund comes from that suffix
(FIRF -> fixed income, FIM -> multi-market, FIA -> equities).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict

TICKER = re.compile(r"^[A-Z]{4}\d{1,2}$")
MONEY = re.compile(r"^R\$\s?[\d.,]+$")
PCT = re.compile(r"^-?[\d.,]+%$")
DATE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
FUND_HINT = re.compile(r"\b(FIC|FIRF|FIM|FIA|FII|FI)\b")


def parse_number(raw: str) -> float:
    """Parses '386,858.82', '83.267,36', '43,5%', '-41,7%' or '8.91%' into a float."""
    s = raw.replace("R$", "").replace("%", "").strip().replace(" ", "")
    neg = s.startswith("-")
    s = s.lstrip("-")
    last_sep = max(s.rfind(","), s.rfind("."))
    if last_sep == -1:
        val = float(s)
    else:
        decimals = s[last_sep + 1:]
        int_part = re.sub(r"[.,]", "", s[:last_sep])
        if len(decimals) in (1, 2):          # last separator is the decimal one
            val = float(f"{int_part or 0}.{decimals}")
        else:                                # thousands separator only
            val = float(re.sub(r"[.,]", "", s))
    return -val if neg else val


def fund_class(name: str) -> str:
    n = name.upper()
    if "FIA" in n.split():
        return "acoes"
    if "FIRF" in n.split() or " DI " in f" {n} ":
        return "renda_fixa"
    if "FIM" in n.split():
        return "multimercado"
    return "multimercado"


@dataclass
class Position:
    name: str
    asset_class: str            # acoes | renda_fixa | multimercado
    kind: str                   # stock | fund | bond
    value: float                # market value in R$
    return_since_purchase_pct: float | None = None
    quantity: float | None = None
    avg_price: float | None = None
    last_price: float | None = None
    invested: float | None = None
    purchase_date: str | None = None
    quote_date: str | None = None
    rate: str | None = None
    maturity: str | None = None


@dataclass
class Portfolio:
    client_line: str
    total: float
    invested: float
    cash: float
    advisor_code: str | None
    advisor_name: str | None
    statement_date: str | None
    positions: list[Position] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def parse_portfolio(text: str) -> Portfolio:
    lines = [l.strip() for l in text.splitlines() if l.strip()]

    # Totals: the first three money values after "Saldo Disponível"
    i = next(k for k, l in enumerate(lines) if l.lower().startswith("saldo dispon"))
    money_after = [parse_number(l) for l in lines[i + 1:i + 8] if MONEY.match(l)][:3]
    total, invested, cash = money_after

    def after(label: str) -> str | None:
        for k, l in enumerate(lines):
            if l.lower() == label.lower() and k + 1 < len(lines):
                return lines[k + 1]
        return None

    stamp = next((l for l in lines if l.startswith("Conta:")), "")
    m = re.search(r"(\d{2}/\d{2}/\d{4})", stamp)

    pf = Portfolio(
        client_line=lines[0],
        total=total, invested=invested, cash=cash,
        advisor_code=after("Código do Assessor"),
        advisor_name=after("Nome do assessor"),
        statement_date=m.group(1) if m else None,
    )

    # Stocks: ticker, value, allocation, return since purchase
    stocks: list[Position] = []
    for k, l in enumerate(lines):
        if TICKER.match(l) and k + 3 < len(lines) and MONEY.match(lines[k + 1]):
            stocks.append(Position(
                name=l, asset_class="acoes", kind="stock",
                value=parse_number(lines[k + 1]),
                return_since_purchase_pct=parse_number(lines[k + 3]),
            ))

    # Stock details block: date, avg price, last price, quantity, in the same order
    k = next((k for k, l in enumerate(lines) if l.lower().startswith("qtd. total")), None)
    if k is not None:
        rows = lines[k + 1:k + 1 + 4 * len(stocks)]
        for j, st in enumerate(stocks):
            date, avg, last, qty = rows[4 * j:4 * j + 4]
            st.purchase_date = date
            st.avg_price = parse_number(avg)
            st.last_price = parse_number(last)
            st.quantity = parse_number(qty)
    pf.positions.extend(stocks)

    # Funds: a name with a fund-type word; its numbers come right after it,
    # or right before it when the statement prints the name last.
    funds: list[Position] = []
    for k, l in enumerate(lines):
        if not FUND_HINT.search(l) or MONEY.match(l):
            continue
        if k + 3 < len(lines) and MONEY.match(lines[k + 1]):
            val, ret = lines[k + 1], lines[k + 3]
        elif k >= 3 and MONEY.match(lines[k - 3]):
            val, ret = lines[k - 3], lines[k - 1]
        else:
            continue
        funds.append(Position(
            name=l, asset_class=fund_class(l), kind="fund",
            value=parse_number(val), return_since_purchase_pct=parse_number(ret),
        ))

    # Fund details: groups of (date, invested, net value, quote date) under each header,
    # matched to funds by their net value.
    details = []
    for k, l in enumerate(lines):
        if l == "Data da cota":
            j = k + 1
            while j + 3 < len(lines) and DATE.match(lines[j]) and MONEY.match(lines[j + 1]):
                details.append((lines[j], parse_number(lines[j + 1]), parse_number(lines[j + 2]), lines[j + 3]))
                j += 4
    for f in funds:
        match = min(details, key=lambda d: abs(d[2] - f.value), default=None)
        if match and abs(match[2] - f.value) / f.value < 0.02:
            f.purchase_date, f.invested, _, f.quote_date = match
    pf.positions.extend(funds)

    # Fixed income bonds (CDB, LCI, LCA, debentures)
    for k, l in enumerate(lines):
        if re.match(r"^(CDB|LCI|LCA|LC|DEB|CRI|CRA)\b", l):
            vals = [x for x in lines[k + 1:k + 8] if MONEY.match(x)]
            bond = Position(name=l, asset_class="renda_fixa", kind="bond",
                            value=parse_number(vals[0]) if vals else 0.0,
                            invested=parse_number(vals[1]) if len(vals) > 1 else None)
            rate_k = next((j for j in range(k, len(lines)) if re.match(r"^(IPC-?A|CDI|PRÉ|PRE|SELIC)\b", lines[j])), None)
            if rate_k is not None:
                bond.rate = lines[rate_k]
                dates = [x for x in lines[rate_k + 1:rate_k + 4] if DATE.match(x)]
                if len(dates) >= 2:
                    bond.purchase_date, bond.maturity = dates[0], dates[1]
            pf.positions.append(bond)

    return pf
