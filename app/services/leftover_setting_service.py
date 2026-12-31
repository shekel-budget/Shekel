"""Saving what an item says happens to money left over (step#6530).

The one writer of a stored item's setting: its first answer, a column of the item,
and each later change, a row of ``budget.leftover_answer_changes``.  What a setting
means is :class:`app.utils.leftover.LeftoverSetting`'s; this module decides what a
save makes of it, refuses the one a paycheck's row cannot follow, and stores the rest.
The recurring form and a one-time item's card on the grid both save through
:func:`save_answer`, so neither can answer differently about the same item.

**An answer starts from a paycheck, and moves none before it.**  Where the item has a
row in an earlier paycheck, a change is dated from the starting one's first day.
Where it has none, there is nothing for a change to come after: the answer is put
right in place, and the history shows no change nobody made (a Decision on
step#6530).

**A row holding purchases, or money carried into it, stays an envelope in its
paycheck** (finding#6570 and two Decisions on step#6530).  "Unpaid until paid" is a
bill: it takes no purchases, so its row would go on holding them where no screen shows
them, and Paid would record the carried money as part of what the bill cost
(:func:`what_only_an_envelope_holds`).  Asked where an answer is saved, where a row is
moved to another paycheck (:func:`move_refusal`), and where a change of the paydays moves
one (:func:`made_a_bill_refusal`, step#6852 and step#7747).

**The rows an answer turns, from an envelope into a bill or back, are dated here**, by
the save that turns them (:func:`_turned_rows`): a card counts a bill from its date and
an envelope never.  It is the one thing of a row's that the answer decides, so no pass
over the item's rows has to start from the answer's paycheck, and an account, a price
or a schedule saved for a later day stays there (a Decision on step#6530).

**A change goes with its paycheck when the paydays move** (step#6852): its day is that
paycheck's name, and :mod:`app.services.pay_period_lines` says the new one.  It reads
:func:`items_with_changes` and stores through :func:`restate_changes`.

Boundary discipline (``CLAUDE.md`` Architecture): rows and plain data in, plain data
out, no Flask import.  It MUTATES and does not commit.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum

from sqlalchemy import func, or_

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.leftover_answer_change import LeftoverAnswerChange
from app.models.pay_period import PayPeriod
from app.models.paycheck_leftover_choice import PaycheckLeftoverChoice
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services._occurrence_claims import plans_nothing
from app.services.card_row_dates import RowDates, dates_once_turned
from app.services.deleted_occurrences import dates_deleted, places_deleted
from app.services.money_moved import purchases_of, holds_money
from app.services.one_off import PlacedDates, day_answered, state_dates
from app.services.pay_calendar import calendar_for
from app.utils.archive_helpers import holds_a_carry
from app.utils.balance_predicates import is_projected_clause
from app.utils.dates import day_with_year_if_not_this
from app.utils.due_days import day_a_row_shows
from app.utils.effective_dated import history_status, in_effect_on
from app.utils.leftover import LeftoverSetting


@dataclass(frozen=True)
class AnswerSave:
    """One save of an item's answer for money left over.

    Attributes:
        answer_id: The ``ref.leftover_answers`` id picked, one the item's type may
            have (:func:`~app.utils.leftover.leftover_answer_refusal`, asked by the
            door before anything is written).
        type_id: The ``ref.transaction_types`` id the save leaves the item with.
            **The two are written together**, because the database holds them as
            one pair: an item that carries over cannot be income for a moment.
        payday: The first day of the paycheck the answer starts from.
        dated_row_id: The one row whose day the same save states itself, typed on its
            card or by a move, which keeps it; ``None`` for a save that states none.
    """

    answer_id: int
    type_id: int
    payday: date
    dated_row_id: int | None = None


def setting_after(
    definition: TransactionTemplate, save: AnswerSave,
) -> LeftoverSetting:
    """Return what *definition*'s setting reads once *save* is stored.

    Args:
        definition: The stored item.
        save: The answer, and the paycheck it starts from.

    Returns:
        The setting.  Income has one answer on every day, so becoming income
        leaves the first answer alone.
    """
    if ref_cache.transaction_type_is_income(save.type_id):
        return LeftoverSetting(first=save.answer_id)
    setting = definition.leftover_setting
    if _has_a_month_before(definition, save.payday):
        return setting.stating(save.answer_id, save.payday)
    return setting.correcting(save.answer_id, save.payday)


def save_answer(definition: TransactionTemplate, save: AnswerSave) -> None:
    """Store *save*'s answer and type on *definition*.

    **What it asks of the database comes before what it writes**, and it writes
    under ``no_autoflush``: a flush between the type and the changes would show the
    database a pair it refuses.  The item's counter advances once
    (:meth:`~app.models.mixins.OptimisticLockMixin.bump_for_its_rows`), though the
    save may change only rows of the other table.  **So a door states the answer
    before the item's other fields**: the questions flush whatever is staged, and
    a field staged earlier would be a second step of the counter.

    **An item becoming income loses its choices for single paychecks** with its
    changes: income has no money left over, and the database would refuse the type.
    Any other answer keeps them (ruling#6635, "1A": "A paycheck you set differently
    by hand keeps your choice").

    Args:
        definition: The stored item.
        save: The answer, its type, and the paycheck it starts from.

    Raises:
        ValidationError: Where the save would make a bill of a row that must stay an
            envelope, naming the paycheck and the first one the answer can start
            from; where it would turn money paid into money received
            (:func:`_refuse_another_type_over_a_payment`); and where it
            would leave a one-time item due twice on one day.
    """
    before = definition.leftover_setting
    after = setting_after(definition, save)
    _refuse_another_type_over_a_payment(definition, save)
    _refuse_a_bill_where_an_envelope_holds(definition, before, after, save)
    turned = _turned_rows(definition, before, after, save)
    _refuse_two_on_one_day(definition, turned)
    with db.session.no_autoflush:
        for row, dates in turned:
            _date_again(row, dates)
        if ref_cache.transaction_type_is_income(save.type_id):
            db.session.query(PaycheckLeftoverChoice).filter(
                PaycheckLeftoverChoice.transaction_template_id == definition.id,
            ).delete(synchronize_session="fetch")
        if after.changes != before.changes:
            _store_changes(definition, after)
            definition.bump_for_its_rows()
        definition.leftover_answer_id = after.first
        definition.transaction_type_id = save.type_id


def items_with_changes(user_id: int) -> list[TransactionTemplate]:
    """Return each item of *user_id*'s whose answer has changed from some paycheck on, by id.

    Whatever it repeats by, or not at all, and archived ones too: each reads its change by a
    paycheck's first day.

    Args:
        user_id: The owner.

    Returns:
        The items.
    """
    return (
        db.session.query(TransactionTemplate)
        .filter(
            TransactionTemplate.user_id == user_id,
            TransactionTemplate.leftover_changes.any(),
        )
        .order_by(TransactionTemplate.id)
        .all()
    )


def restate_changes(definition: TransactionTemplate, after: LeftoverSetting) -> None:
    """Store *after*, *definition*'s setting with its changes on the days they have now.

    No answer changes: each paycheck reads what the one it took the place of read.  A row
    can still turn, since its schedule's date may now fall in another paycheck.  The change
    of paydays that calls this dates it there (``pay_period_lines.LinesPlan.settle_bills``),
    and has refused by now one that cannot be a bill (:func:`made_a_bill_refusal`).

    The item's counter advances as :func:`save_answer`'s does, since a form open on the old
    days shows paychecks that are gone.

    Args:
        definition: The stored item.
        after: :meth:`~app.utils.leftover.LeftoverSetting.redated`'s answer for it.
    """
    _store_changes(definition, after)
    definition.bump_for_its_rows()


def _turned_rows(
    definition: TransactionTemplate,
    before: LeftoverSetting,
    after: LeftoverSetting,
    save: AnswerSave,
) -> list[tuple[Transaction, RowDates]]:
    """Return each unpaid row the save turns into a bill or an envelope, and its new dates.

    A row its owner changed by hand too: what he typed is its figure, and a card counts
    it from its date all the same.  A paid one is due the day it was due.

    Args:
        definition: The stored item.
        before: Its setting as it stands.
        after: Its setting once saved.
        save: The save, for the row whose day it states itself.

    Returns:
        ``(row, its dates)``, the earliest paycheck first.
    """
    if before == after:
        return []
    rows = (
        db.session.query(Transaction)
        .join(PayPeriod, PayPeriod.id == Transaction.pay_period_id)
        .filter(
            Transaction.template_id == definition.id,
            Transaction.is_deleted.is_(False),
            is_projected_clause(Transaction),
        )
        .order_by(PayPeriod.start_date, Transaction.id)
    )
    return [
        (row, dates_once_turned(row, is_envelope=after.is_envelope_on(row.payday)))
        for row in rows
        if row.id != save.dated_row_id
        and before.is_envelope_on(row.payday) != after.is_envelope_on(row.payday)
    ]


def _refuse_two_on_one_day(
    definition: TransactionTemplate, turned: list[tuple[Transaction, RowDates]],
) -> None:
    """Refuse a save that would leave a one-time item due twice on one day.

    An item is due once a day (:func:`~app.services.one_off.day_answered`), so two of its
    rows whose days have passed cannot both be due today.  A repeating item's rows answer
    the days its schedule names, whenever they are due.

    Args:
        definition: The stored item.
        turned: :func:`_turned_rows`' answer.

    Raises:
        ValidationError: Naming both paychecks and the way out.
    """
    if definition.recurs or not turned:
        return
    turning = {row.id for row, _dates in turned}
    answered = {
        day_answered(row): row for row in db.session.query(Transaction).filter(
            Transaction.template_id == definition.id,
            Transaction.is_deleted.is_(False),
        ) if row.id not in turning
    }
    for row, dates in turned:
        due = day_a_row_shows(dates.due_date, row.payday, dates.on_card_from)
        other = answered.setdefault(due, row)
        if other is row:
            continue
        first, second = sorted((other.payday, row.payday))
        raise ValidationError(
            f'"{definition.name}" would be due {day_with_year_if_not_this(due)} '
            f"in both its {day_with_year_if_not_this(first)} and "
            f"{day_with_year_if_not_this(second)} paychecks, and an item is due once a "
            f"day. Mark one of them Paid, or give it another due date, and try again."
        )


def _date_again(row: Transaction, dates: RowDates) -> None:
    """Write *dates* onto *row*.

    A one-time item's row answers the day it states, so its writer carries both
    (:func:`~app.services.one_off.state_dates`).

    Args:
        row: The row.
        dates: :func:`~app.services.card_row_dates.dates_once_turned`'s answer for it.
    """
    if row.is_placed:
        state_dates(row, PlacedDates(dates.due_date, dates.on_card_from))
        return
    row.stated_due_date = dates.due_date
    row.on_card_from = dates.on_card_from


def _store_changes(
    definition: TransactionTemplate, after: LeftoverSetting,
) -> None:
    """Bring the item's rows of ``leftover_answer_changes`` to *after*'s changes.

    **Where none is left they are deleted here and now**, not by the flush.  The
    flush would write the item before it deletes them, and an item becoming income
    takes its type to each row it still has
    (``fk_leftover_answer_changes_definition``), which the pairs key then refuses.

    Args:
        definition: The stored item.
        after: The setting to store.
    """
    if not after.changes:
        db.session.query(LeftoverAnswerChange).filter(
            LeftoverAnswerChange.transaction_template_id == definition.id,
        ).delete(synchronize_session="fetch")
        db.session.expire(definition, ["leftover_changes"])
        return
    wanted = {change.effective_date: change.answer_id for change in after.changes}
    for row in list(definition.leftover_changes):
        if row.effective_date in wanted:
            row.leftover_answer_id = wanted.pop(row.effective_date)
        else:
            definition.leftover_changes.remove(row)
    for effective_date, answer_id in wanted.items():
        definition.leftover_changes.append(LeftoverAnswerChange(
            effective_date=effective_date, leftover_answer_id=answer_id,
        ))


def _has_a_month_before(definition: TransactionTemplate, payday: date) -> bool:
    """Return whether *definition* has a month in a paycheck earlier than *payday*'s.

    **One hidden with its archived item counts, and one its owner deleted**, where other
    reads leave them out: bringing it back reads the setting for its own paycheck, so a
    change must not have moved it.  A deleted one has no row (step#5217), and counts as
    earlier where its place in the line is before every row's.
    """
    rows = db.session.query(Transaction).filter(Transaction.template_id == definition.id)
    if db.session.query(
        rows.join(PayPeriod, PayPeriod.id == Transaction.pay_period_id)
        .filter(PayPeriod.start_date < payday)
        .exists()
    ).scalar():
        return True
    if any(day < payday for day in dates_deleted(definition)):
        return True
    places = places_deleted(definition)
    if not places:
        return False
    first = rows.with_entities(func.min(Transaction.place_in_line)).scalar()
    return first is None or min(places) < first


@dataclass(frozen=True)
class HeldByAnEnvelope:
    """What a row holds that only an envelope can, in a refusal's words.

    Attributes:
        by_the_row: Said of the row alone, which is being moved.
        in_the_paycheck: Said before "the Dec 17 paycheck".
    """

    by_the_row: str
    in_the_paycheck: str


_PURCHASES = HeldByAnEnvelope("holds purchases", "holds purchases in")
_CARRIED_MONEY = HeldByAnEnvelope("holds money carried into it", "holds money carried into")


def what_only_an_envelope_holds(row: Transaction) -> HeldByAnEnvelope | None:
    """Return what *row* holds that a bill cannot, or ``None``.

    Args:
        row: A row of an expense, paid or not: a paid envelope's purchases are what it
            cost, and an undo makes it unpaid with all it holds.

    Returns:
        Its purchases, else the money carried into it.  A line that only holds carried
        money (:func:`~app.services._occurrence_claims.plans_nothing`) holds neither:
        it plans nothing of its own, so beside a bill it is the line that money waits on.
    """
    if purchases_of(row):
        return _PURCHASES
    if row.carried_from and not plans_nothing(row):
        return _CARRIED_MONEY
    return None


def _refuse_another_type_over_a_payment(
    definition: TransactionTemplate, save: AnswerSave,
) -> None:
    """Refuse turning a bill into income, or income into a bill, that is paid in part.

    **What was recorded for a row is money out where it is an expense and money in where it is
    income** (step#6239): $70.00 paid of a $120.00 bill would read as $70.00 received, and
    the balance be $140.00 too high.  An unpaid row takes its item's type; a paid one keeps
    the type it was paid as.

    Args:
        definition: The stored item.
        save: The save, for the type it asks.

    Raises:
        ValidationError: Naming the last such paycheck and the way out.
    """
    if save.type_id == definition.transaction_type_id:
        return
    held = (
        db.session.query(Transaction)
        .join(PayPeriod, PayPeriod.id == Transaction.pay_period_id)
        .filter(
            Transaction.template_id == definition.id,
            is_projected_clause(Transaction),
            holds_money(Transaction, purchases=False),
        )
        .order_by(PayPeriod.start_date.desc(), Transaction.id)
        .first()
    )
    if held is None:
        return
    made, other, wanted = (
        ("a deposit", "an expense", "expense") if held.is_income
        else ("a payment", "income", "income")
    )
    raise ValidationError(
        f'"{definition.name}" holds {made} in the {day_with_year_if_not_this(held.payday)} '
        f"paycheck, so it can't become {other}. Add the {wanted} as an item of its own."
    )


def _refuse_a_bill_where_an_envelope_holds(
    definition: TransactionTemplate,
    before: LeftoverSetting,
    after: LeftoverSetting,
    save: AnswerSave,
) -> None:
    """Refuse a save that makes a bill of a paycheck whose row must stay an envelope.

    **Only a paycheck the save itself changes**: one that already reads "Unpaid
    until paid" is not made worse, and refusing it would hold up every later save
    of the item.

    Args:
        definition: The stored item.
        before: Its setting as it stands.
        after: Its setting once saved.
        save: The save, for what it asks.

    Raises:
        ValidationError: Naming the last such paycheck and the way out.
    """
    if ref_cache.leftover_answer_is_pooled(save.answer_id):
        return
    latest_first = (
        db.session.query(Transaction)
        .join(PayPeriod, PayPeriod.id == Transaction.pay_period_id)
        .filter(
            Transaction.template_id == definition.id,
            Transaction.is_deleted.is_(False),
            or_(holds_money(Transaction), holds_a_carry()),
        )
        .order_by(PayPeriod.start_date.desc(), Transaction.id)
    )
    for row in latest_first:
        payday = row.payday
        if not before.is_envelope_on(payday) or after.is_envelope_on(payday):
            continue
        held = what_only_an_envelope_holds(row)
        if held is None:
            continue
        holds = (
            f'"{definition.name}" {held.in_the_paycheck} the '
            f"{day_with_year_if_not_this(payday)} paycheck"
        )
        if ref_cache.transaction_type_is_income(save.type_id):
            raise ValidationError(
                f"{holds}, so it can't become income. Add the income as an item of "
                f"its own."
            )
        paycheck = calendar_for(definition.user_id).period_containing(payday)
        after_it = paycheck.end_date + timedelta(days=1)
        raise ValidationError(
            f'{holds}, so it can be "{LeftoverAnswerEnum.UNPAID_UNTIL_PAID.value}" '
            f"from the {day_with_year_if_not_this(after_it)} paycheck on, not before."
        )


def move_refusal(row: Transaction, held: HeldByAnEnvelope, payday: date) -> str | None:
    """Return why *row* may not be moved into the paycheck starting *payday*, or ``None``.

    Args:
        row: The row being moved, an envelope where it was.
        held: What it held there (:func:`what_only_an_envelope_holds`): a door reads
            that before the move and asks this only of a row that held something.
        payday: The first day of the paycheck it moves to.  Asked of the item's
            setting as this save leaves it.

    Returns:
        The sentence, where its item is a bill in that paycheck.
    """
    if row.template.leftover_setting.is_envelope_on(payday):
        return None
    return (
        f'"{row.name}" {held.by_the_row}, and it is '
        f'"{LeftoverAnswerEnum.UNPAID_UNTIL_PAID.value}" in the '
        f"{day_with_year_if_not_this(payday)} paycheck, so it can't move there. "
        f"To move it, first change what happens to its money left over from "
        f"that paycheck on."
    )


class PaydaysMovedBy(Enum):
    """What put a row in another paycheck, as :func:`made_a_bill_refusal` says it.

    Each is ``(what puts it there, what its owner set out to do)``.
    """

    REBUILD = ("the new schedule", "To rebuild")
    CORRECTION = ("the new day", "To change the day")


def made_a_bill_refusal(
    row: Transaction, held: HeldByAnEnvelope, payday: date, change: PaydaysMovedBy,
) -> str:
    """Return why a change of the paydays may not put *row* in the paycheck of *payday*.

    Args:
        row: An envelope in the paycheck it is in, whose item is a bill in that one.
        held: What it holds (:func:`what_only_an_envelope_holds`).
        payday: The first day of the paycheck the change puts it in.
        change: Which change it is.

    Returns:
        The sentence.
    """
    puts_it_there, to_go_on = change.value
    return (
        f'"{row.name}" {held.by_the_row}, and {puts_it_there} puts it in the '
        f"{day_with_year_if_not_this(payday)} paycheck, where it is "
        f'"{LeftoverAnswerEnum.UNPAID_UNTIL_PAID.value}", so nothing was changed. '
        f"{to_go_on}, first change what happens to its money left over from "
        f"that paycheck on."
    )


@dataclass(frozen=True)
class _Entry:
    """One entry of an item's setting, as :func:`history_status` reads a series."""

    effective_date: date | None
    answer_id: int


@dataclass(frozen=True)
class AnswerHistoryRow:
    """One line of the form's "Money left over, history".

    Attributes:
        effective_date: The first day of the paycheck it started from, or ``None``
            for the first answer, which the panel reads as "From the start".
        answer: The answer's name.
        status_key: The CSS modifier of its badge.
        status_label: The badge's words.
    """

    effective_date: date | None
    answer: str
    status_key: str
    status_label: str


def build_answer_history(
    definition: TransactionTemplate, payday: date,
) -> list[AnswerHistoryRow]:
    """Return what *definition* has said happens to money left over, newest first.

    Args:
        definition: The stored item.
        payday: The first day of the current paycheck, whose answer is "Current";
            a change from a later one is "Scheduled".

    Returns:
        One row an entry, the first answer last.  Empty for income, which has one
        answer and shows none.
    """
    if definition.is_income:
        return []
    setting = definition.leftover_setting
    entries = [
        _Entry(None, setting.first),
        *(_Entry(change.effective_date, change.answer_id) for change in setting.changes),
    ]
    in_effect = in_effect_on(entries, payday)
    rows = []
    for entry in reversed(entries):
        status_key, status_label = history_status(
            entry, in_effect=in_effect, earliest=entries[0], on_date=payday,
        )
        rows.append(AnswerHistoryRow(
            effective_date=entry.effective_date,
            answer=ref_cache.leftover_answer_member(entry.answer_id).value,
            status_key=status_key,
            status_label=status_label,
        ))
    return rows


__all__ = [
    "AnswerHistoryRow",
    "AnswerSave",
    "HeldByAnEnvelope",
    "PaydaysMovedBy",
    "build_answer_history",
    "items_with_changes",
    "made_a_bill_refusal",
    "move_refusal",
    "restate_changes",
    "save_answer",
    "setting_after",
    "what_only_an_envelope_holds",
]
