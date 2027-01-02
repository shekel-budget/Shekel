"""The day a transfer the Transfer button made is due once its paying account's line is matched.

ruling#5260 (task#5269 of step#5047): **a transfer the button made goes by the
PAYING account's day**, the day the money left the account it came from.  A
press on the paying account's own line makes it due on that line's day at once
(:func:`~._transfer.make_transfer_from_line`).  A press on the OTHER account's
line can only use that line's day, since nobody has read the paying account's
statement yet; when the paying account's line is matched later, the transfer is
due on THAT line's day, unless the owner has moved it since.  Josh's worked
case: payday December 4, Checking shows the $500.00 card payment on December 3
and the card on December 4.  Pressed on the card's line, the transfer is due
December 4; matching Checking's line makes it due December 3, as a press on
Checking's line would have.

**Which paycheck its money counts in is not asked here** (step#6537).  Once the
money moved it counts in the paycheck of the day it left the paying account
(:meth:`app.services.money_moved.Share.counted_in`), so matching Checking's line
puts the worked case in the paycheck before with nothing written, whichever
file was imported first.  The paycheck the transfer is planned in stays the
pressed line's, and is read only if its payment is taken away.

**The due day goes with it while the Spending report still reads one for its
month** (step#6241 ends that).  A payment into a loan the owner said pays a
month is due on that month's installment instead (ruling#5265,
:mod:`._loan_month`), and it never moves here: a loan holds no statement
(``statement_import``'s adapters take no debt's file), so its payment is always
pressed on the paying account's own line.

**Only a transfer the BUTTON made moves.**  What the button made is what its
act records (``budget.statement_match_creations``, task#5267), read once per
match (:func:`~._made_transfers.made_transfers`), so a transfer no act
records is never moved by a match: a plan's due day is its owner's.

**"Unless the owner moved it" is read from two facts, either of which says he has not**
(the Decision on step#7252):

* **nobody has changed it since the button made it**: the act's record holds no date
  (``changed_by_hand_at``), and a match that moves it leaves none.  So one a match moved, whose
  match was then undone, moves again to the day of the next line matched;
* **it is due on the day of the line the button was pressed on**, in the paycheck the
  owner's calendar says holds that day.  A rename or a new category is his change and moves
  nothing.

Any other placement or due day is the owner's, and stays.  **One is read wrong**: moved by a
match, undone, and put back by hand on exactly the pressed line's day, it moves again, since
nothing stored tells it from one renamed and never moved.

**A transfer set back to Projected stays where it is.**  The undo takes its
payment away, and the act that made it with the payment (step#6229), so it is
no longer one the button made.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in and
out, no Flask import, no clock read, no write.
"""

from __future__ import annotations

from datetime import date

from app.models.statement_match import StatementMatchCreation

from ._offers import MatchDays
from ._scope import ReviewScope


def _unmoved(creation: StatementMatchCreation, scope: ReviewScope) -> bool:
    """Whether the transfer *creation* records still sits where the app placed it.

    The module docstring's two facts.  A day no saved paycheck holds any more (the
    owner's paydays changed since) is read as moved, which leaves the transfer where it is,
    as a match leaves every other.

    Args:
        creation: The record of the act that made it, whose line is the pressed one.
        scope: The pass, whose calendar says which paycheck holds a day.

    Returns:
        ``True`` when the owner has neither moved nor re-dated it.
    """
    if creation.changed_by_hand_at is None:
        return True
    transfer = creation.transfer
    pressed_on = creation.match.line.posted_on
    if transfer.due_date != pressed_on:
        return False
    period = scope.calendar.period_containing(pressed_on)
    return period is not None and period.period_id == transfer.pay_period_id


def days_moved_to(
    scope: ReviewScope, made: "tuple[StatementMatchCreation, ...]", days: MatchDays,
) -> "dict[int, date]":
    """Return the day each transfer the button made is due once it moves, by transfer id.

    A transfer side among the match's
    rows moves when all four hold: an act of the button's made its transfer
    (*made* holds its record); the money left THIS account, so this match is
    of the paying account's line; the transfer still sits where the code
    last placed it; and the paying line's day is not the day it is already
    due.  Every other row is absent from the answer.

    **Two readers**: :func:`~._accept.record_match` writes it, and what a match
    asks of an account's opening goes by it (:mod:`._payment_asks`, step#7251),
    which the page asks before the press.

    Args:
        scope: The pass, on the account whose lines are being matched.
        made: The records of the transfers among the match's rows that the
            button made, read once for the match.
        days: The days the match writes; the paying side settles on
            ``posts_on``, so the transfer is due on it.

    Returns:
        ``{transfer id: day}``, empty when no member moves a transfer.
    """
    return {
        creation.transfer.id: days.posts_on for creation in made
        if creation.transfer.from_account_id == scope.account_id
        and creation.transfer.due_date != days.posts_on
        and _unmoved(creation, scope)
    }
