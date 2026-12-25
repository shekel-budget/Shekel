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

_CARDS = """
SELECT a.id, a.name FROM budget.accounts a
JOIN ref.account_types t ON t.id = a.account_type_id
JOIN budget.accounts checking ON checking.user_id = a.user_id AND checking.id = %(checking)s
WHERE t.has_revolving_credit AND a.is_active ORDER BY a.sort_order, a.id
"""
#: Each unpaid bill of the paycheck *today* is in, with the day it is due: a row of checking's or
#: of a card's, and a transfer out of checking.  One nobody dated is due on its payday, or the day
#: it came onto its card where that is later; a one-off transfer with no day is due on none.
_BILLS = """
WITH paycheck AS (
    SELECT p.id, p.start_date FROM budget.pay_periods p
    JOIN budget.accounts checking ON checking.user_id = p.user_id AND checking.id = %(checking)s
    WHERE p.start_date <= %(today)s ORDER BY p.start_date DESC LIMIT 1
)
SELECT 'row-' || t.id, t.name, coalesce(t.due_date, greatest(p.start_date, t.on_card_from))
FROM budget.transactions t
JOIN paycheck p ON p.id = t.pay_period_id
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN ref.statuses s ON s.id = t.status_id
WHERE NOT t.is_deleted AND k.name = 'Expense' AND s.name = 'Projected'
    AND t.account_id = ANY(%(accounts)s)
UNION ALL
SELECT 'transfer-' || x.id || '-on-' || x.from_account_id, 'Transfer to ' || a.name,
    coalesce(x.due_date, CASE WHEN x.transfer_template_id IS NOT NULL
                              THEN greatest(p.start_date, x.on_card_from) END)
FROM budget.transfers x
JOIN paycheck p ON p.id = x.pay_period_id
JOIN budget.accounts a ON a.id = x.to_account_id
JOIN ref.statuses s ON s.id = x.status_id
WHERE NOT x.is_deleted AND s.name = 'Projected' AND x.from_account_id = %(checking)s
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
    days = _bills_by_day(figures, records, int(checking), [card for card, _ in cards])
    return {
        **figures,
        **{f"{report}beside_names": "none" for report in reports},
        **{f"{report}card_names": named for report in reports},
        **{page: _redrawn(figures[page], days) for page in _PAGES},
    }


def _bills_by_day(figures, records, checking, cards):
    """Return each day's unpaid bills in the strip's order, a bill as the amounts it says."""
    days = defaultdict(list)
    for plan, called, due in records.execute(_BILLS, {
        "checking": checking, "accounts": [checking, *cards],
        "today": datetime.now(_OWNERS_CLOCK).date(),
    }):
        planned, spent = (figures.get(f"plan/{plan}/{of}") for of in ("budgeted", "spent"))
        # A plan of another scenario has no figure, and one with nothing to pay is not drawn.
        if due is None or planned is None or (spent is None and not Decimal(planned)):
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
