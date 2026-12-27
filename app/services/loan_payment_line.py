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
and no past installment is named that no row ever answered.  Where what the transfer has
already paid reaches past the next one, it is a later one.  A NEW payment has no line to
keep: it starts at the loan's first installment, at its first place
(:func:`~app.services.loan_recurrence_sync.loan_cadence_start`).

**A transfer that pays another account until a later day** (step#5218) goes on from the first
installment from that day, and what it pays before keeps the dates it had: $300.00 on the 5th
into Savings, moved from Mar 1 to a loan due on the 15th, is due Feb 5 and then Mar 15.

**Which place.**  :func:`_place_paying` states the rule, and :func:`_is_in_step` which
dates are left alone.  Both are about a payment that repeats as often as it did: a change
of that ends the line and starts another (:mod:`app.services.loan_next_due`), settled before
its save is written.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values and the caller's
read pass in, a spec out; no Flask symbol, no write, and today is the line's.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import pairwise

from app.enums import RecurrenceUnitEnum
from app.services.definition_accounts import (
    MoneyAccounts,
    accounts_of,
    pays_its_account_from,
)
from app.services.line_places import DefinitionLine, LinePlace, apart, reading_on
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    NEVER_ENDS,
    AuthoredLine,
    DueOn,
    EmptyAuthoredWindowError,
    Occurrence,
    RecurrenceSpec,
    ResolvedRecurrence,
    ResolvedStretch,
    books_admit,
    occurrences,
)
from app.utils.by_day import ByDay
from app.utils.dates import CALENDAR_DATE_MAX, month_ordinal


