"""
Shekel Budget App -- The dates a schedule's line gives its places, and which rows move onto them

A recurring definition's line is its occurrences in order, and a row is known by its
place in it (step#5216, **ruling#5682**).  A change of when the bills fall due gives the
same places new dates: an edit of the schedule, a rebuilt pay calendar, a card's corrected
terms.  :class:`LineDates` is one maintain pass's answer to what each row then does.

**An unpaid row moves to its place's new date only when that date is today or later**
(**ruling#5204**), and otherwise keeps the day it has: rent on the 25th moved to the 10th
on the 16th stays due the 25th this month and falls due the 10th from the next.  The rule
stores what the owner stated, so which rows stay is worked out here at each pass.  **A save
that changes the end stores one cut from it** (task#6585,
:meth:`~app.services.line_places.DefinitionLine.dates_begin`): its end is asked of the day such a
row is due, and may delete the row that shows it.

**A line's dates change in two ways that only move them**, a payday rebuilt on another day
(:mod:`app.services.pay_period_lines`) and a card's corrected terms
(:mod:`app.services.card_payment_lines`).  Both restate where the line starts, by a rule of
their own, and both read the line as if it had no end (:func:`without_its_end`) and move an
end date with the last bill it admits (:func:`last_admitted`, :func:`end_that_follows`).

**A bill from before the current dates is dropped by its owner's word alone**
(:func:`stays_from_before`, task#6607): it is dated by its own row, so a pass that deleted it
would delete it for good.

**So a row's ``occurs_on`` is its date and not its name.**  It equals the walk's date for
the row's place while the row moves with its line, and parts from it for a row that kept
its old day, a settled one and a deleted one, none of which a re-dating writes.

Services-boundary discipline (``CLAUDE.md`` Architecture): rows and plain values in, an
answer out; no Flask symbol, no query, no write, and today is handed in.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.card_row_dates import RowDates
from app.services.card_statement import DueDateSchedule
from app.services.card_today import date_its_owner_gave, sits_off_its_rule_day
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    NEVER_ENDS,
    Closing,
    Occurrence,
    OccurrencePlacement,
    RecurrenceSpec,
    ResolvedRecurrence,
    RowsComeOn,
    RuleReading,
    books_admit,
    occurrences,
    resolve,
)
from app.utils.dates import CALENDAR_DATE_MAX
from app.utils.leftover import EnvelopePaychecks


@dataclass(frozen=True)
class LineDates:
    """What one pass reads of a definition's line: each place's date, and who moves to it.

    Attributes:
        resolved: The definition's recurrence, whose current dates start at its
            ``starts_at_place`` and stop at its ``closing``.
        dates: ``{place: placement}`` for every occurrence the walk names through the
            schedule's horizon.  Which of them a row moves to, :meth:`moves` says.  **One the
            books hold is among them**: left out, the row had no date of its line's and the
            pass deleted an unpaid bill with no word.
        calendar: The owner's pay calendar.
        today: The owner's day.
        comes_on: What the save this pass is says of its rows
            (:class:`~app.services.recurrence.RowsComeOn`), or ``None`` for a pass that is no
            save.  Read for the place its date was typed for, whose row moves wherever its
            owner put it; for whether it changes when the definition ends
            (:func:`stays_from_before`); and for the rows their owner put where they are
            (:meth:`_day_put_by_hand`).
    """

    resolved: ResolvedRecurrence
    calendar: PayCalendar
    today: date
    dates: Mapping[int, OccurrencePlacement] = field(default_factory=dict)
    comes_on: RowsComeOn | None = None

    @property
    def changes_the_end(self) -> bool:
        """Whether this pass is a save whose owner changed when the definition ends."""
        return self.comes_on is not None and self.comes_on.changes_the_end

    @classmethod
    def of(
        cls, reading: RuleReading, calendar: PayCalendar, today: date, *,
        comes_on: RowsComeOn | None = None,
    ) -> "LineDates | None":
        """Return the line's dates from one reading of its definition.

        Args:
            reading: The definition's meaning and the walk of it, the occurrences its
                books drop included.
            calendar: See :attr:`calendar`.
            today: See :attr:`today`.
            comes_on: See :attr:`comes_on`.

        Returns:
            The :class:`LineDates`, or ``None`` for a definition with no dates: one that
            does not repeat, or an owner with no pay periods.
        """
        if reading.resolved is None:
            return None
        return cls(
            resolved=reading.resolved,
            calendar=calendar,
            today=today,
            dates={
                placement.place_in_line: placement
                for placement in (*reading.placements, *reading.below_the_books)
            },
            comes_on=comes_on,
        )

    def _has_passed(self, placement: OccurrencePlacement) -> bool:
        """Whether the date of *placement*, one of the line's, has passed (:func:`has_passed`)."""
        return has_passed(self.resolved, self.calendar, placement.occurrence, self.today)

    def moves(self, row: Transaction | Transfer) -> OccurrencePlacement | None:
        """Return the placement *row* moves to, or ``None`` when it stays where it is.

        **Every unpaid row of the line is asked, wherever it sits**: one left in a
        paycheck that has ended is the same bill, and its place's new date can be ahead.
        A row the owner gave a price of its own moves with it (**ruling#5682**: what the
        owner did to an occurrence belongs to its place), and so does one holding their
        records.

        **A row whose new date no saved paycheck holds stays until one does** (task#6408),
        where the pass does not delete it to be written again: one with a price or records of
        its own, or left over from an ended paycheck.  The pass that fills the paycheck moves
        it there (:func:`~app.services.recurrence_engine.fill_the_line`).

        Args:
            row: A row of the definition, before any write.

        Returns:
            The placement whose date and paycheck it takes.  ``None`` for a row with no
            place, one already on its place's date, a settled or deleted one (a deleted
            one moves when it is restored), one whose new date has passed
            (:func:`has_passed`) or is in no saved paycheck, and one whose owner put it on
            another date or in another paycheck
            (:func:`~app.services.card_today.sits_off_its_rule_day`), which is theirs
            until they type a date for it.  **That date is the later word**: a bill carried
            into the next paycheck and then typed as due the 25th is due the 25th
            (**ruling#5860**), where a later one also moved by hand stays.
        """
        placement = self.dates.get(row.place_in_line)
        if placement is None:
            return None
        if row.is_deleted or (row.status is not None and row.status.is_immutable):
            return None
        put_on = self._day_put_by_hand(row)
        if not takes_its_new_day(
            placement, is_past=self._has_passed(placement),
            is_there_now=row.occurs_on == placement.occurrence and (
                put_on is None or put_on == placement.occurrence
            ),
            by_hand=put_on is not None,
            is_typed=(
                self.comes_on is not None
                and row.place_in_line == self.comes_on.typed_place
            ),
        ):
            return None
        return placement

    def _day_put_by_hand(self, row: Transaction | Transfer) -> date | None:
        """Return the day *row* is due where its owner put it there, else ``None``.

        **An edit's is the one it replaces** (step#5216's Decision for its task#6408).
        February's $100.00 typed as $123.45 sits in Feb 6's paycheck, the payday on or after
        the 1st.  A save that changes "Funded from" to the paycheck it falls in, Jan 23's, is
        not its owner moving it, so it goes to the date typed as the others do.

        Args:
            row: An unpaid row of the line, before any write.

        Returns:
            What the save asked before it wrote the schedule
            (:attr:`~app.services.recurrence.RowsComeOn.put_by_hand`); on any other pass,
            :func:`day_put_by_hand` of the schedule as it stands.
        """
        if self.comes_on is not None and self.comes_on.put_by_hand is not None:
            return dict(self.comes_on.put_by_hand).get(row.id)
        return day_put_by_hand(row, self.calendar)

    def leaves_on_its_own_day(self, row: Transaction | Transfer) -> bool:
        """Whether *row* answers an occurrence of the line on a date the walk does not give it.

        The rows a pass keeps though no date it walks is theirs, and never deletes as
        dropped:

        * **one at a place before the current dates start** (``starts_at_place``,
          **ruling#5685**): an occurrence of the dates before a re-dating, which stays but
          for an end this pass's save sets before it (:func:`stays_from_before`);
        * **one whose place's new date has passed** (**ruling#5204**, :func:`has_passed`).

        Args:
            row: A row of the definition, dated, before any write.

        Returns:
            ``True`` when the row keeps its own day.
        """
        place = row.place_in_line
        if place is None:
            return False
        if place < self.resolved.starts_at_place:
            return stays_from_before(
                self.resolved, place, row.occurs_on,
                changes_the_end=self.changes_the_end,
            )
        placement = self.dates.get(place)
        return (
            placement is not None
            and placement.occurrence != row.occurs_on
            and self._has_passed(placement)
        )


