"""The owner types a balance today, a dollar above what is recorded, for an account that earns.

Its recorded money is a dollar higher from today on.  With growth it is higher by another amount,
since what is typed takes the place of the growth so far and earns from today, so this shows which
of its two balances was read.  It speaks for ``cash`` alone: stating the other would be working
out the growth a second time.

Which account earns is asked of the records.  Told from the two balances read, a reader that took
one for the other would seem to have none.
"""

from datetime import date
from decimal import Decimal

from tests.figures.readings import last_day_read, of_families, raise_by

_DOLLAR = Decimal(1)

#: Every account that earns interest, at a rate that is more than nothing.
_EARN = """
SELECT a.id FROM budget.accounts a
JOIN ref.account_types k ON k.id = a.account_type_id AND k.has_interest
JOIN budget.interest_params i ON i.account_id = a.id AND i.apy > 0
ORDER BY a.id
"""
_TYPED = """
INSERT INTO budget.account_anchor_history (account_id, anchor_balance, observed_on, recorded_on)
VALUES (%(account)s, %(balance)s, %(day)s, %(day)s)
"""


def planted(figures, records):
    """Type it for the first such account the grid can show."""
    today = last_day_read(figures)
    for (account,) in records.execute(_EARN):
        recorded = figures.get(f"cash/{account}/each-day/{today}")
        if recorded is None:
            continue
        records.execute(
            _TYPED, {"account": account, "balance": Decimal(recorded) + _DOLLAR, "day": today})
        becomes = of_families(figures, "cash")
        raise_by(becomes, _DOLLAR, *(
            name for name in becomes if name.startswith(f"cash/{account}/")
            and date.fromisoformat(name.rpartition("/")[2]) >= today
        ))
        return becomes
    return None
