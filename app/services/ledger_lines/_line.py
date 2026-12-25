"""A line of the worked-out ledger, and the lines one booking is.

The shared leaf of every rule that books: a movement's two legs
(:mod:`._movements`, booked by :mod:`._worked_out`), an account's opening and
true-ups (:mod:`._account_anchors`), a loan's (:mod:`._loan_anchors`) and a
loan payment's split (:mod:`._loan_payments`).  Each names its legs by chart
key and hands them to :func:`booking_lines` with the booking's paycheck and
day, so what a booking's lines share is written in one place.

**Every booking keeps lines of its own** (ruling#4779): two true-ups of
one account on one day are two pairs of lines, and two payments of one loan
on one day are two splits.  Until task#4780 an account's corrections
of one source kind, paycheck and day were merged into one, the stored
ledger's shape: a correction comes from no row, so its journal entry could be
found again only by those three.  Nothing looks a line up again.

Pure: no query, no write.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.pay_calendar import PayCalendar

from ._chart import ChartKey


@dataclass(frozen=True)
class LedgerLine:
    """One line of the worked-out ledger: an amount on a chart account, when.

    What a statement nets by key and day, and by paycheck through
    :meth:`filed_period_id`.  The ledger holds none of ``$0.00``: a rule may
    hand one back, and the read drops it
    (:func:`._worked_out.worked_out_lines`).

    **It says what was booked, where and when, and not what booked it**
    (ruling#4778): no reader asks.  It carried the stored journal's
    source kind and posting kind and the movement it came from until
    task#4780.

    **A line carries the paycheck its RECORD names, and only that**
    (finding#2875).  The stored journal's ``NOT NULL pay_period_id``
    made every line name one, so the read filed each opening and true-up by
    its day as it read, and asked the owner's pay calendar to do it, though
    the balance sheet and the re-type refusal read no paycheck at all.  An
    opening or true-up names none now, nor does a redemption of cash back a card
    makes by itself (task#6167) or the interest worked out for its close
    (step#1247), neither of them a row, and a reader that windows by paycheck
    files it by its day when it asks (:meth:`filed_period_id`).

    Attributes:
        key: The chart account the line is booked on (ruling#2518).
        budgeted_period_id: The paycheck the owner budgeted the line's record
            in, the owner's budgeting choice (ruling pay_calendar:R-PC53): a
            movement's parent's, a loan payment split's payment's.  ``None``
            for an opening, a true-up, a card's own redemption or its worked-out
            interest, which no paycheck budgets.  A reader
            asking which paycheck a line files in asks
            :meth:`filed_period_id`, never this.
        entry_date: The civil day: a movement's ``settled_on``, an
            assertion's ``observed_on``, an opening's ``opened_on``, a loan
            anchor's date, a loan payment's visible day, the day a card redeems, the
            day its cycle closes.
        amount: The signed amount, debit-positive.
    """

    key: ChartKey
    budgeted_period_id: int | None
    entry_date: date
    amount: Decimal

    def filed_period_id(self, calendar: PayCalendar) -> int:
        """Return the paycheck a reader windowing by paycheck files this line in.

        The paycheck the line's record names where it names one
        (:attr:`budgeted_period_id`); else, for an opening, a true-up, a card's own
        redemption or its interest, the one its day files under on *calendar* (ruling#2519,
        :meth:`~app.services.pay_calendar.PayCalendar.filing_period`), so it
        follows the paychecks the owner holds when it is asked.  The one
        statement of that rule, which the read applied to every opening and
        true-up as it read until finding#2875 moved it here.  Every leg of one
        booking shares its record's paycheck or its day, so a window by
        paycheck takes a booking whole.

        Args:
            calendar: The line's owner's whole pay calendar.  The line names
                no owner, so another owner's would file it in that owner's
                paychecks; the one caller takes the lines and the calendar off
                one read pass, which holds one owner
                (:func:`app.services.ledger_report_service.compute_income_statement`).

        Returns:
            The ``budget.pay_periods`` id.

        Raises:
            PayCalendarError: A line naming no paycheck, and a calendar holding no
                materialised paycheck to file it in (from
                :meth:`~app.services.pay_calendar.PayCalendar.filing_period`).
        """
        if self.budgeted_period_id is not None:
            return self.budgeted_period_id
        return calendar.filing_period(self.entry_date).period_id


def booking_lines(
    legs: dict[ChartKey, Decimal], *,
    budgeted_period_id: int | None, entry_date: date,
) -> list[LedgerLine]:
    """Return one booking's lines: a line per leg, all in one paycheck on one day.

    Args:
        legs: The booking's signed amounts by chart key, debit-positive and
            summing to zero, as its rule builds them.  A ``$0.00`` leg is a
            ``$0.00`` line, which the read drops.
        budgeted_period_id: The paycheck the booking's record is budgeted in,
            ``None`` for a record no paycheck budgets
            (:attr:`LedgerLine.budgeted_period_id`).
        entry_date: The booking's civil day.

    Returns:
        One :class:`LedgerLine` per leg, in the legs' order.
    """
    return [
        LedgerLine(
            key=key, budgeted_period_id=budgeted_period_id,
            entry_date=entry_date, amount=amount,
        )
        for key, amount in legs.items()
    ]