def put_by_hand(row: Transaction | Transfer, calendar: PayCalendar) -> bool:
    """Whether *row*'s owner put it on another date or in another paycheck themselves.

    Args:
        row: A row answering an occurrence.
        calendar: The owner's pay calendar.

    Returns:
        ``True`` for a row changed by hand that sits off its rule's day
        (:func:`~app.services.card_today.sits_off_its_rule_day`).  One given a price of its
        own alone is on that day, and moves with its line.
    """
    return bool(row.is_override) and sits_off_its_rule_day(row, calendar)


def day_put_by_hand(row: Transaction | Transfer, calendar: PayCalendar) -> date | None:
    """Return the day *row* is due where its owner put it there, or ``None``.

    Args:
        row: A row answering an occurrence.
        calendar: The owner's pay calendar.

    Returns:
        ``None`` for a row :func:`put_by_hand` does not find.  Else the day its owner gave it
        on a card (:func:`~app.services.card_today.date_its_owner_gave`), and the date it
        answers where they gave it none: it is in another paycheck alone.
    """
    if not put_by_hand(row, calendar):
        return None
    return date_its_owner_gave(row, calendar) or row.occurs_on


def day_due(row: Transaction | Transfer) -> date:
    """Return the day *row* is due, as its item's edit page names it.

    Args:
        row: A row answering an occurrence.

    Returns:
        :meth:`~app.services.card_row_dates.RowDates.day_named`'s, off the dates it holds.
    """
    return RowDates.of(row).day_named(row.occurs_on, is_held=bool(row.is_override))


