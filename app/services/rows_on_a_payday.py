"""
Shekel Budget App -- Where each row goes when one payday is put on another day

An employer pays on Dec 30 for the paycheck the app holds on Dec 31, and its owner corrects that
one day (step#7747).  :func:`rows_moved` says what becomes of each row of the plan, from the
calendar as it stands and the calendar the correction leaves, and :func:`put_on_their_days`
writes it.  The paycheck is the same one, so nothing filed in it leaves it by that alone.

**A row dated by the payday takes its new day, whatever its state** (Decisions on step#7747):
planned pay, an envelope, a transfer; paid, cancelled or hidden with its item.  That day is a
copy of the payday, so a wrong payday made it wrong.  What was paid, from where, and when the
money moved are no copy and stand.  **It is known by its place in its schedule**, never by two
dates being equal: a monthly bill due the 31st is due the 31st still.

**A repeating row on a day of its own goes to the paycheck that holds the day its money moves
now** (:func:`~app.services.saved_money_day.scheduled_paycheck_of`).  Water due Dec 30, in Dec
17's paycheck until then, is in Dec 30's.  Two stay where they are: one its owner put in its
paycheck by hand, and one paid already that waits for the next payday.

**A one-time row stays in the paycheck its owner put it in.**

**A row keeps its day where a typed balance lies between the two**
(:mod:`app.services.typed_between`).  Moved earlier, a balance typed without it would be read as
holding it, and nothing would plan to pay it; moved later, one that holds it would have it owed
again.  What says so afterwards is the day it came onto its card, for a charge kept later than
its payday, since a card dates nothing before that day; for any other unpaid row it is the mark
of a row changed by hand, which holds each later save of its item off its date.

**Every later paycheck's rows are asked, not the moved one's alone.**  Under a limit of so many
a month, a payday moved into another month changes which paydays after it an item falls on.  Its
unpaid rows go to them; one paid is in the paycheck it was paid from, whichever its place is on.

Services-boundary discipline (``CLAUDE.md`` Architecture): rows and plain values in, a plan out;
no Flask symbol.  :func:`put_on_their_days` is the write, and it never commits.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import joinedload, selectinload

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.recurrence_rule import RecurrenceRule
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services._line_dates import put_by_hand
from app.services._moved_rule import PlaceDates, RuleMoved, is_owed
from app.services.card_row_dates import RowDates, RowDating, re_date_a_bill
from app.services.loan_loaders import installment_for
from app.services.pay_calendar import DerivedPeriod
from app.services.paycheck_leftover_service import choose_again
from app.services.payday_move import PaydayMove
from app.services.recurrence import (
    OccurrencePlacement,
    cadence_at,
    compute_due_date,
)
from app.services.saved_money_day import scheduled_day_of, scheduled_paycheck_of
from app.services.typed_between import BalancesTyped, counts_by_its_day
from app.utils.due_days import day_a_row_shows, day_on_a_card


@dataclass(frozen=True)
class RowMoved:
    """One row that a corrected payday dates or files again, and what it is afterwards.

    Attributes:
        row: The bill, income or transfer.
        occurs_on: The date it answers, ``None`` for a one-time row answering none.
        period: The paycheck it is in.
        was_due: The day its schedule gave it until now, or for a one-time row the day it was
            due.
        dates: What it holds.  ``None`` for one its schedule dates, unpaid and not put elsewhere
            by its owner, which :func:`put_on_their_days` works out: that can put it on another
            account, or on its card for the first time.
        held: Whether it is marked as changed by hand, to keep a day its schedule would move.
        chosen: What its owner chose for money left over in the paycheck it leaves, a
            ``ref.leftover_answers`` id.  ``None`` for one left as usual, and for one that stays.
    """

    row: Transaction | Transfer
    occurs_on: date | None
    period: DerivedPeriod
    was_due: date
    dates: RowDates | None
    held: bool = False
    chosen: int | None = None

    @property
    def payday(self) -> date:
        """The payday of the paycheck it is in."""
        return self.period.start_date

    @property
    def changes_paycheck(self) -> bool:
        """Whether it leaves the paycheck it was in."""
        return self.period.period_id != self.row.pay_period_id

    @property
    def stays_before_its_payday(self) -> bool:
        """Whether it stays due on a day before the payday of the paycheck it is in."""
        return self.dates is not None and self.dates.due_date is not None and (
            self.dates.due_date < self.payday
        )


def rows_moved(
    move: PaydayMove, rules: Mapping[RecurrenceRule, RuleMoved],
) -> tuple[RowMoved, ...]:
    """Return every row *move* dates or files again, none for one that puts no payday elsewhere.

    Args:
        move: The change.  A payday whose row it keeps, on another day, is a corrected one.
        rules: Each rule with terms that repeat by paycheck, either side of it.

    Returns:
        The :class:`RowMoved` values.  A row left out is as it was.
    """
    corrected = {was: now for was, now in move.kept.items() if was != now}
    if not corrected:
        return ()
    typed = BalancesTyped()
    schedules = _Schedules(move, rules, typed)
    saved = sorted(move.before.paydays, key=lambda paycheck: paycheck[1])
    first = [payday for _row_id, payday in saved].index(min(corrected))
    found = [
        schedules.moved(row) for row in _rows_with_a_place(
            [row_id for row_id, _payday in saved[max(first - 1, 0):]],
        )
    ]
    for was, now in corrected.items():
        period = move.before.period_containing(was)
        found += [
            _undated_row_moved(row, move.after.period_by_id(period.period_id), was, typed)
            for row in undated_rows(period.period_id)
        ]
    return tuple(row for row in found if row is not None)


def _rows_with_a_place(period_ids: list[int]) -> list[Transaction | Transfer]:
    """Return the rows of *period_ids* that hold a place in a schedule, whatever their state.

    With them what every one of them is asked: its item's schedule, its accounts' kinds and
    what was chosen for its paycheck's money left over.
    """
    return [
        row for model, reads in (
            (Transaction, (
                joinedload(Transaction.account), selectinload(Transaction.leftover_choice),
            )),
            (Transfer, (joinedload(Transfer.to_account),)),
        )
        for row in db.session.query(model).options(
            selectinload(model.template), joinedload(model.status), *reads,
        ).filter(
            model.pay_period_id.in_(period_ids), model.place_in_line.isnot(None),
        ).order_by(model.id)
    ]


def undated_rows(period_id: int) -> list[Transaction | Transfer]:
    """Return the rows of *period_id* nobody gave a day, each due on its payday by that alone."""
    return [
        row for model in (Transaction, Transfer)
        for row in db.session.query(model).filter(
            model.pay_period_id == period_id,
            model.place_in_line.is_(None),
            model.stated_due_date.is_(None),
        ).order_by(model.id)
    ]


@dataclass(frozen=True)
class _Schedules:
    """What each repeating row is asked about its own schedule, either side of the change.

    Attributes:
        move: The change.
        rules: See :func:`rows_moved`.
        typed: The balances typed for each card and loan.
        places: What each of those rules' places fall on, each worked out once.
    """

    move: PaydayMove
    rules: Mapping[RecurrenceRule, RuleMoved]
    typed: BalancesTyped
    places: dict[RecurrenceRule, PlaceDates] = field(default_factory=dict)

    def moved(self, row: Transaction | Transfer) -> RowMoved | None:
        """Return what becomes of *row*, or ``None`` where nothing does.

        Args:
            row: A row holding a place in its schedule.

        Returns:
            ``None`` too for one whose place has no saved paycheck afterwards: the pass that
            fills that paycheck moves it there
            (:func:`~app.services.recurrence_engine.fill_the_line`).
        """
        rule, place = row.template.recurrence_rule, row.place_in_line
        own = scheduled_paycheck_of(row, row.occurs_on, self.move.before)
        occurs_on = self._date_of(row)
        if own is None or occurs_on is None:
            return None
        goes_to = scheduled_paycheck_of(row, occurs_on, self.move.after)
        if goes_to is None:
            return None
        is_at_home = row.pay_period_id == own.period_id and not (
            put_by_hand(row, self.move.before)
        )
        follows = is_at_home and is_owed(row)
        moves_on = scheduled_day_of(row, occurs_on, self.move.after)
        period = goes_to
        if not is_at_home or not (
            follows or goes_to.start_date <= moves_on <= goes_to.end_date
        ):
            period = self.move.after.period_by_id(row.pay_period_id)
        if period.is_projected:
            return None
        gave = compute_due_date(rule, row.occurs_on, own, place_in_line=place)
        gives = compute_due_date(
            rule, occurs_on, period if is_at_home else goes_to, place_in_line=place,
        )
        if (occurs_on, period.period_id, gives) == (row.occurs_on, row.pay_period_id, gave):
            return None
        return self._dated(
            RowMoved(row, occurs_on, period, gave, None, chosen=_chosen(row, period)),
            _dates_followed(row, gave, gives, follows=follows), follows=follows,
        )

    def _date_of(self, row: Transaction | Transfer) -> date | None:
        """Return the date *row* answers afterwards.

        **An unpaid one's is its place's new date**, or ``None`` where that is past the saved
        paychecks.  Its own where it is not on its place's old one: an earlier change of the
        schedule left it on another day.

        **Any other's is the day its payday has now**, where the terms at its place repeat by
        paycheck, since it stays with the paycheck it was paid from.
        """
        rule, place = row.template.recurrence_rule, row.place_in_line
        if rule not in self.rules:
            return row.occurs_on
        if not is_owed(row):
            is_on_a_payday = cadence_at(rule, place).unit is RecurrenceUnitEnum.PERIOD
            return self.move.kept.get(row.occurs_on, row.occurs_on) if is_on_a_payday else (
                row.occurs_on
            )
        if rule not in self.places:
            self.places[rule] = self.rules[rule].dates(self.move)
        dates = self.places[rule]
        if dates.before.get(place) != row.occurs_on:
            return row.occurs_on
        return dates.after.get(place)

    def _dated(self, moved: RowMoved, dates: RowDates, *, follows: bool) -> RowMoved:
        """Return *moved* with the dates it takes, or the day it keeps for a typed balance.

        Args:
            moved: The row, its dates not settled.
            dates: What it holds where it takes its new day.
            follows: Whether its schedule dates it (:attr:`RowMoved.dates`).
        """
        row = moved.row
        counted_on = counts_by_its_day(row)
        if counted_on is None or not self.typed.between(
            counted_on, row.due_date, dates.due_date,
        ):
            return _with(moved, None if follows else dates)
        kept = dates._replace(due_date=row.due_date)
        if isinstance(row, Transaction) and row.due_date > dates.due_date:
            return _with(moved, kept._replace(on_card_from=row.due_date))
        return _with(moved, kept, held=not row.status.is_immutable)


def _with(moved: RowMoved, dates: RowDates | None, *, held: bool = False) -> RowMoved:
    """Return *moved* with *dates*, *held* by its mark or not."""
    return RowMoved(
        moved.row, moved.occurs_on, moved.period, moved.was_due, dates, held, moved.chosen,
    )


def _chosen(row: Transaction | Transfer, period: DerivedPeriod) -> int | None:
    """Return the choice *row* takes with it to *period*, or ``None`` (:attr:`RowMoved.chosen`)."""
    if isinstance(row, Transfer) or period.period_id == row.pay_period_id:
        return None
    return None if row.leftover_choice is None else row.leftover_choice.leftover_answer_id


def _dates_followed(
    row: Transaction | Transfer, gave: date, gives: date, *, follows: bool,
) -> RowDates:
    """Return *row*'s dates with each that is a copy of *gave* made one of *gives*.

    Its accounts are not asked, so it is on the one it was paid from.

    Args:
        row: The row, before any write.
        gave: The day its schedule gave it.
        gives: The day its schedule gives it now.
        follows: Whether its schedule dates it, whatever day it is due now.

    Returns:
        Its :class:`~app.services.card_row_dates.RowDates`.  A day its owner gave it stands, and
        so does the day it came onto its card where that was another.
    """
    since = gives if row.on_card_from == gave else row.on_card_from
    is_dated_by_it = follows or (
        row.stated_due_date == day_on_a_card(gave, row.on_card_from)
    )
    return RowDates(
        due_date=day_on_a_card(gives, since) if is_dated_by_it else row.stated_due_date,
        on_card_from=since,
        first_due_on=gives if row.first_due_on == gave else row.first_due_on,
        off_a_card=gives,
    )


def _undated_row_moved(
    row: Transaction | Transfer, period: DerivedPeriod, was: date, typed: BalancesTyped,
) -> RowMoved | None:
    """Return the one-time *row* that keeps the day it was due, or ``None``.

    It is due on its payday with nothing written, so it takes the new one by itself.  **A typed
    balance between the two days is what makes this write**: it states the day it was due, as
    moving a bill already bought does (``one_off.dates_after_move``); a charge kept later than
    its payday states none, and the day it came onto its card says it.  The day stated is the
    day it is due, and no schedule's, so a bill answers what it did; a transfer's is stored as
    the date it answers too.

    Args:
        row: A row nobody gave a day, before any write.
        period: Its paycheck afterwards.
        was: Its payday until now.
        typed: The balances typed for each card and loan.
    """
    counted_on = counts_by_its_day(row)
    if counted_on is None:
        return None
    due, takes = row.due_date, None
    if due is not None:
        takes = day_a_row_shows(None, period.start_date, row.on_card_from)
    if counted_on.loan_params is not None:
        # One of no item shows no day, and its loan reads one off its paycheck.
        payment_day = counted_on.loan_params.payment_day
        due = installment_for(due, was, payment_day)
        takes = installment_for(takes, period.start_date, payment_day)
    if due is None or not typed.between(counted_on, due, takes):
        return None
    if isinstance(row, Transaction) and due > takes:
        return RowMoved(row, None, period, due, RowDates(None, due, row.first_due_on, due))
    return RowMoved(
        row, row.occurs_on if isinstance(row, Transaction) else due, period, due,
        RowDates(due, row.on_card_from, row.first_due_on, due),
    )


def put_on_their_days(rows: Iterable[RowMoved]) -> None:
    """Write what :func:`rows_moved` worked out, the payday itself already on its new day.

    Args:
        rows: The rows.  Written through the ORM, each under its version counter, and flushed.
    """
    dating: dict[object, RowDating] = {}
    for moved in rows:
        row, period = moved.row, moved.period
        if moved.dates is not None:
            _write_its_dates(moved)
        else:
            if row.template not in dating:
                dating[row.template] = RowDating.of(row.template)
            re_date_by_its_schedule(
                row, moved.occurs_on, period.period_id,
                dating[row.template].of_a_row_on_its_payday(
                    row, OccurrencePlacement(moved.occurs_on, row.place_in_line, period),
                    moved.was_due,
                ),
            )
        if moved.chosen is not None:
            choose_again(row, moved.chosen)
    db.session.flush()


def _write_its_dates(moved: RowMoved) -> None:
    """Write the dates of a row that keeps its accounts, and its paycheck."""
    row = moved.row
    if isinstance(row, Transfer):
        transfer_service.follow_its_payday(
            row, moved.occurs_on, moved.period.period_id, moved.dates, held=moved.held,
        )
        return
    moved.dates.put_on(row, moved.occurs_on, moved.period.period_id)
    row.is_override = row.is_override or moved.held


def re_date_by_its_schedule(
    row: Transaction | Transfer, occurs_on: date, pay_period_id: int, dates: RowDates,
) -> None:
    """Put unpaid *row* on the date its schedule gives it, by its kind's own writer.

    Args:
        row: The row, live.
        occurs_on: The date it answers from now on.
        pay_period_id: The saved paycheck it is in from now on.
        dates: Its dates there.
    """
    re_date = transfer_service.re_date if isinstance(row, Transfer) else re_date_a_bill
    re_date(row, occurs_on, pay_period_id, dates)


__all__ = [
    "RowMoved",
    "put_on_their_days",
    "re_date_by_its_schedule",
    "rows_moved",
    "undated_rows",
]
