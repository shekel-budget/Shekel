"""step#6129: a form sets money aside for spending nobody has planned, his real average on it.

By ruling#7565 (he types the amount, his average beside it) and ruling#7573 (the form he
picked).  The version before has no such page.  It says the average, then what was recorded on
each expense that average is made of, largest first.

**The average** is what was recorded on his one-time expenses in each finished paycheck of the
last year, over the number of those paychecks, by the step's Decision "Your average is what your
one-time expenses really came to in each finished paycheck over the last year, and you can leave
out any that were paid back".  None is left out yet: what lets him say so is new with the page.

**No other figure moves.**  Nothing is set aside until he fills the form in.

Not stated here, so a run on a dump holding one fails on that page: an expense or a category
whose name holds an amount, and an owner whose settings name no account for the grid to open on.
"""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from tests.figures.names import figures_text, plan_name

#: Each paycheck that has ended, that began in the last year and after the books of the account
#: his grid opens on, which the money is set aside on.
_FINISHED = """
SELECT paycheck.id FROM (
    SELECT id, user_id, start_date,
        lead(start_date) OVER (PARTITION BY user_id ORDER BY start_date) AS next_payday
    FROM budget.pay_periods
) paycheck
JOIN auth.user_settings his ON his.user_id = paycheck.user_id
WHERE his.default_grid_account_id IS NOT NULL AND paycheck.next_payday <= %(today)s
AND paycheck.start_date >= %(today)s::date - interval '12 months'
AND paycheck.start_date > budget.account_books_opened_on(his.default_grid_account_id)
"""
#: Each expense of those paychecks that does not repeat, on that account or on a card, and whether
#: it is still open.  A card's own interest and fees are none of them.
_BOUGHT_ONCE = """
SELECT t.id, s.name = 'Projected' FROM budget.transactions t
JOIN ref.statuses s ON s.id = t.status_id
JOIN ref.transaction_types k ON k.id = t.transaction_type_id
JOIN budget.accounts a ON a.id = t.account_id
JOIN ref.account_types y ON y.id = a.account_type_id
JOIN auth.user_settings his ON his.user_id = t.user_id
WHERE t.pay_period_id = ANY(%(finished)s) AND k.name = 'Expense'
AND (a.id = his.default_grid_account_id OR y.has_revolving_credit)
AND NOT EXISTS (
    SELECT FROM budget.recurrence_rules r WHERE r.transaction_template_id = t.template_id)
AND NOT EXISTS (
    SELECT FROM budget.card_items c WHERE c.transaction_template_id = t.template_id)
"""
#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
_THE_FORM = "page/templates/unplanned/new"


def expected(figures, records):
    """Return *figures* with what the new form says."""
    today = datetime.now(_OWNERS_CLOCK).date()
    finished = [paycheck for (paycheck,) in records.execute(_FINISHED, {"today": today})]
    spent = sorted((
        _spent_on(row, is_open, figures)
        for row, is_open in records.execute(_BOUGHT_ONCE, {"finished": finished})
    ), reverse=True)
    if not finished:
        return {**figures, _THE_FORM: "no amount"}
    average = (sum(spent, Decimal(0)) / len(finished)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP,
    )
    return {**figures, _THE_FORM: figures_text([average, *filter(None, spent)])}


def _spent_on(row, is_open, figures):
    """Return what was spent on *row*, as the version before says it: what its bank lines took.

    An envelope with purchases says it whether or not it is closed.  Of anything else, one still
    open has had nothing spent on it, and one closed counts what was recorded.
    """
    plan = f"plan/{plan_name(row)}"
    unsaid = "0" if is_open else figures[f"{plan}/counts"]
    return Decimal(figures.get(f"{plan}/spent", unsaid))
