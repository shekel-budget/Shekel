"""
Shekel Budget App -- The dates a schedule's line gives its places, and which rows move onto them

A recurring definition's line is its occurrences in order, and a row is known by its
place in it (step#5216, **ruling#5682**).  A change of when the bills fall due gives the
same places new dates: an edit of the schedule, a rebuilt pay calendar, a card's corrected
terms.  :class:`LineDates` is one maintain pass's answer to what each row then does.

**Each place has the date its own terms give it** (step#5218): rent on the 25th moved to the
10th on the 16th is due the 25th this month, under the terms it was planned by, and the 10th
from the next.  So most changes leave a row on its place's date.

**An unpaid row moves to its place's new date only when that date is today or later**
(**ruling#5204**), and otherwise keeps the day it has.  New paydays and a card's corrected
terms change the dates of places already due, so which rows stay is worked out here at each
pass (:meth:`LineDates.is_on_its_own_day`), and the schedule's end is asked of the day such a
row is due.

**A line's dates change in two ways that only move them**, a payday rebuilt on another day
(:mod:`app.services.pay_period_lines`) and a card's corrected terms
(:mod:`app.services.card_payment_lines`).  What both do to the line itself is
:mod:`app.services._moved_line`'s.

**So a row's ``occurs_on`` is its date and not its name.**  It equals the walk's date for
the row's place while the row moves with its line, and parts from it for a row that kept
its old day and a settled one, neither of which a re-dating writes.  **One act writes both:** a
saved payday put on another day (:mod:`app.services.rows_on_a_payday`), whose day a row was a
copy of, paid or not.

Services-boundary discipline (``CLAUDE.md`` Architecture): rows and plain values in, an
answer out; no Flask symbol, no query, no write, and today is handed in.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property

from app.enums import RecurrenceUnitEnum
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.card_row_dates import RowDates
from app.services.card_today import date_its_owner_gave
from app.services.definition_accounts import (
    MoneyAccounts,
    accounts_of,
    keeps_its_accounts,
)
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    NEVER_ENDS,
    Closing,
    Occurrence,
    OccurrencePlacement,
    ResolvedRecurrence,
    RowsComeOn,
    RuleReading,
    books_admit,
    follows_card_due_dates,
    leaving_day,
    occurrences,
    placed_if_saved,
)
from app.services.rule_day import sits_off_its_rule_day
from app.services.saved_money_day import is_on_a_card
from app.utils.by_day import ByDay
from app.utils.dates import CALENDAR_DATE_MAX
from app.utils.leftover import EnvelopePaychecks
from app.utils.money_day import ClosedDays


@dataclass(frozen=True)
class LineDates:
    """What one pass reads of a definition's line: each place's date, and who moves to it.

    Attributes:
        resolved: The definition's recurrence: its line, each place under its own terms,
            and what stops it.
        dates: ``{place: placement}`` for every occurrence the walk names through the
            schedule's horizon.  Which of them a row moves to, :meth:`moves` says.  **One the
            books hold is among them**: left out, the row had no date of its line's and the
            pass deleted an unpaid bill with no word.
        calendar: The owner's pay calendar.
        today: The owner's day.
        comes_on: What the save this pass is says of its rows
            (:class:`~app.services.recurrence.RowsComeOn`), or ``None`` for a pass that is no
            save.  Read for the place its date was typed for, whose row moves wherever its
            owner put it, for the rows their owner put where they are
            (:meth:`_day_put_by_hand`), and for the paycheck the schedule had put the others in
            (:meth:`_goes_with_its_money`).
    """

    resolved: ResolvedRecurrence
    calendar: PayCalendar
    today: date
    dates: Mapping[int, OccurrencePlacement] = field(default_factory=dict)
    comes_on: RowsComeOn | None = None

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
        return has_passed(
            self.resolved, self.calendar,
            Occurrence(placement.place_in_line, placement.occurrence), self.today,
        )

    @cached_property
    def gone_by(self) -> Mapping[int, date]:
        """The places whose date has passed, with that date, whatever the schedule's end."""
        return {
            occurrence.place_in_line: occurrence.day
            for occurrence in occurrences(
                endless(self.resolved), self.calendar, through=self.today,
            )
            if has_passed(self.resolved, self.calendar, occurrence, self.today)
        }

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
            place, one already where it puts it
            (:func:`stands_on_its_new_day`), a settled one, one whose new date has passed
            (:func:`has_passed`) or is in no saved paycheck, one kept on a card the rest have
            left (:func:`keeps_its_cards_day`), and one whose owner put it on
            another date or in another paycheck
            (:func:`~app.services.rule_day.sits_off_its_rule_day`), which is theirs
            until they type a date for it.  **That date is the later word**: a bill carried
            into the next paycheck and then typed as due the 25th is due the 25th
            (**ruling#5860**), where a later one also moved by hand stays.
        """
        placement = self.dates.get(row.place_in_line)
        if placement is None:
            return None
        if row.status is not None and row.status.is_immutable:
            return None
        put_on = self._day_put_by_hand(row)
        if not takes_its_new_day(
            placement, is_past=self._has_passed(placement),
            is_there_now=stands_on_its_new_day(
                placement, answers=row.occurs_on, put_on=put_on,
                goes_elsewhere=self._goes_with_its_money(row, placement),
            ),
            by_hand=put_on is not None or self._keeps_its_cards_day(
                row, placement.occurrence,
            ),
            is_typed=(
                self.comes_on is not None
                and row.place_in_line == self.comes_on.typed_place
            ),
        ):
            return None
        return placement

    def _goes_with_its_money(
        self, row: Transaction | Transfer, placement: OccurrencePlacement,
    ) -> bool:
        """Whether the save this pass is takes *row*'s money out of the paycheck it is in.

        See :func:`goes_with_its_money`.  ``False`` on any other pass, which changes nothing of
        the day a bill's money leaves.
        """
        if self.comes_on is None or self.comes_on.was is None:
            return False
        return goes_with_its_money(
            row, self.resolved, self.calendar,
            Occurrence(placement.place_in_line, placement.occurrence),
            was=(self.comes_on.was,),
        )

    def _keeps_its_cards_day(self, row: Transaction | Transfer, day: date) -> bool:
        """Whether *day*, the date *row*'s place has, is another card's than its own.

        See :func:`keeps_its_cards_day`.
        """
        return keeps_its_cards_day(
            row, accounts_of(row.template),
            self.resolved.terms_at(row.place_in_line).unit, day,
        )

    def comes_due_later(self, row: Transaction | Transfer) -> bool:
        """Whether *row*'s place now has a date still to come that an unpaid row there goes to.

        **Asked of a hidden row, before it is back** (step#5217): July's $50.00, hidden with
        its item and due Jul 10, is September's once the item is made to repeat every 3
        months, next due Sep 10.  :meth:`moves` answers for a row that is showing, and only
        once a saved paycheck holds the date.

        Args:
            row: An unpaid row of the definition, hidden or not.

        Returns:
            ``False`` for a row that keeps the day it has: one with no place, one whose place
            no terms name, or whose date has passed or is past the end, and one its owner put
            where it is.
        """
        place = row.place_in_line
        if place is None or place in self.gone_by or not self.resolved.names(place):
            return False
        day = next(
            occurrence.day for occurrence in occurrences(
                endless(self.resolved), self.calendar, through=CALENDAR_DATE_MAX,
            ) if occurrence.place_in_line == place
        )
        return self.resolved.closing.end_admits(
            place_in_line=place, occurrence=day,
        ) and not (
            put_by_hand(row, self.calendar) or self._keeps_its_cards_day(row, day)
        )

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

    def is_on_its_own_day(self, place: int | None, occurs_on: date) -> bool:
        """Whether a row's place gives it no date it could move to, so its own day stands.

        Two rows are, and each is judged by the day it is due and not by the walk's
        (:meth:`names`):

        * **one at a place no terms name** (:meth:`~app.services.recurrence
          .ResolvedRecurrence.names`): April's rent, paid ahead of an ended line that was
          started again from May 25, and then marked unpaid;
        * **one whose place's date has passed and is another** (**ruling#5204**,
          :func:`has_passed`): a card payment due the 27th whose due day was corrected to the
          2nd on the 10th.

        Args:
            place: The row's place in the line, before any write, or ``None``.
            occurs_on: The date it answers.

        Returns:
            ``False`` for a row with no place: which row answers each date was settled when
            the line began (:mod:`app.services.line_start`).
        """
        if place is None:
            return False
        if not self.resolved.names(place):
            return True
        return self.gone_by.get(place, occurs_on) != occurs_on

    def names(self, place: int | None, occurs_on: date) -> bool:
        """Whether a row still answers one of the schedule's occurrences.

        Asked by a pass of the rows it might remove, and of a row its owner changed by hand,
        which no pass removes (step#5216, its task#6204): off the schedule it stays due
        beside the schedule's own dates, so its owner is asked whether to keep it.

        **A re-dating takes no row off its schedule** (**ruling#5682**): a place's date moves,
        whether to a day in the past, inside the definition's books or past the saved
        paychecks, and the place is still there.  A change of how often it repeats
        (**ruling#5684**) does, and so does an end set before it.

        **A loan's payoff stops none on its own day**: the payment that paid the loan off can
        be deleted, and then every date the schedule gives is back and that one is not.

        Args:
            place: The row's place under :attr:`resolved`, or ``None``.
            occurs_on: The date it answers.

        Returns:
            Whether the line reaches its place; for one on its own day
            (:meth:`is_on_its_own_day`), whether the end its owner stated leaves that day.
            ``False`` for a row with no place, which one left out as the line began has none
            of whatever its dates become.
        """
        if place is None:
            return False
        if self.is_on_its_own_day(place, occurs_on):
            return self.resolved.closing.end_admits(
                place_in_line=place, occurrence=occurs_on,
            )
        return any(
            occurrence.place_in_line == place
            for occurrence in occurrences(
                self.resolved, self.calendar, through=CALENDAR_DATE_MAX,
            )
        )


def put_by_hand(row: Transaction | Transfer, calendar: PayCalendar) -> bool:
    """Whether *row*'s owner put it on another date or in another paycheck themselves.

    Args:
        row: A row answering an occurrence.
        calendar: The owner's pay calendar.

    Returns:
        ``True`` for a row changed by hand that sits off its rule's day
        (:func:`~app.services.rule_day.sits_off_its_rule_day`).  One given a price of its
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
    resolved: ResolvedRecurrence, calendar: PayCalendar, occurrence: Occurrence,
    today: date,
) -> bool:
    """Whether *occurrence*, one of a schedule's, is on a day nothing unpaid can be due any more.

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
        occurrence: One of its occurrences.
        today: The owner's day.

    Returns:
        ``True`` before today, and for a day whose row an opening balance would hold
        (:func:`~app.services.recurrence.books_admit`).
    """
    return occurrence.day < today or not books_admit(resolved, calendar, occurrence)


def stands_on_its_new_day(
    new: OccurrencePlacement, *, answers: date, put_on: date | None, goes_elsewhere: bool,
) -> bool:
    """Whether an unpaid row is where *new* puts it already.

    **It is on its date, and what is changing did not take it to another paycheck.**  Which
    paycheck it sits in does not say so: a bill put in another one by hand, then handed back to
    its schedule for its price, is its owner's to move still (**ruling#5682**), and one whose
    "Funded from" is changed alone is not moved either.

    Args:
        new: The date the row's place has, and the paycheck that funds it.
        answers: The date the row answers now.
        put_on: The day it is due where its owner put it there (:func:`day_put_by_hand`), or
            ``None``.  One carried into the next paycheck and left due the 25th is on that date
            still, and only another one typed for it moves it.
        goes_elsewhere: :func:`goes_with_its_money`'s answer.
    """
    if answers != new.occurrence:
        return False
    if put_on is not None:
        return put_on == new.occurrence
    return not goes_elsewhere


def goes_with_its_money(
    row: Transaction | Transfer, now: ResolvedRecurrence, calendar: PayCalendar,
    one: Occurrence, *, was: Iterable[ResolvedRecurrence],
) -> bool:
    """Whether unpaid *row*, which keeps its date, leaves the paycheck its schedule had it in.

    **A bill is in the paycheck its money leaves from** (a Decision on step#1253), so what
    changes the day the money leaves can change the paycheck and not the date.  $500.00 due on
    a payday the banks are closed is that paycheck's while it comes out the day after, and the
    one before it is charged once its owner says the day before.  Putting it on a card or
    making it an envelope can do the same.

    **What the bank does is all that is compared, by the terms the row was planned under.**
    "Funded from" changed makes a bill due with a paycheck, which no bank moves, and it takes
    no saved row to another: one due Sunday, May 10 stays with those due on a weekday.

    **A row that stays on its account when its item goes to another is taken from its own**
    (:func:`~app.services.definition_accounts.keeps_its_accounts`): $75.00 typed over and kept
    on checking still waits for the bank, though the item is on a card.

    Args:
        row: The row, before any write but its owner's answer on which account it is.
        now: The schedule as it is, or as a save would leave it.
        calendar: The owner's pay calendar.
        one: The row's date, and its place in *now*.
        was: What may have said which paycheck it goes in, until now.

    Returns:
        ``True`` where the bank takes it on another day than by one of *was*, which puts it in
        the very paycheck it sits in, and *now* puts it in another.  ``False`` for a row
        *was* puts anywhere else: its owner put it there.
    """
    def sits_where(schedule: ResolvedRecurrence) -> bool:
        """Whether *schedule* puts the row in the paycheck it is in."""
        paycheck = placed_if_saved(schedule, calendar, one).period
        return paycheck is not None and paycheck.period_id == row.pay_period_id

    bank_now = now.closed_days
    if keeps_its_accounts(row):
        bank_now = replace(bank_now, on_a_card=ByDay(is_on_a_card(row)))
    return not sits_where(now) and any(
        sits_where(before) and leaving_day(before, calendar, one) != leaving_day(
            replace(before, closed_days=bank_now, envelopes=now.envelopes), calendar, one,
        )
        for before in was
    )


def comes_back_with_its_money(
    row: Transaction | Transfer, now: ResolvedRecurrence, calendar: PayCalendar,
    one: Occurrence,
) -> bool:
    """Whether an archived item's row is in another paycheck once it is back, on the same date.

    **No edit made while an item is archived reaches its rows**
    (:mod:`app.routes._unarchive_act`), and none is remembered, so each way its money could
    have left is asked of the paycheck it sits in: the business day before and the one after.
    The day it is due, as on a card, is in the paycheck of one of the two.  **One changed by
    hand comes back where it was.**

    Args:
        row: The row, unpaid.
        now: Its schedule as it is, or as a save would leave it.
        calendar: The owner's pay calendar.
        one: Its date, and its place in *now*.

    Returns:
        :func:`goes_with_its_money`'s answer over the two.
    """
    return not row.is_override and goes_with_its_money(
        row, now, calendar, one,
        was=(
            replace(
                now, closed_days=ClosedDays(before=before), envelopes=EnvelopePaychecks(),
            )
            for before in (True, False)
        ),
    )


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
        is_there_now: Whether its row is there already (:func:`stands_on_its_new_day`).
        by_hand: Whether its owner put its row where it is (:func:`put_by_hand`), or kept it
            on the card whose day it has (:func:`keeps_its_cards_day`).
        is_typed: Whether the save was given *new*'s date for this very occurrence.

    Returns:
        ``True`` for another day or paycheck than it has, not passed (**ruling#5204**) and in a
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


def keeps_its_cards_day(
    row: Transaction | Transfer, accounts: ByDay[MoneyAccounts],
    repeats_on: RecurrenceUnitEnum, day: date,
) -> bool:
    """Whether *day*, the date unpaid *row*'s line now gives it, is another card's than its own.

    **A payment on a card's due dates is due on the day of the card it goes to**
    (**ruling#2671**).  $350.00 typed for the Visa's Feb 27 and kept there when the rest go to
    an Amex due the 10th (**ruling#3230**) is still the Visa's, due Feb 27, and Feb 10 is no
    day of that card's.

    Args:
        row: An unpaid row of the line, before the pass writes it.
        accounts: What its item is on, by the day.
        repeats_on: The unit of the terms its place is planned under.
        day: The date they give it.

    Returns:
        ``True`` for one that stays on another account than its item gives *day*
        (:func:`~app.services.definition_accounts.keeps_its_accounts`).
    """
    return (
        follows_card_due_dates(repeats_on) and keeps_its_accounts(row)
        and row.to_account_id != accounts.on(day).to_account_id
    )


def endless(resolved: ResolvedRecurrence) -> ResolvedRecurrence:
    """Return *resolved* as if it had no end: which dates its end admits is not asked."""
    return replace(resolved, closing=Closing(authored=NEVER_ENDS))


__all__ = [
    "LineDates",
    "comes_back_with_its_money",
    "day_due",
    "day_put_by_hand",
    "endless",
    "goes_with_its_money",
    "has_passed",
    "keeps_its_cards_day",
    "put_by_hand",
    "stands_on_its_new_day",
    "takes_its_new_day",
]
