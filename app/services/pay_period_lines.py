"""
Shekel Budget App -- What a change of paydays does to the bills that repeat

A recurring definition's line is its occurrences in order, and each is known by its
place in it (step#5216, **ruling#5682**): changing when a bill falls due creates none
and drops none.  A change of the owner's paydays has to say where each line that repeats by
paycheck goes on from, and where each bill in a paycheck about to be deleted goes.

**Worked out whole before anything is written** (:func:`planned`), from the calendar as
it stands and the calendar the change leaves, so the page can say what a rebuild would
really lose (**ruling#6242**) and a refusal writes nothing.
:mod:`app.services.pay_period_write` carries it out beside the paydays, in one operation.

**Which payday takes another's place is** :class:`~app.services.payday_move.PaydayMove`'s.
Three answers rest on it, each stated once here:

* **Where each set of a line's terms starts**
  (:func:`~app.services.line_on_new_paydays.restated`).
* **Where a kept bill goes** (:func:`_kept_bill`).
* **Which paycheck a change of an item's answer for money left over starts with**
  (:func:`_answers_moved`, step#6852).  It is stored as that paycheck's payday, so it is
  restated here, for every item that has one, whatever the item repeats by.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values and rows in, a plan
out; no Flask symbol.  :meth:`LinesPlan.restate_answers`, :meth:`LinesPlan.settle_bills` and
:meth:`LinesPlan.restate_rules` are the writes, and they never commit.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.models.recurrence_rule import RecurrenceRule
from app.models.salary_profile import SalaryProfile
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import leftover_setting_service, transfer_service
from app.services._line_dates import put_by_hand
from app.services._moved_line import DatedLine
from app.services.card_row_dates import RowDating, re_date_a_bill
from app.services.line_on_new_paydays import EnvelopesMoved, restated
from app.services.pay_calendar import DerivedPeriod, PayCalendar
from app.services.paycheck_leftover_service import choose_again
from app.services.payday_move import PaydayMove
from app.services.recurrence import (
    AuthoredLine,
    OccurrencePlacement,
    authored_line,
    occurrences,
    restate_line,
    stored_cadence,
)
from app.services.saved_money_day import scheduled_paycheck_of
from app.utils.business_days import last_closed_day_after
from app.utils.leftover import LeftoverSetting, leftover_setting_of


@dataclass(frozen=True)
class _RuleMoved:
    """One rule with terms that repeat by paycheck, either side of a change of paydays.

    Attributes:
        before: Its line as stored.
        after: Its line on the new paydays (:func:`~app.services.line_on_new_paydays.restated`).
        envelopes: The paychecks its definition is an envelope in.
    """

    before: AuthoredLine
    after: AuthoredLine
    envelopes: EnvelopesMoved


@dataclass(frozen=True)
class KeptBill:
    """One bill the change keeps, and where it is afterwards.

    Attributes:
        row: The bill or transfer.
        payday: The payday of the paycheck it is in.
        due: The date it falls due on under its schedule, or ``None`` where the change
            moves its paycheck alone: one paid, cancelled or deleted, and one its owner
            put there by hand.
        chosen: What its owner chose for money left over in the paycheck it leaves
            (``Transaction.leftover_choice``), a ``ref.leftover_answers`` id, or ``None``
            for one left as usual.
    """

    row: Transaction | Transfer
    payday: date
    due: date | None
    chosen: int | None = None


@dataclass(frozen=True)
class LinesPlan:
    """What one change of paydays does to the owner's recurring definitions.

    Attributes:
        answers: Each item with a change of its answer for money left over that moves, with
            its setting afterwards.
        rules: Each rule with terms that repeat by paycheck where the start of any of them
            or the end moves, with its line afterwards.
        bills: Every bill the change keeps out of a paycheck it deletes or rebuilds.
        after: The calendar the change leaves (:attr:`PaydayMove.after`), or ``None`` for
            a plan that moves nothing.
    """

    answers: tuple[tuple[TransactionTemplate, LeftoverSetting], ...] = ()
    rules: tuple[tuple[RecurrenceRule, AuthoredLine], ...] = ()
    bills: tuple[KeptBill, ...] = ()
    after: PayCalendar | None = None

    @property
    def kept_ids(self) -> dict[type, frozenset[int]]:
        """The ids of :attr:`bills`, by their model."""
        return {
            model: frozenset(
                bill.row.id for bill in self.bills if isinstance(bill.row, model)
            )
            for model in (Transaction, Transfer)
        }

    def _saved(self, ids: Mapping[date, int]) -> PayCalendar:
        """Return :attr:`after` with each payday's saved id.

        Args:
            ids: ``{payday: budget.pay_periods.id}``, every payday of :attr:`after` there.
        """
        return PayCalendar.from_paydays(
            paydays=[(ids[payday], payday) for _placeholder, payday in self.after.paydays],
            eras=self.after.eras, user_id=self.after.user_id,
            history_opens_on=self.after.history_opens_on,
        )

    def made_bills(self) -> list[KeptBill]:
        """Return each kept row that is an envelope where it is and a bill where it goes.

        One its schedule dates, such as a monthly item's, can leave an envelope's paycheck for
        a bill's: its item's answer is read as stored for the paycheck it is in, and as it
        will be for the one it goes to.
        """
        answers = dict(self.answers)
        turned = []
        for bill in self.bills:
            if not isinstance(bill.row, Transaction) or bill.row.is_deleted:
                continue
            item = bill.row.template
            stands = item.leftover_setting
            # An item with one answer is the same thing in every paycheck, and which one its
            # row is in is a load of its own.
            if stands.changes and stands.is_envelope_on(bill.row.payday) and not (
                answers.get(item, stands).is_envelope_on(bill.payday)
            ):
                turned.append(bill)
        return turned

    def restate_answers(self) -> None:
        """Store each change of an item's answer on the payday its paycheck has now.

        **Before** :meth:`settle_bills`, which dates a card's bills by whether their item is
        an envelope in the paycheck they go to, and reads that from what is stored.
        """
        for definition, setting in self.answers:
            leftover_setting_service.restate_changes(definition, setting)
        db.session.flush()

    def settle_bills(self, ids: Mapping[date, int]) -> None:
        """Put each kept bill in its paycheck, on its date, with what was chosen for it.

        Args:
            ids: ``{payday: budget.pay_periods.id}``, the new paydays saved.
        """
        if not self.bills:
            return
        paychecks = {period.start_date: period for period in self._saved(ids).saved()}
        dating: dict[object, RowDating] = {}
        for bill in self.bills:
            row, period = bill.row, paychecks[bill.payday]
            if bill.due is None:
                follow_the_paycheck(row, period.period_id)
            else:
                if row.template not in dating:
                    dating[row.template] = RowDating.of(row.template)
                dates = dating[row.template].of_a_re_dated_row(
                    row, OccurrencePlacement(bill.due, row.place_in_line, period),
                )
                re_date = (
                    transfer_service.re_date if isinstance(row, Transfer)
                    else re_date_a_bill
                )
                re_date(row, bill.due, period.period_id, dates)
            if bill.chosen is not None:
                choose_again(row, bill.chosen)
        db.session.flush()

    def restate_rules(self, ids: Mapping[date, int]) -> None:
        """Store where each line's terms start, and where it ends, on the new paydays.

        Args:
            ids: ``{payday: budget.pay_periods.id}``, the new paydays saved.
        """
        if not self.rules:
            return
        calendar = self._saved(ids)
        for rule, line in self.rules:
            restate_line(rule, line, calendar)
        db.session.flush()


def planned(
    user_id: int, move: PaydayMove, rebuilt: Collection[int] = (),
) -> LinesPlan:
    """Return what *move* does to every recurring definition of *user_id*.

    Every definition that repeats by paycheck, or did, is asked, whatever it is and archived
    ones included: a bill or income, a transfer, a line of a paycheck.  So is every item with
    a change of its answer for money left over, whatever it repeats by.

    Args:
        user_id: The owner.
        move: The change, as the calendar either side of it.
        rebuilt: The paychecks a rebuild deletes and records again, whose bills are kept.
            Empty for a change that keeps no bill of the paychecks it deletes.

    Returns:
        The :class:`LinesPlan`.
    """
    if not move.after.periods:
        return LinesPlan()
    answers = _answers_moved(user_id, move)
    rules = {
        rule: _rule_moved(rule, move, answers) for rule in _rules_by_paycheck(user_id)
    }
    return LinesPlan(
        answers=tuple(answers.items()),
        rules=tuple(
            (rule, moved.after) for rule, moved in rules.items()
            if moved.after != moved.before
        ),
        bills=_kept_bills(move, rebuilt, rules),
        after=move.after,
    )


def _answers_moved(
    user_id: int, move: PaydayMove,
) -> dict[TransactionTemplate, LeftoverSetting]:
    """Return each item whose answer for money left over changes on a payday that moves.

    Args:
        user_id: The owner.
        move: The change.

    Returns:
        ``{item: its setting afterwards}``, an item with no change that moves left out.
    """
    moved = {
        item: item.leftover_setting.redated(move.day_taking)
        for item in leftover_setting_service.items_with_changes(user_id)
    }
    return {
        item: setting for item, setting in moved.items()
        if setting != item.leftover_setting
    }


def _rule_moved(
    rule: RecurrenceRule, move: PaydayMove,
    answers: Mapping[TransactionTemplate, LeftoverSetting],
) -> _RuleMoved:
    """Return *rule* either side of *move*.

    Args:
        rule: A rule with terms that repeat by paycheck.
        move: The change.
        answers: :func:`_answers_moved`'s.

    Returns:
        The :class:`_RuleMoved`.
    """
    stands = leftover_setting_of(rule.transaction_template)
    envelopes = EnvelopesMoved(
        before=stands.envelope_paychecks(),
        after=answers.get(rule.transaction_template, stands).envelope_paychecks(),
    )
    line = authored_line(rule)
    return _RuleMoved(
        before=line,
        after=restated(line, move, envelopes, has_bills=rule.paycheck_line is None),
        envelopes=envelopes,
    )


def _rules_by_paycheck(user_id: int) -> list[RecurrenceRule]:
    """Return every rule of *user_id*'s some of whose terms repeat by paycheck, by id.

    Args:
        user_id: The owner, reached through whichever definition owns the rule.

    Returns:
        The rules, one whose stored cadence the application cannot read left out: it has
        no dates until its owner chooses another.
    """
    by_paycheck = ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)
    return [
        rule for rule in db.session.query(RecurrenceRule)
        .outerjoin(RecurrenceRule.transaction_template)
        .outerjoin(RecurrenceRule.transfer_template)
        .outerjoin(RecurrenceRule.paycheck_line)
        .outerjoin(SalaryProfile, PaycheckLine.salary_profile_id == SalaryProfile.id)
        .filter(or_(
            TransactionTemplate.user_id == user_id,
            TransferTemplate.user_id == user_id,
            SalaryProfile.user_id == user_id,
        ))
        .order_by(RecurrenceRule.id)
        if any(terms.unit_id == by_paycheck for terms in rule.stretches)
        and stored_cadence(rule) is not None
    ]


@dataclass(frozen=True)
class _MovedDates:
    """The dates a rule gives its places either side of a change, through what is saved.

    Attributes:
        before: Each place's old date.
        after: Its new one.
        calendar: The calendar as it stood.
    """

    before: Mapping[int, date]
    after: Mapping[int, date]
    calendar: PayCalendar

    def of(self, row: Transaction | Transfer) -> date | None:
        """Return the date *row* falls due on afterwards.

        Args:
            row: A bill of the rule's, with a place.

        Returns:
            Its place's new date where it stood on its place's old one (:meth:`_is_there`),
            or ``None`` where that is past the saved paychecks.  Its own date otherwise: one
            at a place no terms name, or on a day it kept, is on no date the change moved.
        """
        day = self.before.get(row.place_in_line)
        if day is None or not self._is_there(row, day):
            return row.occurs_on
        return self.after.get(row.place_in_line)

    def _is_there(self, row: Transaction | Transfer, day: date) -> bool:
        """Whether *row* stands where its place's old date, *day*, puts it.

        **One no longer owed is asked by its paycheck.**  A rebuild moves the paycheck of a
        deleted, cancelled or paid bill and leaves its date, so a second one finds Mar 13's in
        Mar 16's paycheck, its place's own.
        """
        if _is_owed(row):
            return day == row.occurs_on
        own = scheduled_paycheck_of(row, day, self.calendar)
        return own is not None and own.period_id == row.pay_period_id


def _kept_bills(
    move: PaydayMove, rebuilt: Collection[int], rules: Mapping[RecurrenceRule, _RuleMoved],
) -> tuple[KeptBill, ...]:
    """Return where every bill of the *rebuilt* paychecks goes, those with nowhere left out.

    A bill in the last kept paycheck is asked too.  A schedule with an old gap in it, one no
    door writes now (rulings **R-PC67**, **R-PC76**), has a paycheck running over paydays the
    plan names, and a rebuild that records them takes those days, and their bills, from it.

    Args:
        move: The change.
        rebuilt: The paychecks a rebuild deletes and records again.
        rules: Each rule :func:`_rules_by_paycheck` returns, either side of it.

    Returns:
        The :class:`KeptBill` values.
    """
    if not rebuilt:
        return ()
    last_kept = None if move.last_kept is None else (
        move.before.period_containing(move.last_kept)
    )
    asked = set(rebuilt) | ({last_kept.period_id} if last_kept is not None else set())
    dates: dict[RecurrenceRule, _MovedDates] = {}
    bills = []
    for row in _bills_in(asked):
        bill = _kept_bill(row, move, rules, dates)
        if bill is None:
            continue
        if row.pay_period_id in rebuilt or (
            bill.due is not None and bill.payday != last_kept.start_date
        ):
            bills.append(bill)
    return tuple(bills)


def _bills_in(period_ids: Collection[int]) -> list[Transaction | Transfer]:
    """Return the rows of *period_ids* a rebuild keeps, whatever their state.

    Args:
        period_ids: The paychecks.

    Returns:
        Every row holding a place in its schedule's line, hidden ones included, each
        transaction with what was chosen for its paycheck's money left over.
    """
    return [
        row for model, reads in (
            (Transaction, (selectinload(Transaction.leftover_choice),)), (Transfer, ()),
        )
        for row in db.session.query(model).options(*reads).filter(
            model.pay_period_id.in_(period_ids),
            model.place_in_line.isnot(None),
        ).order_by(model.id)
    ]


def _kept_bill(
    row: Transaction | Transfer, move: PaydayMove,
    rules: Mapping[RecurrenceRule, _RuleMoved],
    dates: dict[RecurrenceRule, _MovedDates],
) -> KeptBill | None:
    """Return where *row* goes, or ``None`` where no saved paycheck is left for it.

    Args:
        row: A row :func:`_bills_in` returned.
        move: The change.
        rules: Each rule :func:`_rules_by_paycheck` returns, either side of it.
        dates: The caller's memo of what each of those rules' places fall on.

    Returns:
        With its paycheck where its owner put it there; else in the paycheck its
        schedule funds its date from.
    """
    if put_by_hand(row, move.before):
        paycheck = move.before.period_by_id(row.pay_period_id)
        return _in_a_saved_paycheck(
            row, move.paycheck_taking(paycheck.start_date), None,
        )
    rule = row.template.recurrence_rule
    due = row.occurs_on
    if rule in rules:
        if rule not in dates:
            moved = rules[rule]
            dates[rule] = _MovedDates(
                before=_dates_through_the_horizon(DatedLine(
                    moved.before, move.before, envelopes=moved.envelopes.before,
                )),
                after=_dates_through_the_horizon(DatedLine(
                    moved.after, move.after, envelopes=moved.envelopes.after,
                )),
                calendar=move.before,
            )
        due = dates[rule].of(row)
    if due is None:
        return None
    return _in_a_saved_paycheck(
        row,
        scheduled_paycheck_of(row, due, move.after),
        due if _is_owed(row) else None,
    )


def _is_owed(row: Transaction | Transfer) -> bool:
    """Whether *row* is still to be paid: neither hidden nor paid nor cancelled."""
    return not row.is_deleted and not row.status.is_immutable


def _in_a_saved_paycheck(
    row: Transaction | Transfer, paycheck: DerivedPeriod | None, due: date | None,
) -> KeptBill | None:
    """Return *row* in *paycheck*, or ``None`` for one the schedule only projects."""
    if paycheck is None or paycheck.is_projected:
        return None
    choice = row.leftover_choice if isinstance(row, Transaction) else None
    return KeptBill(
        row=row, payday=paycheck.start_date, due=due,
        chosen=None if choice is None else choice.leftover_answer_id,
    )


def _dates_through_the_horizon(line: DatedLine) -> dict[int, date]:
    """Return ``{place: day}`` for *line*'s places in its calendar's saved paychecks.

    With those of any closed days straight after the last, one of which the last can pay
    (:func:`~app.services.saved_money_day.scheduled_paycheck_of` says which).
    """
    return {
        occurrence.place_in_line: occurrence.day for occurrence in occurrences(
            line.resolved, line.calendar,
            through=last_closed_day_after(line.calendar.horizon()),
        )
    }


def follow_the_paycheck(row: Transaction | Transfer, pay_period_id: int) -> None:
    """Put *row* in the paycheck its schedule has it in now, and change nothing else.

    One that took its own one's place on the calendar, or the one its money leaves from since
    its item was archived (:func:`~app.services.definition_return.follow_their_money`).

    Args:
        row: The row, which its owner did not move: nothing a move does for one follows.
        pay_period_id: The paycheck.
    """
    if isinstance(row, Transfer):
        transfer_service.follow_its_paycheck(row, pay_period_id)
    else:
        row.pay_period_id = pay_period_id


__all__ = ["KeptBill", "LinesPlan", "follow_the_paycheck", "planned"]
