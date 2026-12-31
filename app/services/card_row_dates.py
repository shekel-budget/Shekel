"""
Shekel Budget App -- the dates a pass writes on a repeating row, on a card and off it

**ruling#4836**: each row of a repeating bill, or of a standing transfer, saves the
day it came onto its card (``on_card_from``), and its due date is worked out from that
day: the later of it and the day the rule gives the row
(:func:`~app.utils.due_days.day_on_a_card`, which says what a row dated earlier
costs).  A pass works every unheld row's date out again from the rule that names it, so a day kept
nowhere is lost on the next rename: the rule names the paycheck's first day, or a day of
the month already past, and a true-up made since holds the row.  A row left over from an
ended paycheck, on a date its rule names no more, keeps its own (ruling#4960).

:class:`RowDating` is which day that is, for one definition in one pass.  Both engines ask
it of every row they write, so the two kinds cannot come to date one differently, and the
read pass asks it for the walk the books bound (``balance_at.definition_card_days``,
task#4849), so a row is dropped or kept by the day it is given.  What it answers for a row
a card counts from its date:

* **A row the create form makes is on the card from the "Starts on" day typed**
  (**ruling#4837**), which is today where the box was left alone.  Typed Jan 18 on Jan 22 it
  is dated Jan 18, where a paycheck's repeat stores only the payday, Jan 16 (R-R16).
* **A row already on the card keeps its day**, through a rename, a new price or a new
  repeat: "Later edits can't change it."
* **A row an edit moves onto the card is on it from today** (ruling#2965,
  ruling#4598).
* **A row an edit adds is on it from the start typed in that edit**, or from today where
  the edit typed none.  Not where the definition named that occurrence already, and not in
  a paycheck over by then (:class:`~app.services.recurrence.RowsComeOn`): that charge was
  there before the edit, and its row is the next case's.
* **A row a pass that is no save adds is on it from its own day**, or from today where
  that is still ahead: a paycheck the schedule gained, an unarchive, a card payment the
  card's new terms move to another day.  The bill was there already, so a paycheck
  recorded late is not dated late, and a payment due on the 20th stays due then.
* **A deleted month brought back is on it from the day it was before**, or from today on a
  card it was not on (:meth:`RowDating.of_one_brought_back`, step#5217).

* **A row its item's answer for money left over turns into a bill is on it from today**
  (step#6530), and one turned into an envelope is on none.  The save of the answer dates
  it (:func:`dates_once_turned`), since the pass that follows may start on a later day.

**Off a card the day is ``None``** and the rule's day stands, as it does for an envelope,
which no card counts from its date (``balance_at._cash_plan.own_day_on_a_card``), and
for the card's own worked-out payment, whose rows are placed by its repeat
(ruling#2669, ruling#2671).  **Whether a row is an envelope is its own paycheck's answer**
(step#6530): one item can be an envelope in Dec 3's and a bill from Dec 17's on, so each
question here asks it for the paycheck the row is in, or the one the pass moves it to.

It reads today's date through :func:`~app.services.card_today.today_on_a_card` and the
definition's account by primary key; it writes nothing and imports no Flask.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import partial
from typing import TYPE_CHECKING, NamedTuple

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.card_today import today_on_a_card
from app.services.definition_accounts import (
    MoneyAccounts,
    accounts_of,
    accounts_on,
    accounts_taken,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import (
    OccurrencePlacement,
    ResolvedRecurrence,
    RowsComeOn,
    compute_due_date,
)
from app.utils.by_day import ByDay
from app.utils.due_days import day_on_a_card
from app.utils.leftover import LeftoverSetting, leftover_setting_of

if TYPE_CHECKING:
    from app.models.recurrence_rule import RecurrenceRule
    from app.services.recurring_definition import UnsavedDefinition


class RowDates(NamedTuple):
    """The dates a definition's pass writes on one row.

    Attributes:
        due_date: The day the row states it is due.  ``None`` only for a one-time row
            nobody gave a day (step#6536), which is due on its paycheck's first day, or
            *on_card_from* where that is later.
        on_card_from: The day it came onto its card, ``None`` for a row no card has
            counted from its date.
        first_due_on: The day its repeat gave it on the date it answers, before any card
            moved that day later (**ruling#5109**); ``None`` for a row no repeat wrote or
            kept.  Stated for a row a pass writes, moves to another date, or keeps holding
            none, and handed back as it is to every other.
        off_a_card: The day it would be due with no card dating it later, which says which
            account it is on
            (:attr:`~app.models._due_date.DueDatedMixin.day_off_a_card`).  Nothing stores
            it.  *first_due_on* is not it on a kept row: a change of which paycheck pays for
            the item moves this day and leaves that one.
    """

    due_date: date | None
    on_card_from: date | None
    first_due_on: date | None
    off_a_card: date

    @classmethod
    def of(cls, row: Transaction | Transfer) -> RowDates:
        """Return the dates *row* holds."""
        return cls(
            row.stated_due_date, row.on_card_from, row.first_due_on, row.day_off_a_card,
        )

    def day_named(self, occurs_on: date, *, is_held: bool) -> date:
        """Return the day its item's edit page says the row is due.

        **The schedule's date, unless it is due another day than its repeat gave it**
        (Decisions on step#5216, its tasks #6626 and #6758): a card dated it later, or its
        owner gave it a date.  $100.00 due Mar 10 and put on a card Mar 15 is due Mar 15.
        One paid by the first paycheck on or after its date is due on that payday, which is
        the day its repeat gave it: it is named by its date, and the page has its paycheck
        beside it.

        Read off the row alone, never off the schedule, which may have changed since it
        dated the row.

        Args:
            occurs_on: The date the row answers.
            is_held: Whether it was changed by hand, which holds every pass off its date.  One
                a pass dates can be due another day than its repeat first gave it with no card
                in it: its schedule has changed which paycheck pays for it.

        Returns:
            The day.
        """
        is_another_day = self.due_date != self.first_due_on and (
            is_held or self.due_date == self.on_card_from
        )
        return self.due_date if is_another_day else occurs_on

    def put_on(
        self, row: Transaction | Transfer, occurs_on: date | None, pay_period_id: int,
    ) -> None:
        """Write *row* onto the date its schedule now gives it, in that date's paycheck.

        The one write of a schedule re-dating a row (**ruling#5682**), whether an edit
        of the schedule or a rebuilt pay calendar moved the date.  A bill's goes through
        :func:`re_date_a_bill` and a transfer's through
        :func:`~app.services.transfer_service.re_date`, which move its accounts with it.  A
        payday put on another day writes it alone on the rows whose accounts are settled: one
        paid, hidden or put elsewhere by its owner (:mod:`app.services.rows_on_a_payday`).

        Args:
            row: The row.  Written through the ORM and not flushed.
            occurs_on: The date it answers from now on, ``None`` for one answering none.
            pay_period_id: The saved paycheck that funds that date.
        """
        row.occurs_on = occurs_on
        row.pay_period_id = pay_period_id
        row.stated_due_date = self.due_date
        row.on_card_from = self.on_card_from
        row.first_due_on = self.first_due_on


def _today_its_card_counts_from(definition: object, account_id: int) -> date | None:
    """Return the owner's day where *definition*'s rows are on a card, else ``None``.

    Args:
        definition: As :meth:`RowDating.of` takes it.
        account_id: The account they are on, a transfer's destination.

    Returns:
        :func:`~app.services.card_today.today_on_a_card`'s answer, and ``None`` for the
        card's own worked-out payment.  It says nothing of envelopes, which are a
        paycheck's fact: :class:`RowDating` asks that of each row.
    """
    today = today_on_a_card(db.session.get(Account, account_id))
    # The settings are read only for what reaches a card: nothing else has any.
    if today is None or getattr(definition, "card_payment_settings", None) is not None:
        return None
    return today


def _accounts_its_rows_are_on(
    definition: object, left: object,
) -> ByDay[OnItsAccount]:
    """Return the account each row of *definition* is on, and whether it is a card.

    Args:
        definition: As :meth:`RowDating.of` takes it.
        left: What its accounts are read off: itself, or what a save would leave it as.
    """
    return accounts_of(left).map(lambda accounts: OnItsAccount(
        accounts, _today_its_card_counts_from(definition, accounts.destination_id),
    ))


def _day_its_rule_gives(
    rule: RecurrenceRule | None, placement: OccurrencePlacement,
) -> date:
    """:func:`~app.services.recurrence.compute_due_date`, of a whole *placement*."""
    return compute_due_date(
        rule, placement.occurrence, placement.period,
        place_in_line=placement.place_in_line,
    )


class OnItsAccount(NamedTuple):
    """One account a definition's rows are on, and whether it is a card that dates them.

    Attributes:
        accounts: The account, or a transfer's two.
        today: The owner's day where the one the money arrives at is a card that counts rows
            from their dates, else ``None``, and then every row on it takes its rule's day.
            An envelope's row takes its rule's day on a card too.
    """

    accounts: MoneyAccounts
    today: date | None

    @property
    def account_id(self) -> int | None:
        """The one a card would be: a transfer's destination."""
        return self.accounts.destination_id

    def came_on(self, on_account: int | None, saved: date | None) -> date:
        """Return the day a STORED row came onto this card.

        The day it saved, where it is on this card and saved one.  **Any other row comes
        on today**: one on another account is arriving, and one here with no day saved
        was not counted from its date until now, its envelope just made a bill or its
        account just become a card.

        Args:
            on_account: The account the row is on, a transfer's destination.
            saved: Its ``on_card_from``.

        Returns:
            The day.  Asked only where :attr:`today` is not ``None``.
        """
        if saved is not None and on_account == self.account_id:
            return saved
        return self.today

    def came_on_by(self, day: date, on_account: int | None, saved: date | None) -> date:
        """Return :meth:`came_on`'s day for a row its schedule now gives *day*.

        **One set up to come on its card on a later day comes on by its new one**: a date
        typed is the day it is due (**ruling#5860**), never held back to the date it left.

        Args:
            day: The day its schedule gives it now.
            on_account: See :meth:`came_on`.
            saved: See :meth:`came_on`.
        """
        return min(self.came_on(on_account, saved), max(self.today, day))


@dataclass(frozen=True)
class RowDating:
    """How one pass dates the rows of one definition.

    Attributes:
        repeats_on: The day its repeat gives a row, for the date it answers, its place in
            the line and the paycheck it is in, before any card dates it later.  Never asked
            of a definition that does not repeat, or of the form preview's.
        accounts: The account each of its rows is on, by that day (step#5218): a bill moved
            to a card from Mar 1 is dated by the card from Mar 1's on.
        comes_on: What the definition's save says of the rows this pass adds, or
            ``None`` where the pass is no save of it
            (:attr:`~app.services.generation_schedule.GenerationSchedule.comes_on`).
        leftover: What the definition says happens to money left over, which says for
            each paycheck whether the row there is an envelope.
    """

    repeats_on: Callable[[OccurrencePlacement], date]
    accounts: ByDay[OnItsAccount]
    comes_on: RowsComeOn | None
    leftover: LeftoverSetting

    @classmethod
    def of(
        cls, definition: object, *, comes_on: RowsComeOn | None = None,
    ) -> RowDating:
        """Return how a pass over *definition* dates its rows.

        Args:
            definition: The transaction or transfer template, any edit of it applied, or
                the form preview's unsaved definition, its account chosen.
            comes_on: See :attr:`comes_on`.

        Returns:
            The :class:`RowDating`.
        """
        return cls(
            repeats_on=partial(
                _day_its_rule_gives, getattr(definition, "recurrence_rule", None),
            ),
            accounts=_accounts_its_rows_are_on(definition, definition),
            comes_on=comes_on,
            leftover=leftover_setting_of(definition),
        )

    @classmethod
    def once_saved(
        cls, template: object, left: UnsavedDefinition, repeat: ResolvedRecurrence,
        comes_on: RowsComeOn,
    ) -> RowDating:
        """Return how the pass of a save still to be made would date *template*'s rows.

        So an edit page says the day each will be due (a Decision on step#5216, task#6758).

        Args:
            template: The transaction or transfer template, before the save.
            left: The accounts and the answer for money left over the save leaves it with.
            repeat: What the save leaves its schedule meaning.
            comes_on: What the save says of the rows it adds.

        Returns:
            The :class:`RowDating`.
        """
        return cls(
            repeats_on=repeat.day_off_a_card,
            accounts=_accounts_its_rows_are_on(template, left),
            comes_on=comes_on,
            leftover=left.leftover_setting,
        )

    def _today_for(
        self, row: Transaction | Transfer, today: date | None,
        goes_to: DerivedPeriod | None = None,
    ) -> date | None:
        """Return *today* where a card counts *row* from its date, else ``None``.

        Args:
            row: A row of the definition.  A transfer is never an envelope.
            today: :attr:`OnItsAccount.today` of the account the pass leaves it on.
            goes_to: The paycheck the pass moves it to, whose answer says what it is from
                now on (step#6852): one going from an envelope's paycheck to a bill's comes
                onto the card.  ``None`` for one that stays, asked in the paycheck it is in.
        """
        if today is None or not isinstance(row, Transaction):
            return today
        if not self.leftover.changes:
            # One answer for every paycheck: which one the row is in is a load of its own
            # that nothing needs.
            payday = date.min
        elif goes_to is not None:
            payday = goes_to.start_date
        else:
            payday = row.payday
        return None if self.leftover.is_envelope_on(payday) else today

    def of_an_added_row(self, placement: OccurrencePlacement) -> RowDates:
        """Return the dates of a row a pass adds to its definition.

        Args:
            placement: The date it answers, its place in the line and the paycheck it is
                funded in.

        Returns:
            Its :class:`RowDates`: from the day the save says it comes on
            (:meth:`~app.services.recurrence.RowsComeOn.of`), else from its own day, or
            today while that is ahead.
        """
        rule_day, period = self.repeats_on(placement), placement.period
        today = self.accounts.on(rule_day).today
        if today is None or self.leftover.is_envelope_on(period.start_date):
            return RowDates(rule_day, None, rule_day, rule_day)
        stated = (
            None if self.comes_on is None
            else self.comes_on.of(placement.occurrence, period)
        )
        return _dates_since(
            min(today, rule_day) if stated is None else stated, rule_day, rule_day,
            rule_day,
        )

    def of_a_kept_row(
        self, row: Transaction | Transfer, period: DerivedPeriod | None,
        place_in_line: int | None,
    ) -> RowDates:
        """Return the dates an edit leaves on *row*, which goes on answering the date it does.

        Args:
            row: The row, before any write.
            period: The paycheck the rule funds its occurrence in, which is not the one
                it sits in when its owner moved it.  ``None`` for a row left over from an
                ended paycheck on a date the rule names no more, one that sits in a
                paycheck the pass cannot fill, and one its line's new dates leave on the
                day it has
                (:meth:`~app.services._line_dates.LineDates.is_on_its_own_day`): it
                is still owed for the day it was due, so its own date stands
                (:meth:`_its_own_day`), and with it the price on that date.
            place_in_line: The place it holds once the edit is made, whose terms date it.
                Read with *period* alone.

        Returns:
            Its :class:`RowDates`, on the card since :meth:`OnItsAccount.came_on`'s day.
            The day its repeat gave it stands; one holding none (a one-time item its
            definition's new repeat keeps) takes the day it has here, before a card moves
            it.
        """
        given = row.day_off_a_card if period is None else self.repeats_on(
            OccurrencePlacement(row.occurs_on, place_in_line, period),
        )
        on = self.accounts.on(given)
        today = self._today_for(row, on.today)
        day = self._its_own_day(row, today) if period is None else given
        first = day if row.first_due_on is None else row.first_due_on
        if today is None:
            return RowDates(day, None, first, given)
        return _dates_since(
            on.came_on(accounts_on(row).destination_id, row.on_card_from), day, first,
            given,
        )

    def of_a_re_dated_row(
        self, row: Transaction | Transfer, placement: OccurrencePlacement,
    ) -> RowDates:
        """Return the dates of *row*, which its line moves to its place's new date (step#5216).

        Args:
            row: The row, before any write.
            placement: That date, the place, and the paycheck that funds it.

        Returns:
            Its :class:`RowDates`.  The day its repeat first gave it is the new one, which the
            paycheck of the date it left has nothing more to do with (task#6412), and it is on
            its card by then (:meth:`OnItsAccount.came_on_by`).
        """
        day = self.repeats_on(placement)
        on = self.accounts.on(day)
        today = self._today_for(row, on.today, placement.period)
        if today is None:
            return RowDates(day, None, day, day)
        return _dates_since(
            on.came_on_by(day, accounts_on(row).destination_id, row.on_card_from),
            day, day, day,
        )

    def of_a_row_on_its_payday(
        self, row: Transaction | Transfer, placement: OccurrencePlacement, was_due: date,
    ) -> RowDates:
        """Return the dates of unpaid *row* once a payday is put on another day (step#7747).

        :meth:`of_a_re_dated_row`'s, but for a row that came onto its card on the payday, as
        one a pass adds late does.  That day is a copy of the payday too and moves with it: kept,
        a payday corrected from Dec 31 to Dec 30 would leave the row due on Dec 31.  It is no
        day somebody put the row on the card, so today does not cap it either: a payday put on
        a day still ahead by mistake, and back, leaves the row as it was.

        Args:
            row: The row, before any write.
            placement: The date it answers now, its place, and its paycheck.
            was_due: The day its schedule gave it until now.

        Returns:
            Its :class:`RowDates`.
        """
        dates = self.of_a_re_dated_row(row, placement)
        day = dates.first_due_on
        came_on_with_it = (
            row.on_card_from == was_due
            and accounts_on(row).destination_id == self.accounts.on(day).account_id
        )
        if dates.on_card_from is None or not came_on_with_it:
            return dates
        return _dates_since(day, day, day, day)

    def of_one_brought_back(
        self, placement: OccurrencePlacement, on_card: int | None, saved: date | None,
    ) -> RowDates:
        """Return the dates of a deleted month's row, were it brought back now (step#5217).

        Args:
            placement: The date it answers, its place in the line and its paycheck.
            on_card: The card its row was on when it was deleted, ``None`` for one no card
                dated.
            saved: The day that row came onto it.

        Returns:
            Its :class:`RowDates`: on the same card since the day it was before, and on any
            other from today, as a row an edit moves there is.
        """
        day = self.repeats_on(placement)
        on = self.accounts.on(day)
        if on.today is None or self.leftover.is_envelope_on(placement.period.start_date):
            return RowDates(day, None, day, day)
        return _dates_since(on.came_on_by(day, on_card, saved), day, day, day)

    @staticmethod
    def _its_own_day(row: Transaction | Transfer, today: date | None) -> date:
        """Return the day of a kept row its rule names no more.

        The date it holds, on a card or off one.  **Except leaving a card** (or made an
        envelope, which a card does not count from its date), whose arrival day that date
        may be: it goes back to the day its repeat gave it.  One going
        to another card needs no such step, since it arrives there today
        (:meth:`OnItsAccount.came_on`), after any day the first card gave it.

        Args:
            row: The row, before any write.
            today: :meth:`_today_for`'s answer for it.

        Returns:
            The day, before *today*'s card moves it later.
        """
        if (
            today is None
            and row.on_card_from is not None
            and row.first_due_on is not None
        ):
            return row.first_due_on
        return row.due_date

    def moves(self, row: Transaction | Transfer, dates: RowDates) -> bool:
        """Whether *row* is on other accounts than its item gives it once it has *dates*.

        Asked by the pass of each row it leaves, wherever it sits (**ruling#5375**), and by
        the edit page's list of what a save would do.  Whether it goes is another question
        (:func:`~app.services.definition_accounts.keeps_its_accounts`).

        Args:
            row: The row, before any write.
            dates: What the pass leaves it with (:meth:`of_a_kept_row`,
                :meth:`of_a_re_dated_row`).
        """
        return accounts_on(row) != self.accounts.on(dates.off_a_card).accounts

    def of_a_row_put_here(self, row: Transaction | Transfer, due: date) -> RowDates:
        """Return the dates of *row*, put on the account its definition gives it by no pass.

        For a row changed by hand that its owner moves with its bill, a deleted one
        brought back with it, and a definition's that does not repeat.  Its own date
        stands where no rule's does: one already past is today (ruling#2965), one
        ahead stays.  One nobody gave a day still states none.

        Args:
            row: The row, before any write.
            due: The day that says which account that is: its own
                :attr:`~app.models._due_date.DueDatedMixin.day_off_a_card`, or the one a
                pass still to run moves it to.

        Returns:
            Its :class:`RowDates`; *row*'s own where it is on that account already.
        """
        on = self.accounts.on(due)
        if accounts_on(row).destination_id == on.account_id:
            return RowDates.of(row)
        today = self._today_for(row, on.today)
        if today is None:
            return _dates_off_a_card(row)
        return _dates_since(
            today, row.stated_due_date, row.first_due_on, row.day_off_a_card,
        )


def re_date_a_bill(
    row: Transaction, occurs_on: date, pay_period_id: int, dates: RowDates,
) -> None:
    """Put unpaid *row* on the date its schedule gives it, and on that day's account.

    **A bill is on the account its item is on the day it is due** (step#5218), so whatever
    moves the one moves the other: a save of the item, a new paycheck reaching a bill that
    waited for it, a rebuilt pay calendar.  $123.45 due Jun 10 and re-dated to Jun 28, its
    item on Savings from Jun 15, goes to Savings.  One changed by hand stays where it is
    (:func:`~app.services.definition_accounts.accounts_taken`).

    The transfer twin is :func:`~app.services.transfer_service.re_date`.

    Args:
        row: The bill, live.  Written through the ORM and not flushed.
        occurs_on: The date it answers from now on, the one it has where it goes to another
            account alone.
        pay_period_id: The saved paycheck it is in from now on.
        dates: Its dates there.
    """
    # Read first: the look-up can flush, and must not flush the row half written.
    account = db.session.get(
        Account, accounts_taken(row, dates.off_a_card).account_id,
    )
    dates.put_on(row, occurs_on, pay_period_id)
    row.account = account


def dates_once_turned(row: Transaction, *, is_envelope: bool) -> RowDates:
    """Return the dates of *row* once its item's answer makes it an envelope, or a bill.

    A card counts a bill from its date and an envelope never (step#6530), so one that
    turns into the other is dated again by the save that turns it, whatever day that
    save's own pass starts from.  **Read of the account the ROW is on**: its definition
    may be on another by now, with this row left where it was (a Decision on step#6530).

    Args:
        row: The row, before any write.
        is_envelope: Whether it is an envelope once the answer is stored.

    Returns:
        Its :class:`RowDates`.  Made a bill on a card it comes on today, since no card
        counted it until now: a day already passed is today (ruling#2965), one ahead
        stays.  Made an envelope it is on none, and a day the card had moved goes back
        to the one its repeat first gave it.  Off a card its day stands.  One nobody
        gave a day still states none, whichever it becomes.
    """
    today = today_on_a_card(row.account, is_envelope=is_envelope)
    if today is not None:
        return _dates_since(
            today, row.stated_due_date, row.first_due_on, row.day_off_a_card,
        )
    if row.first_due_on is not None and row.stated_due_date == row.on_card_from:
        return RowDates(row.first_due_on, None, row.first_due_on, row.first_due_on)
    return _dates_off_a_card(row)


def _dates_off_a_card(row: Transaction | Transfer) -> RowDates:
    """Return the dates of *row* where no card counts it from its date.

    Its day stands.  **One nobody gave a day keeps the day it came onto the card it
    leaves**, since that may be the day it is due: cleared, the row would go back to its
    paycheck's first day (step#6536).
    """
    return RowDates(
        row.stated_due_date,
        row.on_card_from if row.stated_due_date is None else None,
        row.first_due_on,
        row.day_off_a_card,
    )


def _dates_since(
    since: date, day: date | None, first_due_on: date | None, off_a_card: date,
) -> RowDates:
    """Return the dates of a row on its card since *since*, given *day* or none off one."""
    return RowDates(
        None if day is None else day_on_a_card(day, since), since, first_due_on,
        off_a_card,
    )


__all__ = [
    "OnItsAccount", "RowDates", "RowDating", "dates_once_turned", "re_date_a_bill",
]
