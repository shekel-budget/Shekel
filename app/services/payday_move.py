"""
Shekel Budget App -- Which payday takes another's place when the paydays change

One question of one change of an owner's paydays (step#5216), asked by everything stored that
names a payday: where a bill's line starts, which paycheck a kept bill goes to, and which one
a change of an item's answer for money left over starts with
(:mod:`app.services.pay_period_lines`).

**The payday that takes another's place** (:meth:`PaydayMove.taken_by`).  One saved before
and after by the same row is the day that row has now (:attr:`PaydayMove.kept`): the paycheck
of Dec 31, paid Dec 30, is Dec 30's (step#7747).  One before the record that the change
leaves as it is (:attr:`PaydayMove.standing`) is itself.  A rebuilt one is the payday in the
same position after the last kept one, wherever every step to it is as long as before: Feb 13
rebuilt three days later is Feb 16, and June 19 paid before the holiday is June 18.  With
none kept the positions are counted from a paycheck both schedules have
(:attr:`PaydayMove.same_paycheck`).  Where the rhythm changed no position matches, and it is
the first new payday on or after the old one.

A module of its own since step#6852, whose work would have taken ``pay_period_lines`` past
1,000 lines.  Services-boundary discipline (``CLAUDE.md`` Architecture): two calendars in,
days out; no query, no write, no Flask symbol.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from itertools import chain, islice, takewhile

from app.services.pay_calendar import (
    DerivedPeriod,
    PayCalendar,
    era_index_at,
    payday_covering,
    payday_on_or_after,
    paydays_from,
    span_starting_on_or_after,
)
from app.services.pay_rhythm import FixedDays
from app.utils.dates import CALENDAR_DATE_MIN


@dataclass(frozen=True)
class PaydayMove:
    """An owner's calendar either side of one change of their paydays.

    Attributes:
        before: The calendar as it stands, or ``None`` where there is none to read: no
            payday yet, or a schedule the application cannot derive, which a reset repairs.
        after: The calendar the change leaves.  A payday not saved yet carries a
            placeholder id no row has, so the calendar answers for it as it will once it is.
    """

    before: PayCalendar | None
    after: PayCalendar

    @cached_property
    def kept(self) -> dict[date, date]:
        """Each payday saved before and after by the same row, with its day now, in order.

        **Read off the rows and never handed in**: the two calendars say which row is on
        which day, so a change cannot name a paycheck the calendars do not.
        """
        if self.before is None:
            return {}
        now = dict(self.after.paydays)
        return {
            payday: now[row_id]
            for row_id, payday in sorted(self.before.paydays, key=lambda saved: saved[1])
            if row_id in now
        }

    @cached_property
    def standing(self) -> frozenset[date]:
        """The paydays the change leaves as they are, on both sides of the record.

        Each of :attr:`kept` still on its day, and each one before the first of them that both
        calendars know with the same paydays from it on.  An owner who has said when their
        paychecks began has paydays before the first recorded one, and an item may start on
        one (step#1084).
        **It is the same paycheck only where every one after it is the same too**: earlier
        paychecks added on another rhythm can land on an old payday with more of them
        between it and the record, and a place counted from it would be another paycheck's.

        With none kept they are asked before the later of the two first recorded paydays,
        from which :attr:`same_paycheck` counts.
        """
        if self.before is None:
            return frozenset()
        opens = max(self.before.opening_bound(), self.after.opening_bound())
        first_was, first_now = next(iter(self.kept.items()), (opens, opens))
        earlier = zip(
            reversed(list(_paydays_before(self.before, first_was))),
            reversed(list(_paydays_before(self.after, first_now))),
        )
        alike = takewhile(lambda pair: pair[0] == pair[1], earlier)
        return frozenset(
            was for was, now in chain(self.kept.items(), alike) if was == now
        )

    @property
    def last_kept(self) -> date | None:
        """The last payday whose row the change keeps, or ``None`` when it keeps none."""
        return max(self.kept, default=None)

    @property
    def same_paycheck(self) -> tuple[date, date] | None:
        """A payday, and the one its paycheck has afterwards: where positions are counted from.

        The last one whose row is kept, with its day now.  **With none kept it is the paycheck
        holding the later of the two first paydays**, on either side: with the first payday
        corrected from Jan 2 to Dec 30, Jan 2's paycheck is Dec 30's, and corrected to Jan 5
        it is Jan 5's.  Counted from each first payday instead, a schedule taken two paychecks
        further back on the same paydays would move a bill that starts Jan 2 to Dec 5.

        Returns:
            ``(before, after)``, or ``None`` with nothing kept and no :attr:`before` to read.
        """
        if self.last_kept is not None:
            return self.last_kept, self.kept[self.last_kept]
        if self.before is None:
            return None
        shared = max(self.before.opening_bound(), self.after.opening_bound())
        return payday_covering(self.before, shared), payday_covering(self.after, shared)

    def taken_by(self, payday: date) -> date | None:
        """Return the payday that takes *payday*'s place (the module docstring's rule).

        Args:
            payday: A payday of :attr:`before`, saved or projected.

        Returns:
            Its day afterwards, or ``None`` for a calendar left with no payday.
        """
        if payday in self.kept:
            return self.kept[payday]
        if payday in self.standing:
            return payday
        same_position = self._in_its_position(payday)
        if same_position is not None:
            return same_position
        opening = span_starting_on_or_after(self.after, payday)
        return None if opening is None else opening.start_date

    def paycheck_taking(self, payday: date) -> DerivedPeriod | None:
        """Return the paycheck that has afterwards what an owner put in *payday*'s by hand.

        **Where the rhythm changed it is the one that holds the old payday**, not the next to
        open: rent put in Apr 10's paycheck, with pay made monthly on the 1st, is paid by Apr
        1's.  In May 1's it would be paid beside May's.

        Args:
            payday: A payday of :attr:`before`.

        Returns:
            The paycheck, saved or projected; the first one for a payday before them all.
        """
        now = self.taken_by(payday) if self.keeps_its_rhythm(payday) else payday
        return self.after.span_containing(max(now, self.after.opening_bound()))

    def day_taking(self, day: date) -> date:
        """Return the day a setting dated *day* is dated afterwards.

        For a setting that starts with a paycheck and is stored as its payday (step#6852): the
        first paycheck from *day* on is the one that reads it, and it goes where that one does.
        Gas set to go back to checking starting with Jun 19 goes back from Jun 18, paid that
        day for the holiday, and from Jun 22 paid then.

        **The day stands wherever moving it could lose what its owner picked**:

        * Where the rhythm changed no paycheck takes the old one's place.  Jun 19 with pay
          made every three weeks from Jun 5 is first read by Jun 26, and by Jun 19 again once
          the mistake is put right.  Moved to Jun 26, it would then start with Jul 3.
        * So does a day left between two paydays that way, while the same paycheck is still
          the first to read it.  Every paycheck added later asks this again.
        * One before every payday :attr:`before` knows is on a paycheck its owner removed,
          and theirs again once they add it back.

        Args:
            day: The stored day, a payday or not.

        Returns:
            The day to store.
        """
        if self.before is None or payday_covering(self.before, day) is None:
            return day
        reads_it = payday_on_or_after(self.before, day)
        if reads_it is None or not self.keeps_its_rhythm(reads_it):
            return day
        now = self.taken_by(reads_it)
        if day != reads_it and payday_on_or_after(self.after, day) == now:
            return day
        return now

    def keeps_its_rhythm(self, payday: date) -> bool:
        """Whether the paydays from :attr:`same_paycheck` to *payday* only moved.

        Args:
            payday: A payday of :attr:`before`.

        Returns:
            ``True`` for one whose row is kept, on another day or not, for a :attr:`standing`
            one, and for one whose position after that paycheck means the same paycheck as
            before.
        """
        return (
            payday in self.kept or payday in self.standing
            or self._in_its_position(payday) is not None
        )

    def _in_its_position(self, payday: date) -> date | None:
        """Return the payday in *payday*'s position, or ``None`` where positions do not match.

        Args:
            payday: A payday of :attr:`before`.

        Returns:
            The payday as many steps after :attr:`same_paycheck`'s, where each step is of the
            same length as it was.  ``None`` for one before it.
        """
        same = self.same_paycheck
        if same is None or payday < same[0]:
            return None
        was, now = same
        if payday == was:
            return now
        old = []
        for day in paydays_after(self.before, was):
            if day > payday:
                break
            old.append(day)
        new = list(islice(paydays_after(self.after, now), len(old)))
        if [_step_to(self.before, day) for day in old] != [
            _step_to(self.after, day) for day in new
        ]:
            return None
        return new[-1]


def _paydays_before(calendar: PayCalendar, day: date) -> Iterator[date]:
    """Yield the paydays *calendar* knows before *day*."""
    return takewhile(lambda payday: payday < day, paydays_from(calendar, CALENDAR_DATE_MIN))


def paydays_after(calendar: PayCalendar, day: date) -> Iterator[date]:
    """Yield *calendar*'s paydays after *day*, saved and then projected."""
    return (payday for payday in paydays_from(calendar, day) if payday > day)


def _step_to(calendar: PayCalendar, payday: date) -> object:
    """Return how long the step to *payday* is, as two calendars' steps are compared.

    Args:
        calendar: The calendar *payday* is of.
        payday: One of its paydays.

    Returns:
        The number of days for a fixed count of them; for a rhythm counted by the month,
        its kind, since moving the day of the month leaves one paycheck (or two) a month.
    """
    cadence = calendar.eras[era_index_at(calendar.eras, payday)].rhythm.cadence
    return cadence if isinstance(cadence, FixedDays) else type(cadence)


__all__ = ["PaydayMove", "paydays_after"]