@dataclass
class LoanInstallments:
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
            self.contract.newest.unit is RecurrenceUnitEnum.MONTH
            and self.contract.newest.interval_n == 1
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
            if day >= on_or_after and books_admit(
                self.contract, self.calendar, Occurrence(FIRST_PLACE_IN_LINE, day),
            ):
                return index
            index += 1

    def nearest(self, day: date, *, or_earlier: bool = False) -> int:
        """Return which installment *day* is nearest, the later of two as near.

        Args:
            day: A place's date.
            or_earlier: Answer the EARLIER of two as near instead.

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
                apart(day, self.dates[index], by_month=self.by_month),
                index if or_earlier else -index,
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
    """Return *contract* starting at the installment the line goes on from, at its place.

    That is the loan's next one, or a later one the line starts at (:func:`_place_paying`).

    Args:
        line: The transfer's line, repeating as often as *contract* does.
        contract: Its cadence, starting at the loan's first installment and read by the
            loan's payment day, with the end it is to have.
        definition: Which accounts the payment moves money between once saved: their books
            bound which installments it can pay.  The transfer itself after a save, or what
            its edit form names before one.

    Returns:
        The spec to author, or ``None`` to leave the stored dates alone:

        * **they are the contract's already** (:func:`_is_in_step`);
        * **the transfer's own end** leaves nothing due from the next installment on.

    Raises:
        EmptyAuthoredWindowError: The transfer's own end is before the first installment it
            can pay, so it could never have been the loan's payment.
    """
    installments = LoanInstallments(
        contract=line.ctx.resolved_for(
            AuthoredLine(replace(
                contract, starts_at_place=FIRST_PLACE_IN_LINE, end_bound=NEVER_ENDS,
            )),
            definition,
        ),
        calendar=line.ctx.calendar(),
    )
    due = installments.first_payable(pays_its_account_from(definition, line.today))
    if _is_in_step(line.resolved.newest, installments, installments[due]):
        return None
    first_day = installments[installments.first_payable(installments[0])]
    stop = contract.end_bound.columns().end_date
    if stop is not None and stop < first_day:
        raise EmptyAuthoredWindowError(starts_on=first_day, end_date=stop)
    place, paid = _place_paying(line, installments, due, accounts_of(definition))
    day = installments[paid]
    if not contract.end_bound.admits(place_in_line=place, occurrence=day):
        return None
    return replace(
        contract, starts_on=DueOn(day), starts_at_place=place,
        # Never *day*'s own: the 31st in February is still the 31st in March.
        nominal_day=reading_on(installments.contract.newest, day).nominal_day,
        # An end may stop every place that takes a new date, as on any save.
        end_from_place=min(contract.end_from_place, place),
    )


def _is_in_step(
    stored: ResolvedStretch, installments: LoanInstallments, next_day: date,
) -> bool:
    """Whether a line's current dates are the contract's already.

    Args:
        stored: The line's current terms as they stand.
        installments: The loan's installments in its rhythm.
        next_day: The next one the payment can pay.

    Returns:
        ``True`` when the line starts on an installment and walks on from it as the contract
        does.  **One before the books is in step too**: a payment set up on an older loan
        starts at the loan's first installment, and each of its places names its own month.
        One past *next_day* is in step only at a later place than the line's first
        (:func:`_place_paying`).
    """
    contract = installments.contract.newest
    start = stored.starts_on
    return (
        contract.starts_on <= start
        and (start <= next_day or stored.from_place > FIRST_PLACE_IN_LINE)
        and installments[installments.nearest(start)] == start
        and reading_on(stored, start) == reading_on(contract, start)
    )


def _place_paying(
    line: DefinitionLine, installments: LoanInstallments, due: int,
    accounts: ByDay[MoneyAccounts],
) -> tuple[int, int]:
    """Return the place *line*'s dates are to start at, and the installment it pays.

    The places are read in order, from the first of the way the payment repeats now, older
    terms' among them (step#5218), each by the date the schedule gives it (a row can have
    kept an older one).  Each pays the
    installment nearest its date, and none before the first the payment can pay nor an
    installment the place before it pays.  The first to reach *due* is the answer.

    **The line's first place pays the next installment** however far ahead its owner put it:
    nothing before it pays the loan.  A later one pays the installment nearest its date, due
    or not, because what comes before it pays up to there: a payment of March's made on
    Mar 1, then made to repeat every paycheck, goes on from Apr 10 and owes nothing on
    Mar 27 (**ruling#5684**).  Midway between two it pays the earlier, so no installment is
    passed over on a tie: every 2 paychecks from Apr 24, on a loan whose due day then moves
    its installments to Apr 10 and May 8, goes on from Apr 10.

    **An older rhythm's payment stays as it is**
    (:meth:`~app.services.line_places.DefinitionLine.of_this_rhythm`): paid every paycheck
    with Mar 27 still due and made monthly from Apr 1, a due day moved to the 28th leaves
    Mar 27 where it is and starts the monthly ones on Apr 28.

    **A place before the current dates' start is the answer only where each place from it to
    there pays the next installment** (:func:`_leaves_one_out`).  A wider gap is a month its
    owner left out, so that payment stays as it is too: a start put there would owe the month
    again.

    **A place that pays another account pays none of them**, so what goes to Savings before
    the transfer reaches the loan is counted against nothing.  Nor does one from before the
    loan's first installment (:func:`_is_before_the_loan`).

    Args:
        line: The line as it stands.
        installments: The loan's installments.
        due: The index of the next one.
        accounts: The accounts the transfer moves money between, by day.

    Returns:
        The place's number, and the index of the installment it pays: *due* or later.
    """
    first = installments.first_payable(installments[0])
    paid = first - 1
    pays: list[tuple[int, date, int]] = []
    for place in line.of_this_rhythm(line.places_through(installments[due])):
        day = place.day if place.scheduled is None else place.scheduled
        if (
            accounts.on(day).to_account_id != accounts.newest.to_account_id
            or _is_before_the_loan(place, day, installments, first, line.today)
        ):
            continue
        paid = max(paid + 1, installments.nearest(day))
        pays.append((place.number, day, paid))
    for index, (number, day, paid) in enumerate(pays):
        if paid >= due and not _leaves_one_out(
            pays[index:], line.resolved.newest.from_place,
        ):
            if number == FIRST_PLACE_IN_LINE:
                return number, due
            return number, max(due, installments.nearest(day, or_earlier=True))
    raise ValueError(
        f"no place of the line starting {line.resolved.newest.starts_on} pays the installment "
        f"due {installments[due]}: its places were read through that day, and the last of "
        f"them is dated on or after it."
    )


def _leaves_one_out(pays: list[tuple[int, date, int]], start: int) -> bool:
    """Whether some installment has no place of its own between *pays*' first and *start*.

    Args:
        pays: ``(place, its date, the installment it pays)`` for each place in order.
        start: The place the line's current dates start at.

    Returns:
        ``True`` where one place before *start* and the next do not pay one installment and
        the next: a month its owner left out, whether its place went to the next payment or
        was given up (step#5217).  ``False`` from *start* itself on.
    """
    return any(
        later_pays - pays_now != 1
        for (number, _day, pays_now), (_later, _later_day, later_pays) in pairwise(pays)
        if number < start
    )


def _is_before_the_loan(
    place: LinePlace, day: date, installments: LoanInstallments, first: int, today: date,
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


__all__ = ["LoanInstallments", "contract_start_in_line"]
