"""A card's credit limit is a dollar higher.

Its page says the new limit, a dollar more left of it, and the share of it used worked again.
A card with no terms states no limit: there ``card_charge`` moves the page.
"""

from decimal import ROUND_HALF_UP, Decimal

from tests.figures.names import figure_text
from tests.figures.readings import of_families, raise_by

_DOLLAR = Decimal(1)

#: The terms of each card that state a limit, the newest first: their id, the card, the day they
#: begin and the limit.
_TERMS = """
SELECT id, account_id, effective_date, credit_limit FROM budget.credit_card_params
WHERE credit_limit IS NOT NULL ORDER BY account_id, effective_date DESC
"""
_LIMIT = "UPDATE budget.credit_card_params SET credit_limit = credit_limit + %s WHERE id = %s"


def planted(figures, records):
    """Raise the limit of the first card whose page shows one."""
    for terms, card, begin, limit in records.execute(_TERMS):
        used = f"card/{card}/credit_used"
        if (
            f"{used}/limit" not in figures or begin.isoformat() > figures[f"card/{card}/owed_on"]
        ):
            continue
        becomes = of_families(figures, "card")
        raise_by(becomes, _DOLLAR, f"{used}/limit", f"{used}/left")
        percent = 100 * Decimal(figures[f"{used}/owed"]) / (limit + _DOLLAR)
        becomes[f"{used}/percent"] = figure_text(
            min(max(percent, Decimal(0)), Decimal(100)).quantize(Decimal("0.01"), ROUND_HALF_UP),
        )
        records.execute(_LIMIT, (_DOLLAR, terms))
        return becomes
    return None
