"""Where a transfer the Transfer button made goes once its paying account's line is matched.

ruling#5260 (task#5269 of step#5047): **a transfer the button made goes in
the paycheck of the PAYING account's day**, the day the money left the
account it came from.  A press on the paying account's own line places it
there at once (:func:`~._transfer.make_transfer_from_line`).  A press on the
OTHER account's line can only use that line's day, since nobody has read the
paying account's statement yet; when the paying account's line is matched
later, the transfer MOVES to the paycheck holding that line's day, unless the
owner has moved it since.  Josh's worked case: payday December 4, Checking
shows the $500.00 card payment on December 3 and the card on December 4.
Pressed on the card's line, the transfer starts in the December 4 paycheck;
matching Checking's line moves it to the paycheck before, where a press on
Checking's line would have put it.  So the paycheck never depends on which
file was imported first.

**It moves to where a press on the paying line would have put it: the
paycheck AND the due day.**  The door makes the transfer due on the pressed
line's day, so moving the paycheck alone would leave it due on the other
account's day.  So the move states both, in the same call that dates the
paying side.  Where the two lines share a paycheck only the due day moves.  A
payment into a loan the owner said pays a month is due on that month's
installment instead (ruling#5265, :mod:`._loan_month`), and it never moves
here: a loan holds no statement (``statement_import``'s adapters take no
debt's file), so its payment is always pressed on the paying account's own
line.

**Only a transfer the BUTTON made moves.**  What the button made is what its
act records (``budget.statement_match_creations``, task#5267), read once per
match (:class:`~._made_transfers.MadeTransfers`), so a transfer no act
records is never moved by a match: 3 of the 26 matched transfer sides on
production (2026-12-21) have a line dated in another paycheck than their
transfer's, and a match goes on leaving every such transfer where it is.

**"Unless the owner moved it" is read BY POSITION**: the transfer is unmoved
while it sits where the code last placed it, due on that day and in the
paycheck the owner's calendar says holds it.  Two acts place it, the press
(on the pressed line's day) and a match of the paying account's line (on
that line's day), and the second leaves its day on the paying side as
OBSERVED, the basis only the bank's evidence writes.  So the last day the
code placed it is the paying side's day when that is observed, and the
pressed line's day otherwise (:func:`_last_placed_on`).  Any other
placement or due day is the owner's, and stays.  Why each other reading was
refused:

* **the transfer's revision** is moved by a rename, a new category or the
  settle a match makes, none of which moves the transfer;
* **the press's day alone** reads a transfer a match already moved as moved
  by the owner, so a Checking match undone (the days stay, ``_release``) and
  redone on the right line would leave it in the wrong line's paycheck;
* **the paying side's day whatever its basis** reads a day the owner or the
  reconcile panel stated for that side as a move of the transfer, which
  neither is.

**A transfer set back to Projected stays where it is.**  The undo takes its
payment away, and the act that made it with the payment (step#6229), so it is
no longer one the button made.  And by construction a resolved move is never
one :func:`~._moving._apply_day` skips: it skips a side already observed on
the match's own day, and such a transfer is due on that day or is the
owner's.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import, no clock read, no write.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.enums import SettledDayBasisEnum
from app.models.statement_match import StatementMatchCreation
from app.models.transfer import Transfer
from app.services.money_moved import payment_of
from app.services.pay_calendar import DerivedPeriod
from app.services.transfer_legs import transfer_side_leg

from ._made_transfers import MadeTransfers
from ._offers import MatchDays
from ._scope import ReviewScope

#: What the move is called in the refusal :meth:`~._scope.ReviewScope.period_holding`
#: words when no paycheck holds the paying line's day.
_SUBJECT = "this transfer"


@dataclass(frozen=True)
class PayingDay:
    """Where a transfer the button made moves when its paying account's line is matched.

    Attributes:
        period: The saved paycheck holding :attr:`day`, resolved off the
            pass's calendar before anything is written.
        day: The paying line's day: the day the match settles the paying
            side on, and the transfer's due day after the move.
    """

    period: DerivedPeriod
    day: date

    def fields(self) -> "dict[str, object]":
        """Return the move as ``transfer_service.update_transfer``'s fields.

        Returns:
            ``pay_period_id`` and ``due_date``: the paycheck and the day.  A
            transfer the button made is a placed one, so the door's due-date
            arm moves its occurrence with the day (ruling **R-BAL94**).
        """
        return {"pay_period_id": self.period.period_id, "due_date": self.day}


def _last_placed_on(
    transfer: Transfer, creation: StatementMatchCreation,
) -> date:
    """Return the day the code last placed *transfer* by.

    The paying side's day when it is OBSERVED, which only a match of the
    paying account's line (or a press on it) writes; otherwise the day of the
    line the press was on, which the press made the transfer due on.  The
    paying side holds a record by construction while the act that made the
    transfer stands: the settle wrote one on each side, and the acts that take
    one off (a revert, a ``$0.00`` close, a delete) withdraw the act naming the
    other side's, and its record with it.

    Args:
        transfer: The transfer the act made.
        creation: The record of the act that made it, whose line is the
            pressed one.

    Returns:
        The day.
    """
    paying = payment_of(transfer_side_leg(transfer, is_income=False)).side.bank_day
    if paying.basis is SettledDayBasisEnum.OBSERVED:
        return paying.civil
    return MatchDays.of(
        [member.line.days for member in creation.match.members
         if member.line is not None],
    ).posts_on


def _unmoved(
    transfer: Transfer, creation: StatementMatchCreation, scope: ReviewScope,
) -> bool:
    """Whether *transfer* still sits where the code last placed it.

    The module docstring's by-position reading: due on
    :func:`_last_placed_on`'s day, in the paycheck the owner's calendar says
    holds that day.  A day no saved paycheck holds any more (the owner's
    paydays changed since) is read as moved, which leaves the transfer where
    it is, as a match leaves every other.

    Args:
        transfer: The transfer the act made.
        creation: The record of the act that made it.
        scope: The pass, whose calendar says which paycheck holds a day.

    Returns:
        ``True`` when the owner has neither moved nor re-dated it.
    """
    placed_on = _last_placed_on(transfer, creation)
    if transfer.due_date != placed_on:
        return False
    period = scope.calendar.period_containing(placed_on)
    return period is not None and period.period_id == transfer.pay_period_id


def days_moved_to(
    scope: ReviewScope, made: MadeTransfers, days: MatchDays,
) -> "dict[int, date]":
    """Return the day each transfer the button made is due once it moves, by transfer id.

    A transfer side among the match's
    rows moves when all four hold: an act of the button's made its transfer
    (*made* holds its record); the money left THIS account, so this match is
    of the paying account's line; the transfer still sits where the code
    last placed it; and the paying line's day is not the day it is already
    due.  Every other row is absent from the answer, and a match moves it as
    it always has.

    **The day alone, which refuses nothing**: what a match asks of an account's
    opening goes by the day the transfer will be planned for
    (:mod:`._payment_asks`, step#7251), and the page asks it before the press.

    Args:
        scope: The pass, on the account whose lines are being matched.
        made: The records of the transfers among the match's rows that the
            button made, read once for the match.
        days: The days the match writes; the paying side settles on
            ``posts_on``, so the transfer moves to it.

    Returns:
        ``{transfer id: day}``, empty when no member moves a transfer.
    """
    return {
        creation.transfer.id: days.posts_on for creation in made.records
        if creation.transfer.from_account_id == scope.account_id
        and creation.transfer.due_date != days.posts_on
        and _unmoved(creation.transfer, creation, scope)
    }


def paying_days(
    scope: ReviewScope, made: MadeTransfers, days: MatchDays,
) -> "dict[int, PayingDay]":
    """Return where each transfer of :func:`days_moved_to` moves, its paycheck resolved.

    Asked by :func:`~._accept.record_match` before any member moves, because
    resolving the paycheck can refuse.

    Args:
        scope: As :func:`days_moved_to`.
        made: As :func:`days_moved_to`.
        days: As :func:`days_moved_to`.

    Returns:
        ``{transfer id: PayingDay}``, empty when no member moves a transfer.

    Raises:
        ValidationError: When no saved paycheck holds the paying line's day.
            A 400 from :meth:`~._scope.ReviewScope.period_holding`, before
            anything is written: a press on that line would be refused the
            same way.
    """
    return {
        transfer_id: PayingDay(period=scope.period_holding(day, _SUBJECT), day=day)
        for transfer_id, day in days_moved_to(scope, made, days).items()
    }