def has_passed(
    resolved: ResolvedRecurrence, calendar: PayCalendar, day: date, today: date,
) -> bool:
    """Whether *day*, a date of a schedule, is one nothing unpaid can be due on any more.

    **One an opening balance counts has passed, the day its account opens** (a Decision on
    step#5216, task#6738).  What the account held at the end of that day has the day's money
    in it, so a bill put there would never leave the account.  No account opens after today,
    so it is today at the latest, and the next day it is before today like any other.

    Asked of every date a schedule gives, so all of them read that one day alike: which row a
    pass moves (:class:`LineDates`), whether a place no row holds is still to be paid
    (:meth:`~app.services.line_places.DefinitionLine.places`), what a date gone by says of
    each bill (:mod:`app.services.next_due`), where a new repeat starts by itself
    (:meth:`~app.services.new_rhythm.NewRhythm.proposed`) and the edit page's list
    (:mod:`app.services.coming_dates`).

    Args:
        resolved: The schedule, its accounts' openings attached.
        calendar: The owner's pay calendar.
        day: One of its dates.
        today: The owner's day.

    Returns:
        ``True`` before today, and for a day whose row an opening balance would hold
        (:func:`~app.services.recurrence.books_admit`).
    """
    return day < today or not books_admit(resolved, calendar, day)


def takes_its_new_day(
    new: OccurrencePlacement, *, is_past: bool, is_there_now: bool, by_hand: bool,
    is_typed: bool,
) -> bool:
    """Whether an unpaid row moves to *new*, the date its line now gives it.

    The maintain pass asks it of each row it holds, and the edit page's list of each it shows
    (:mod:`app.services.coming_dates`).

    Args:
        new: That date, and the paycheck that funds it.
        is_past: Whether it is one nothing unpaid can be due on (:func:`has_passed`).
        is_there_now: Whether *new*'s date is the one its row answers and the day it is due.
        by_hand: Whether its owner put its row where it is (:func:`put_by_hand`).
        is_typed: Whether the save was given *new*'s date for this very occurrence.

    Returns:
        ``True`` for another day than it has, not passed (**ruling#5204**) and in a
        saved paycheck, unless its owner put the row elsewhere.  **A date typed for it since
        is the later word**: a bill carried into the next paycheck and then typed as due the
        25th is due the 25th (**ruling#5860**), where a later one also moved by hand stays.
        On a card it is the later word than the date its owner gave one too: a bill of Mar
        25 dated Apr 10 is due Mar 25 again once that is typed for it.
    """
    return (
        new.period is not None and new.period.period_id is not None
        and not is_there_now and not is_past
        and (is_typed or not by_hand)
    )


def stays_from_before(
    resolved: ResolvedRecurrence, place_in_line: int, day: date, *,
    changes_the_end: bool,
) -> bool:
    """Whether an unpaid bill from before a schedule's current dates is still due on *day*.

    **Its row alone holds its day** (**ruling#5685**), so nothing plans it again once it is
    deleted, and only its owner says it is not owed (task#6607): by changing when the bill
    ends to a day before it, which the edit page's list names it under before the save.

    **No later pass asks that end again.**  New paydays can move it: $50.00 due Feb 28 beside
    a schedule from Mar 1, ended Feb 28, whose Mar 1 becomes Feb 27, ends Feb 26 so that Feb
    27's stays stopped.  **Nor does a loan's payoff stop one**: the payment that paid the loan
    off can be deleted, and then every date the schedule gives is back and this one is not.

    Args:
        resolved: The schedule, its end the one that stops it.
        place_in_line: The bill's place, before ``resolved.starts_at_place``.
        day: The day it is due.
        changes_the_end: Whether what is being asked about is a save whose owner changed
            when the definition ends.

    Returns:
        ``False`` only for one past the end such a save states.
    """
    return not changes_the_end or resolved.closing.authored.admits(
        place_in_line=place_in_line, occurrence=day,
    )


