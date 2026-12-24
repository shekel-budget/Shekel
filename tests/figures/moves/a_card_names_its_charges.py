"""step#4572: each total of the list a balance is ticked against goes under what it is.

**ruling#6568**, and the step's Decision of 2026-12-24.  The list said two totals, by direction
alone, ``payment_*`` and ``deposit_*``.  It says one for each noun it has now: a payment and a
deposit off a card; on a card a charge, a payment (a transfer in) and a refund (any other money
in).  A noun nothing is under is not said, where it was 0 and 0.00.

Every offer keeps its own figures, so each total is added up here from them.  What a page says
moves only where one card's list holds a payment in beside a refund, one amount becoming two.
That is not stated here, so a run on a dump holding one fails on that card's pages.
"""

from collections import defaultdict
from decimal import Decimal

from tests.figures.names import figure_text

_CARDS = """
SELECT a.id FROM budget.accounts a JOIN ref.account_types t ON t.id = a.account_type_id
WHERE t.has_revolving_credit
"""
_GONE = ("payment_count", "payment_total", "deposit_count", "deposit_total")


def expected(figures, records):
    """Return *figures* with each account's settle totals under their nouns."""
    cards = {str(card) for (card,) in records.execute(_CARDS)}
    becomes, offered = {}, defaultdict(list)
    for name, value in figures.items():
        family, *parts = name.split("/")
        if family == "outstanding":
            if parts[1] in _GONE:
                continue
            if parts[2:] == ["settle", "amount"]:
                offer = name.removesuffix("amount")
                noun = _noun(
                    parts[0] in cards, figures[f"{offer}is_income"] == "True",
                    figures[f"{offer}kind"] == "TRANSFER",
                )
                offered[f"outstanding/{parts[0]}/settles/{noun}"].append(Decimal(value))
        becomes[name] = value
    for name, amounts in offered.items():
        becomes[f"{name}/count"] = str(len(amounts))
        becomes[f"{name}/total"] = figure_text(sum(amounts))
    return becomes


def _noun(on_a_card, comes_in, is_a_transfer):
    """Return what the list calls such an offer."""
    if not on_a_card:
        return "DEPOSIT" if comes_in else "PAYMENT"
    if not comes_in:
        return "CHARGE"
    return "PAYMENT" if is_a_transfer else "REFUND"
