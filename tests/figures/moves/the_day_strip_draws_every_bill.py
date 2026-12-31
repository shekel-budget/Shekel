"""step#4602: the dashboard's day strip draws every bill, and Spending names the owner's cards.

No balance or forecast moves, and no report's amount.  What moves:

1. **The dashboard's page** (ruling#7060, and the step's Decision on it): the strip of the current
   paycheck drew the first three bills due on a day, by name, and counted the rest.  It draws them
   all, each with its amount, or with what was spent of it and its amount.  The bills stand in the
   order they did, so on a day with more than three the rest are new, after the third.
2. **Spending** (ruling#7061, ruling#7096 and the Decisions on them): each window's report names
   the cards it is of beside checking, in the order the owner keeps them, or ``none``, and any
   other account that paid for something in it, which is ``none``.

Not stated here, so a run on a dump holding one fails: an item of a card's dated by the last
balance typed for that card while its paycheck has not started, which the card's list now offers
(ruling#7062); and a bill paid from an account that is not its own, which that account's grid now
draws and Spending now names (ruling#7096).
"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from itertools import chain
from zoneinfo import ZoneInfo

from tests.figures.names import BETWEEN
from tests.figures.strip import bills_of_the_strip

_CARDS = """
SELECT a.id, a.name FROM budget.accounts a
JOIN ref.account_types t ON t.id = a.account_type_id
JOIN budget.accounts checking ON checking.user_id = a.user_id AND checking.id = %(checking)s
WHERE t.has_revolving_credit AND a.is_active ORDER BY a.sort_order, a.id
"""
#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
#: The dashboard, and the part of it that is asked for alone.
_PAGES = ("page/dashboard", "page/dashboard/pulse")
#: How many of a day's bills the strip drew.
_DREW = 3


def expected(figures, records):
    """Return *figures* with the cards named on Spending, and every bill of the strip drawn."""
    reports = [
        name.removesuffix("account_id") for name in figures
        if name.startswith("spending/") and name.endswith("/scope/account_id")
    ]
    [checking] = {figures[f"{report}account_id"] for report in reports}
    cards = records.execute(_CARDS, {"checking": checking}).fetchall()
    named = "; ".join(called for _, called in cards) or "none"
    days = _bills_by_day(figures, records, int(checking))
    return {
        **figures,
        **{f"{report}beside_names": "none" for report in reports},
        **{f"{report}card_names": named for report in reports},
        **{page: _redrawn(figures[page], days) for page in _PAGES},
    }


def _bills_by_day(figures, records, checking):
    """Return each day's unpaid bills in the strip's order, a bill as the amounts it says."""
    days = defaultdict(list)
    today = datetime.now(_OWNERS_CLOCK).date()
    for plan, called, due in bills_of_the_strip(records, checking, today):
        planned, spent = (figures.get(f"plan/{plan}/{of}") for of in ("budgeted", "spent"))
        # A plan of another scenario has no figure, and one with nothing to pay is not drawn.
        if planned is None or (spent is None and not Decimal(planned)):
            continue
        days[due].append((called, [amount for amount in (spent, planned) if amount is not None]))
    return [
        [says for _, says in sorted(days[day], key=lambda bill: bill[0])] for day in sorted(days)
    ]


def _redrawn(page, days):
    """Return the amounts of *page* with every bill of *days* where the first of each were.

    Raises:
        ValueError: The strip is not on the page once, so where it stands is not known.
    """
    drew, draws = (
        list(chain.from_iterable(says for day in days for says in day[:most]))
        for most in (_DREW, None)
    )
    if drew == draws:
        return page
    said = page.split(BETWEEN)
    stands = [at for at in range(len(said)) if said[at:at + len(drew)] == drew]
    if len(stands) != 1:
        raise ValueError(f"the day strip stands on the page {len(stands)} times, not once")
    [at] = stands
    return BETWEEN.join([*said[:at], *draws, *said[at + len(drew):]])
