"""
Shekel Budget App -- Where a loan's own payment starts, and the place in its line that takes it

The app writes the start of a loan's own payment from the loan's contract, at every door
where a transfer becomes that payment or the installment's day moves (**R-R81**,
**R-R85**).  A payment is known by its place in its transfer's line (**ruling#5682**), and
the loan's first installment is seldom the transfer's first payment: an older loan's is
years before it, and a loan just taken out starts after it.  Written alone, the date gave
every place another month, so a paid installment was owed again or one was planned by nothing.

**So the start written is the loan's NEXT installment, with the place it belongs to**, the
pair a date typed in "Next due" is stored as (:mod:`app.services.next_due`).  The maintain
pass then moves each unpaid payment to its place's date, today or later (**ruling#5204**),
and no past installment is named that no row ever answered.  A NEW payment has no line to
keep: it starts at the loan's first installment, at its first place
(:func:`~app.services.loan_recurrence_sync.loan_cadence_start`).

**Which place.**  :func:`_place_paying` states the rule, and :func:`_is_in_step` which
dates are left alone.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values and the caller's
read pass in, a spec out; no Flask symbol, no write, and today is the line's.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date

from app.enums import RecurrenceUnitEnum
from app.services.line_places import DefinitionLine, LinePlace, apart, reading_on
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    EmptyAuthoredWindowError,
    RecurrenceSpec,
    ResolvedRecurrence,
    books_admit,
    occurrences,
)
from app.utils.dates import CALENDAR_DATE_MAX, month_ordinal


@dataclass
class _Installments:
    """The loan's installments as one payment's cadence gives them, from the loan's first.

    Walked as far as it is asked: the walk itself does not end.

    Attributes:
        contract: The payment's cadence starting at the loan's first installment, with no
            end and its definition's books attached.
        calendar: The owner's pay calendar.
        dates: The dates walked so far, ascending.
    """

    contract: ResolvedRecurrence
    calendar: PayCalendar
    dates: list[date] = field(default_factory=list)
    _walk: Iterator[date] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Open the walk at the loan's first installment."""
        self._walk = (
            occurrence.day for occurrence in occurrences(
                self.contract, self.calendar, through=CALENDAR_DATE_MAX,
            )
        )

    @property
    def by_month(self) -> bool:
        """Whether whole months count before days do (a monthly payment)."""
        return (
            self.contract.unit is RecurrenceUnitEnum.MONTH
            and self.contract.interval_n == 1
        )

    def first_payable(self, on_or_after: date) -> int:
        """Return which installment is the first, from *on_or_after*, that the books hold.

        Args:
            on_or_after: The earliest day it may fall on.

        Returns:
            Its index in :attr:`dates`.
        """
        index = 0
        while True:
            day = self[index]
            if day >= on_or_after and books_admit(self.contract, self.calendar, day):
                return index
            index += 1

    def nearest(self, day: date) -> int:
        """Return which installment *day* is nearest, the later of two as near.

        Args:
            day: A place's date.

        Returns:
            Its index in :attr:`dates`.
        """
        past = 0
        while self[past] <= day:
            past += 1
        # The one after *day* is the furthest that can be nearest: the walk ascends.
        return min(
            range(past + 1),
            key=lambda index: (
                apart(day, self.dates[index], by_month=self.by_month), -index,
            ),
        )

    def __getitem__(self, index: int) -> date:
        """Return installment *index*, walking to it."""
        while len(self.dates) <= index:
            self.dates.append(next(self._walk))
        return self.dates[index]