def schedule_names(
    resolved: ResolvedRecurrence, calendar: PayCalendar, row: Transaction | Transfer, *,
    changes_the_end: bool,
) -> bool:
    """Whether *row* still answers one of a schedule's occurrences.

    Asked of a row its owner changed by hand, which no pass removes (step#5216, its
    task#6204): off the schedule it stays due beside the schedule's own dates, so its
    owner is asked whether to keep it.

    **A re-dating takes no row off its schedule** (**ruling#5682**): a place's date moves,
    whether to a day in the past, inside the definition's books or past the saved
    paychecks, and the place is still there.  A change of how often it repeats
    (**ruling#5684**) does, and so does an end set before it.

    Args:
        resolved: The schedule, its end the one that stops it.
        calendar: The owner's pay calendar.
        row: A dated row of the definition, holding the place it has under *resolved*.
            Read for ``place_in_line`` and ``occurs_on`` alone.
        changes_the_end: See :func:`stays_from_before`.

    Returns:
        Whether the line reaches its place.  ``False`` for a row with none: which row answers
        each date was settled when the line began (:mod:`app.services.line_start`), and one
        left out then is off the schedule whatever its dates become.
    """
    place = row.place_in_line
    if place is None:
        return False
    if place < resolved.starts_at_place:
        return stays_from_before(
            resolved, place, row.occurs_on, changes_the_end=changes_the_end,
        )
    return any(
        occurrence.place_in_line == place
        for occurrence in occurrences(resolved, calendar, through=CALENDAR_DATE_MAX)
    )


def endless(resolved: ResolvedRecurrence) -> ResolvedRecurrence:
    """Return *resolved* as if it had no end: which dates its end admits is not asked."""
    return replace(resolved, closing=Closing(authored=NEVER_ENDS))


def without_its_end(
    spec: RecurrenceSpec, calendar: PayCalendar, *,
    due_dates: DueDateSchedule | None = None,
    envelopes: EnvelopePaychecks = EnvelopePaychecks(),
) -> Iterator[Occurrence]:
    """Yield *spec*'s occurrences as if it had no end, through the calendar's last day.

    Args:
        spec: The recurrence as stored, or as it is about to be.
        calendar: The calendar to walk it on.
        due_dates: The card's due dates, for a repeat on each statement's due date; a
            repeat of any other kind reads none.
        envelopes: The paychecks its definition is an envelope in, where it can be one.

    Returns:
        Its occurrences in order: which of them its end admits is the caller's question.
    """
    resolved = resolve(spec, calendar).as_envelopes_in(envelopes, calendar)
    return occurrences(
        endless(replace(resolved, due_dates=due_dates)), calendar,
        through=CALENDAR_DATE_MAX,
    )


def last_admitted(line: Iterator[Occurrence], end: date) -> Occurrence | None:
    """Return the last occurrence of *line* on or before *end*, or ``None`` for none.

    Args:
        line: A line's occurrences in order (:func:`without_its_end`).
        end: The date it stops on.

    Returns:
        The last bill an end on that date admits.
    """
    last = None
    for occurrence in line:
        if occurrence.day > end:
            break
        last = occurrence
    return last


def end_that_follows(end: date, last_place: int, line: Iterator[Occurrence]) -> date:
    """Return the date *end* becomes when a line's dates only moved, so it admits the same bills.

    To the last bill's new date when that is later; to the day before the next one's when
    that now falls inside it.  **An end date follows the last bill it admits**
    (**ruling#5682**: no bill is created or dropped).  A card payment due on
    the 27th that ends Mar 31, the due day corrected to the 2nd: Mar 27's is due Apr 2, and
    an end left on Mar 31 would drop it.

    Args:
        end: The end date as stored.
        last_place: The place of the last bill it admits (:func:`last_admitted`).
        line: The line's occurrences on its new dates (:func:`without_its_end`), starting
            at that place or before.

    Returns:
        The end date to store.
    """
    days = {}
    for occurrence in line:
        days[occurrence.place_in_line] = occurrence.day
        if occurrence.place_in_line > last_place:
            break
    following = days.get(last_place + 1)
    if following is not None and following <= end:
        return following - timedelta(days=1)
    return max(end, days.get(last_place, end))


__all__ = [
    "LineDates",
    "day_due",
    "day_put_by_hand",
    "end_that_follows",
    "endless",
    "has_passed",
    "last_admitted",
    "put_by_hand",
    "schedule_names",
    "stays_from_before",
    "takes_its_new_day",
    "without_its_end",
]
