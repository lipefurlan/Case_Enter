"""Run from web-app/backend:  python -m pytest tests -q   (or: python tests/test_verify.py)"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dao.client_dao import ClientDAO  # noqa: E402
from engine.facts import build_facts  # noqa: E402
from engine.verify import verify_letter_numbers, verify_orders  # noqa: E402

_d = ClientDAO()
FACTS = build_facts(_d.get_client("albert-da-silva").model_dump(),
                    _d.get_client_files("albert-da-silva"), with_live=False)


def test_cdi_with_the_stock_return_is_rejected():
    # 3,3% exists in the facts (an old stock return), but it is not the CDI of the period (1,0%)
    letter = "Suas ações renderam 3,3% no mês. O CDI do período foi de 3,3%."
    assert "3,3%" in verify_letter_numbers(letter, FACTS, [])


def test_right_cdi_passes():
    letter = "O CDI do período foi de 1,0%."
    assert verify_letter_numbers(letter, FACTS, []) == []


def test_selic_must_be_the_selic():
    assert verify_letter_numbers("A Selic está em 14,25% ao ano.", FACTS, []) == []
    assert "14,75%" not in verify_letter_numbers("A Selic subiu para 14,75%.", FACTS, [])
    assert "24,9%" in verify_letter_numbers("A Selic está em 24,9% ao ano.", FACTS, [])


def test_patrimony_must_be_the_patrimony():
    assert verify_letter_numbers("Seu patrimônio é de R$ 386.858,82.", FACTS, []) == []
    assert "R$ 74.672,62" in verify_letter_numbers("Seu patrimônio é de R$ 74.672,62.", FACTS, [])


def test_unlabelled_numbers_still_checked_against_all_facts():
    assert verify_letter_numbers("O caixa de R$ 74.672,62 ficou parado.", FACTS, []) == []
    assert "R$ 12.345,67" in verify_letter_numbers("Você ganhou R$ 12.345,67.", FACTS, [])


def test_order_amounts_come_from_orders():
    orders = [{"action": "buy", "asset": "Tesouro Selic", "amount_brl": 40000, "reason": "x", "evidence": ["cash_high"]}]
    assert verify_letter_numbers("Comprar Tesouro Selic: R$ 40.000,00.", FACTS, orders) == []
    assert verify_orders(FACTS, orders)  # alone it does not bring the classes into the band


def test_order_amount_next_to_cdi_product_passes():
    # "100% do CDI" is part of the product name and R$ 20.000,00 is an approved order amount
    orders = [{"action": "buy", "asset": "CDB pós-fixado de banco grande (100% do CDI)", "amount_brl": 20000,
               "reason": "x", "evidence": ["cash_high"]}]
    letter = "Comprar CDB pós-fixado de banco grande (100% do CDI) no valor de R$ 20.000,00, que rende 100% do CDI."
    assert verify_letter_numbers(letter, FACTS, orders) == []
    assert "R$ 21.000,00" in verify_letter_numbers(letter.replace("20.000", "21.000"), FACTS, orders)


def test_label_does_not_cross_a_comma():
    # "patrimônio" belongs to the 19,3%, not to the cash that failed to earn
    total = FACTS["totals"]["patrimony_brl"]
    letter = f"O caixa representa parte do seu patrimônio, e essa quantia deixou de render R$ 746,73 em comparação ao CDI."
    facts = dict(FACTS); facts["market"] = dict(FACTS["market"], cash_missed_cdi_brl=746.73)
    assert verify_letter_numbers(letter, facts, []) == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