def contract_start_in_line(
    line: DefinitionLine, contract: RecurrenceSpec, definition: object,
) -> RecurrenceSpec | None:
    """Return *contract* starting at the loan's next installment, at the place that pays it.

    Args:
        line: The transfer's line as it stood before the save.
        contract: The cadence the save leaves, starting at the loan's first installment and
            read by the loan's payment day, with the end the save leaves.
        definition: Which accounts the payment moves money between once saved: their books
            bound which installments it can pay.  The transfer itself after a save, or what
            its edit form names before one.

    Returns:
        The spec to author, or ``None`` to leave the stored dates alone:

        * **they are the contract's already**: the line keeps its rhythm, and it starts on
          an installment no later than the next one, read by the loan's payment day;
        * **the transfer's own end** leaves nothing due from the next installment on.

    Raises:
        EmptyAuthoredWindowError: The transfer's own end is before the first installment it
            can pay, so it could never have been the loan's payment.
    """
    installments = _Installments(
        contract=line.ctx.resolved_for(
            replace(
                contract, starts_at_place=FIRST_PLACE_IN_LINE, end_bound=NEVER_ENDS,
            ),
            definition,
        ),
        calendar=line.ctx.calendar(),
    )
    due = installments.first_payable(line.today)
    if _is_in_step(line.resolved, installments, installments[due]):
        return None
    first_day = installments[installments.first_payable(installments[0])]
    stop = contract.end_bound.columns().end_date
    if stop is not None and stop < first_day:
        raise EmptyAuthoredWindowError(starts_on=first_day, end_date=stop)
    place = _place_paying(line, installments, due)
    day = installments[due]
    if not contract.end_bound.admits(place_in_line=place, occurrence=day):
        return None
    return replace(
        contract, starts_on=day, starts_at_place=place,
        # Never *day*'s own: the 31st in February is still the 31st in March.
        nominal_day=reading_on(installments.contract, day).nominal_day,
    )


def _is_in_step(
    stored: ResolvedRecurrence, installments: _Installments, next_day: date,
) -> bool:
    """Whether a line's current dates are the contract's already.

    Args:
        stored: The line's recurrence as it stands.
        installments: The loan's installments in the rhythm the save leaves.
        next_day: The next one the payment can pay.

    Returns:
        ``True`` when the line starts on an installment, no later than *next_day*, and walks
        on from it as the contract does.  **One before the books is in step too**: a payment
        set up on an older loan starts at the loan's first installment, and each of its
        places names its own month.
    """
    contract = installments.contract
    if (stored.unit, stored.interval_n, stored.max_per_month) != (
        contract.unit, contract.interval_n, contract.max_per_month,
    ):
        return False
    start = stored.starts_on
    return (
        contract.starts_on <= start <= next_day
        and installments[installments.nearest(start)] == start
        and reading_on(stored, start) == reading_on(contract, start)
    )


def _place_paying(
    line: DefinitionLine, installments: _Installments, due: int,
) -> int:
    """Return the place of *line* that pays installment *due*.

    The places are read in order, from the one before the line's current dates start, each
    by the date the schedule gives it (a row can have kept an older one).  Each pays the
    installment nearest its date, and none before the first the payment can pay nor an
    installment the place before it pays.  The first to reach *due* takes it.

    **A place from before the loan's first installment pays none**
    (:func:`_is_before_the_loan`), so what went to a savings account before the transfer was
    moved onto a loan is counted against nothing.

    Args:
        line: The line as it stands.
        installments: The loan's installments.
        due: The index of the next one.

    Returns:
        The place's number.
    """
    first = installments.first_payable(installments[0])
    paid = first - 1
    for place in line.places_through(installments[due]):
        if place.number < line.resolved.starts_at_place - 1:
            continue
        day = place.day if place.scheduled is None else place.scheduled
        if _is_before_the_loan(place, day, installments, first, line.today):
            continue
        paid = max(paid + 1, installments.nearest(day))
        if paid >= due:
            return place.number
    raise ValueError(
        f"no place of the line starting {line.resolved.starts_on} pays the installment "
        f"due {installments[due]}: its places were read through that day, and the last of "
        f"them is dated on or after it."
    )


def _is_before_the_loan(
    place: LinePlace, day: date, installments: _Installments, first: int, today: date,
) -> bool:
    """Whether *place* was for a time before the loan's first installment, and is over.

    Args:
        place: A place of the line.
        day: The date it is read by, the schedule's.  Whether it is over is asked of its
            own (:attr:`~app.services.line_places.LinePlace.day`), the day it is due.
        installments: The loan's installments.
        first: The index of the first one the payment can pay.
        today: The owner's day.

    Returns:
        ``True`` for one of an earlier month than that installment's (any other rhythm: more
        than half a step before it) that is paid, deleted or overdue.  **One still ahead is
        not over**: it is the payment that will make the first installment.
    """
    if place.is_unpaid and place.day >= today:
        return False
    first_day = installments[first]
    if installments.by_month:
        return month_ordinal(day) < month_ordinal(first_day)
    return 2 * (first_day - day) > installments[first + 1] - first_day


__all__ = ["contract_start_in_line"]
