"""The payroll lines' cadences: which paydays one is taken on, and the memo that reads them.

A leaf of :mod:`app.services.payroll_basis` (task#3576), read by
:class:`~app.services.payroll_basis.PayrollBasis`'s ``line_applies_on``.
"""
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import takewhile

from app.services.pay_calendar import PayCalendar
from app.services.recurrence import NEVER_ENDS, Closing, ResolvedRecurrence, paydays_taken


def _paydays_at_terms_of(
    held_on: "date | None", resolved: ResolvedRecurrence, calendar: PayCalendar,
) -> Iterator[date]:
    """Yield the paydays a line's rule is taken on, as the paycheck of *held_on* finds it.

    With no *held_on*, the rule's own
    (:func:`~app.services.recurrence.paydays_taken`).  With terms held
    (:meth:`~app.services.payroll_basis.PayrollBasis.hold_terms_on`), what
    counts is the latest payday up to the held one that the line's repeat
    comes round on, had it no end:

    * there is none: the line is not in force yet, so it is taken on none;
    * that paycheck took the line: it is in force, so the end its rule states
      is put aside;
    * that paycheck did not, because the line had ended: it stays ended.

    So a line counts until the first paycheck that misses it, and not until
    its last.  A month's third paycheck takes no twice-a-month line, ended or
    not: made-up, $620.00 ending December 31 and $640.00 in its place from
    January 1 would otherwise both be out for the two weeks of a third
    paycheck paid December 31, $1,240.00 a month of neither.

    **A line only one paycheck ever takes does not repeat, so it keeps its
    end.**  A $1,000.00 bonus entered to be paid once would otherwise be paid
    on every paycheck after it, $26,000.00 a year.

    **Asked of the walk, not of the rule's dates**: a line starting on a day
    between two paydays is first taken by the paycheck its placement names,
    and one ending after a number of times ends on a payday no column states.

    Args:
        held_on: The payday whose terms are held, or ``None``.
        resolved: The line's rule, resolved against *calendar*.
        calendar: The basis's calendar, held where the terms are.

    Returns:
        The paydays, ascending, read as far as they are asked for.
    """
    if held_on is None:
        return paydays_taken(resolved, calendar)
    unending = replace(resolved, closing=Closing(NEVER_ENDS))
    latest = max(
        takewhile(lambda payday: payday <= held_on, paydays_taken(unending, calendar)),
        default=None,
    )
    if latest is None:
        return iter(())
    taken = paydays_taken(resolved, calendar)
    first = next(taken, None)
    # A walk names a payday once for each occurrence taken on it, so the
    # second PAYCHECK is the first later payday, not the next one named.
    second = next((payday for payday in taken if payday > first), None)
    # Only a walk that ends can lack ``latest``, so the search stops.
    if second is not None and (latest in (first, second) or latest in taken):
        return paydays_taken(unending, calendar)
    return paydays_taken(resolved, calendar)


@dataclass
class _WalkedCadence:
    """The paydays one cadence is taken on, read off its walk as far as asked.

    Mutable, and private to :class:`PayrollBasis`: a memo, not a value.
    Every line that resolves to the same
    :class:`~app.services.recurrence.ResolvedRecurrence` shares one of these --
    the developer's eleven 24-per-year lines are ONE walk -- because the
    paydays are a function of the cadence and the calendar alone.

    **Each payday is read at most once** (step#1084).  The walk ascends, so
    reading it up to the first payday on or after the one asked settles that
    ask and every earlier one, in whatever order the engine asks: a projection
    walks forward, a capped line's year-to-date replays backward.

    Attributes:
        ahead: The paydays not read yet, ascending
            (:func:`~app.services.recurrence.paydays_taken`).
        reached: The last payday read; ``date.min`` before the first and
            ``date.max`` once the walk has ended.
        taken: Every payday read.
    """

    ahead: Iterator[date]
    reached: date = date.min
    taken: set[date] = field(default_factory=set)

    def admits(self, payday: date) -> bool:
        """Whether the line is taken on the paycheck of *payday*, reading further if needed.

        Refuses nothing: a day that is no payday of this calendar is simply
        not in the set.  The engine's refusal of such a day is
        :func:`~app.services.paycheck_calculator._calendar_questions
        ._month_ordinal`'s, read before any line is priced.
        """
        while self.reached < payday:
            self.reached = next(self.ahead, date.max)
            self.taken.add(self.reached)
        return payday in self.taken
