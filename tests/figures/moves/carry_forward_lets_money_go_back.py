"""step#6530: Carry Forward's window says an expense set to go back closes and carries nothing.

No balance, grid cell, ledger line or report moves until the button is pressed.  What moves is
what the window says it will do, on the paychecks it can be pressed on, with each open envelope
the update sets to go back to checking: the ones named Gas and Groceries (**ruling#6448**).  The
window's words are **ruling#6635**'s.

1. **Its line** says what was spent, and what stays in checking where anything does.  It no
   longer says what this paycheck's envelope goes from and to, or what a spent one was planned at.
2. **It is listed first**, before the envelopes that carry over.  Each group is in the order its
   items were made, as the one list was, and nothing after the envelopes moves.

An envelope that carries over says what it did: what was spent; where this paycheck holds an open
one of the same item, what that one goes from and to; and what is carried.

Not stated here, so a run on a dump holding one fails on that window: beside an envelope that goes
back, one planned at $0.00 with nothing spent, one the window would make a planned row of in this
paycheck, one spent to the cent or over that has no row there, and two of one item in a paycheck.
"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import NamedTuple
from zoneinfo import ZoneInfo

from tests.figures.names import figures_text, plan_name

#: Each open envelope, in the order the window lists them: its paycheck, its item, whether the
#: update sets that to go back, and whether its paycheck is the one *today* is in.
_ENVELOPES = """
SELECT t.id, p.start_date, t.template_id, d.name IN ('Gas', 'Groceries'),
    p.start_date = (
        SELECT max(q.start_date) FROM budget.pay_periods q
        WHERE q.user_id = p.user_id AND q.start_date <= %s
    )
FROM budget.transactions t
JOIN budget.pay_periods p ON p.id = t.pay_period_id
JOIN budget.transaction_templates d ON d.id = t.template_id
JOIN ref.statuses s ON s.id = t.status_id
WHERE d.is_envelope AND s.name = 'Projected' AND NOT t.is_deleted ORDER BY t.id
"""
#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")
_NO_AMOUNT = "no amount"


class _Envelope(NamedTuple):
    """One open envelope: whether it goes back, its plan, what was spent, and what is left of it.

    Attributes:
        item: The id of the item it is of.
        goes_back: Whether the update sets the item to go back to checking.
        budget: What it is planned at, with what earlier ones carried into it.
        spent: What its purchases come to.
        left: What is left of its plan, never below zero.
    """

    item: int
    goes_back: bool
    budget: Decimal
    spent: Decimal
    left: Decimal

    def carried_line(self, stands_at):
        """Return what the window says of it, carried into the item's open one at *stands_at*.

        None is no open envelope of the item in this paycheck: the window makes a row holding
        only what is carried, or cannot carry it, and says the same two amounts of either.
        """
        if not self.left:
            return [self.spent, self.budget]
        if stands_at is None:
            return [self.spent, self.left]
        return [self.spent, stands_at, stands_at + self.left, self.left]

    def closed_line(self):
        """Return what the window says of it, closed here."""
        return [self.spent, self.left] if self.left else [self.spent]


def expected(figures, records):
    """Return *figures* with each window's envelopes that go back closed, and listed first."""
    today = datetime.now(_OWNERS_CLOCK).date()
    waiting, stands_at = defaultdict(list), {}
    for row, payday, item, goes_back, is_this_paycheck in records.execute(_ENVELOPES, [today]):
        envelope = _Envelope(item, goes_back, *_plan(figures, row))
        if is_this_paycheck:
            stands_at[item] = envelope.budget
        else:
            waiting[payday].append(envelope)
    windows = {
        f"page/pay-periods/{payday}/carry-forward-preview": envelopes
        for payday, envelopes in waiting.items()
    }
    return figures | {
        name: _text(_redrawn(_amounts(figures[name]), envelopes, stands_at))
        for name, envelopes in windows.items()
    }


def _redrawn(said, envelopes, stands_at):
    """Return what a window becomes that *said* those amounts, its *envelopes* first.

    One that says anything else of them is left as it was, for the run to name.
    """
    lines = [(envelope, envelope.carried_line(stands_at.get(envelope.item)))
             for envelope in envelopes]
    before = [amount for _, line in lines for amount in line]
    if said[:len(before)] != before:
        return said
    closed = [amount for envelope in envelopes if envelope.goes_back
              for amount in envelope.closed_line()]
    carried = [amount for envelope, line in lines if not envelope.goes_back for amount in line]
    return [*closed, *carried, *said[len(before):]]


def _plan(figures, row):
    """Return what *row* is planned at, what was spent of it and what is left."""
    plan = f"plan/{plan_name(row)}/"
    budget = Decimal(figures[f"{plan}budgeted"])
    left = Decimal(figures.get(f"{plan}left", budget))
    return budget, Decimal(figures.get(f"{plan}spent", 0)), max(left, Decimal(0))


def _amounts(said):
    """Return the amounts of one page's figure, in order."""
    return [] if said == _NO_AMOUNT else [Decimal(amount) for amount in said.split(", ")]


def _text(amounts):
    """Return *amounts* as a page's figure."""
    return figures_text(amounts) or _NO_AMOUNT
