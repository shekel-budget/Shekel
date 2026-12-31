"""step#7648: the Taxes tab leads with the federal and the state figure, and offers to count them.

**ruling#7781** (layout A, "Under each refund").  A year that can be worked out no longer says the
two added together: it said that first, then the federal figure and the state's, and those two now
lead.  A year that can't be worked out says what it did.

**The form that counts the refunds is a page of its own**, and says the federal and the state
refund next to come, a year's own figures again: by the step's Decision "The Taxes tab offers
each refund from the next one still to come, March 15 for federal and April 15 for state".  One
whose year can't be worked out says no amount.

**No other figure moves.**  Nothing is counted until he presses the button on that form.

Not stated here, so a run on a dump holding one fails on that form: no checking account to count
a refund in, or a refund next to come of a year with none of its days in a saved paycheck.
"""

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from tests.figures.names import BETWEEN

_THE_TAB = "page/analytics/taxes"
_THE_FORM = f"{_THE_TAB}/refunds"
#: The day each refund is offered for, federal first, as the form has them.
_USUAL_DAYS = ((3, 15), (4, 15))
#: The day the app calls today is the one its owner is in.
_OWNERS_CLOCK = ZoneInfo("America/New_York")


def expected(figures, _records):
    """Return *figures* with each year's own two figures leading, and what the new form says."""
    today = datetime.now(_OWNERS_CLOCK).date()
    tabs = [
        name for name in figures
        if name == _THE_TAB or name.startswith(f"{_THE_TAB}/year-")
    ]
    offered = (
        _returns_of(figures[f"{_THE_TAB}/year-{_next_settled(day, today)}"])[which:which + 1]
        for which, day in enumerate(_USUAL_DAYS)
    )
    return {
        **figures,
        **{name: _without_the_two_added(figures[name]) for name in tabs},
        _THE_FORM: BETWEEN.join(amount for one in offered for amount in one) or "no amount",
    }


def _returns_of(said):
    """Return a year's federal and state figure, or nothing where it can't be worked out.

    A year that can says the two added together before them, less one from the other where one is
    a refund and the other is owed.
    """
    together, *returns = said.split(BETWEEN)[:3]
    if len(returns) < 2:
        return []
    federal, state = map(Decimal, returns)
    return returns if Decimal(together) in (federal + state, abs(federal - state)) else []


def _without_the_two_added(said):
    """Return what a tab says once it no longer adds the two together."""
    return BETWEEN.join(said.split(BETWEEN)[1:]) if _returns_of(said) else said


def _next_settled(usual_day, today):
    """Return the tax year whose refund comes on the next *usual_day*: the year before it."""
    return today.year - 1 if today <= date(today.year, *usual_day) else today.year
