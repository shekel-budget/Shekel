"""Every line of the worked-out ledger: ``line/<chart account>/<day>/<payday>``.

A line has no id of its own, and one chart account can hold several on one day in one paycheck.
So a figure is every amount there, smallest first: a counted set by content, in which a line that
is gained, lost or changed by a cent shows.  The payday is the paycheck the line's record is
budgeted in; an opening or a correction names none and reads ``no-paycheck``.
"""

from collections import defaultdict
from collections.abc import Iterator
from datetime import date

from app.services.balance_at import BalanceContext
from app.services.ledger_lines import ChartKey, worked_out_lines
from tests.figures.names import figure_text
from tests.figures.owners import Owner, paydays

_NO_PAYCHECK = "no-paycheck"


def read(owner: Owner) -> "Iterator[tuple[tuple[str, date, date | str], str]]":
    """Yield the amounts on each chart account on each day in each paycheck, as one text.

    The ledger holds a credit card's plans on their dates, past and to come, so a day after
    today is read too.
    """
    ctx = BalanceContext.build(owner.user_id)
    payday_of = paydays(ctx)
    amounts = defaultdict(list)
    for line in worked_out_lines(ctx):
        budgeted_in = (
            _NO_PAYCHECK if line.budgeted_period_id is None
            else payday_of[line.budgeted_period_id]
        )
        amounts[chart_name(line.key), line.entry_date, budgeted_in].append(line.amount)
    for parts, several in amounts.items():
        yield parts, ", ".join(figure_text(amount) for amount in sorted(several))


def chart_name(key: ChartKey) -> str:
    """Return a chart account's part of a name: its kind, its class and the record behind it.

    The record is an account or a category.  One of the owner's own buckets has none.
    """
    parts = [key.kind.value, key.ledger_class.value]
    if key.record_id is not None:
        parts.append(str(key.record_id))
    return "-".join(parts)
