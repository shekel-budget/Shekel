"""The payroll lines' memo: one cadence's paydays, read as far as they are asked for.

A leaf of :mod:`app.services.payroll_basis` (task#3576), read by
:class:`~app.services.payroll_basis.PayrollBasis`'s ``line_applies_on``.
"""
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date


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
