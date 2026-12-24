"""The owner types a balance today, a dollar above what is recorded, for an account that earns.

Its recorded money is a dollar higher from today on.  With growth it is higher by another amount,
since what is typed takes the place of the growth so far and earns from today, so this shows which
of its two balances was read.  It speaks for ``cash`` alone: stating the other would be working
out the growth a second time.
"""

from datetime import date
from decimal import Decimal

from tests.figures.names import family_of
from tests.figures.readings import last_day_read, of_families, raise_by

_DOLLAR = Decimal(1)

_TYPED = """
INSERT INTO budget.account_anchor_history (account_id, anchor_balance, observed_on, recorded_on)
VALUES (%(account)s, %(balance)s, %(day)s, %(day)s)
"""


def planted(figures, records):
    """Type it for the first account whose balance with growth parts from its recorded money."""
    today = last_day_read(figures)
    from_today = {}
    for name in figures:
        if family_of(name) != "cash":
            continue
        _, account, _, day = name.split("/")
        if date.fromisoformat(day) >= today:
            from_today.setdefault(account, {})[name] = figures[f"balance/{account}/{day}"]
    for account, with_growth in from_today.items():
        if all(figures[name] == grown for name, grown in with_growth.items()):
            continue
        recorded = Decimal(figures[f"cash/{account}/each-day/{today}"])
        records.execute(
            _TYPED, {"account": account, "balance": recorded + _DOLLAR, "day": today})
        becomes = of_families(figures, "cash")
        raise_by(becomes, _DOLLAR, *with_growth)
        return becomes
    return None
