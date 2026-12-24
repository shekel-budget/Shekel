"""A card's credit limit is a dollar higher, or is stated where its terms had left it out.

Its page says the new limit, what is left of it and the share of it used, worked again.  A card
with no terms has no limit to state: there ``card_charge`` moves the page.
"""

from decimal import ROUND_HALF_UP, Decimal

from tests.figures.names import figure_text
from tests.figures.readings import of_families

_DOLLAR = Decimal(1)
#: What is stated where the terms state no limit.
_STATED = Decimal(1000)

#: The terms of every card, the newest first: their id, the card, the day they begin, which a
#: card's starting terms do not have, and the limit, which any can leave out.
_TERMS = """
SELECT id, account_id, effective_date, credit_limit FROM budget.credit_card_params
ORDER BY account_id, effective_date DESC NULLS LAST
"""
_LIMIT = "UPDATE budget.credit_card_params SET credit_limit = %s WHERE id = %s"


def planted(figures, records):
    """Change the limit in force on the day the first card with terms says what it owes."""
    for terms, card, begin, limit in records.execute(_TERMS):
        page = f"card/{card}"
        if begin is not None and begin.isoformat() > figures[f"{page}/owed_on"]:
            continue
        becomes = of_families(figures, "card")
        if limit is None:
            del becomes[f"{page}/credit_used"]
            limit = _STATED
        else:
            limit += _DOLLAR
        owed = Decimal(figures[f"{page}/owed"])
        percent = min(max(100 * owed / limit, Decimal(0)), Decimal(100))
        for figure, value in {
            "limit": limit, "owed": owed, "left": limit - owed,
            "percent": percent.quantize(Decimal("0.01"), ROUND_HALF_UP),
        }.items():
            becomes[f"{page}/credit_used/{figure}"] = figure_text(value)
        records.execute(_LIMIT, (limit, terms))
        return becomes
    return None
