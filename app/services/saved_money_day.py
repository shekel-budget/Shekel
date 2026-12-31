"""
Shekel Budget App -- The day a SAVED row's money moves, and the paycheck its schedule puts it in

:func:`money_day_of` asks the one rule (:func:`app.utils.money_day.money_day`) of a row: a bill, an
income or a transfer the database holds.  An occurrence nothing has saved is asked through its
definition instead (:meth:`~app.services.recurrence.ResolvedRecurrence.money_day`).

**The row says where its money is and when it is due, and its definition says which way it
goes.**  A row its owner moved to another account or another day is on that one, whatever the
definition says now.

**Which paycheck its schedule puts it in is its definition's alone to say**
(:func:`scheduled_paycheck_of`): a row moved to the card by hand is where the schedule put it
before that.  The walk that places an occurrence nothing has saved asks the same
(:func:`~app.services.recurrence.placing_day`), so a pass and the row it wrote agree.

Services-boundary discipline (``CLAUDE.md`` Architecture): a row in, a day or a paycheck out; no
write and no Flask symbol.  A row is loaded with its accounts and its definition with its
schedule; the second question reads the definition's accounts, by id, for a day the banks are
closed.
"""

from collections.abc import Iterable
from datetime import date

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.definition_closed_days import definition_closed_days
from app.services.pay_calendar import DerivedPeriod, PayCalendar
from app.services.recurrence import dated_by_a_payday, period_of_occurrence, placing_day
from app.utils.business_days import bank_day
from app.utils.leftover import leftover_setting_of
from app.utils.money_day import money_day


def money_day_of(row: Transaction | Transfer) -> date | None:
    """Return the day *row*'s money moves.

    Args:
        row: The row, paid or not.  A paid one's money moved on the day its bank line or its
            owner says (:mod:`app.services.money_moved`); this is the day it could be taken.

    Returns:
        :func:`~app.utils.money_day.money_day`'s answer.  ``None`` where
        :attr:`~app.models._due_date.DueDatedMixin.due_date` is: a transfer with no definition
        and no day.  One with no definition and a day goes the business day after, since nothing
        says otherwise.

    Raises:
        app.services.recurrence.RecurrenceResolutionError: The row's schedule names a cadence
            the app does not model.
    """
    if row.due_date is None:
        return None
    definition = row.template
    return money_day_going(
        row, before=definition is not None and definition.business_day_before,
    )


def money_day_going(row: Transaction | Transfer, *, before: bool) -> date:
    """Return the day *row*'s money moves once its definition says it goes *before* or not.

    :func:`money_day_of` with the way it goes said by the caller.  The edit page's list asks by
    the answer not saved yet (:mod:`app.services._edit_once_saved`), and "Bills on time" for the
    next day the bank opens, whichever way the item goes
    (:mod:`app.services.spending_analysis`, ruling#7859).

    Args:
        row: A row with a due day.
        before: Whether it goes the business day before.

    Raises:
        app.services.recurrence.RecurrenceResolutionError: See :func:`money_day_of`.
    """
    return money_day(
        row.due_date,
        before=before,
        on_a_card=is_on_a_card(row),
        is_envelope=isinstance(row, Transaction) and row.tracks_purchases,
        dated_by_a_payday=_dated_by_a_payday(row),
    )


def money_day_once_written(
    row: Transaction | Transfer, due: date, account_ids: Iterable[int],
) -> date:
    """Return the day *row*'s money moves once a save has written *due* and its accounts on it.

    :func:`money_day_of` for a door that asks before its pass has run, the edit applied to
    the row's definition.  **Its schedule dates it from then on**, so whether a payday does is
    asked of that alone.

    Args:
        row: A row of a definition, no envelope as the save leaves it.
        due: The day the pass makes it due.
        account_ids: The accounts it moves money in then.

    Raises:
        app.services.recurrence.RecurrenceResolutionError: See :func:`money_day_of`.
    """
    return money_day(
        due,
        before=row.template.business_day_before,
        on_a_card=any(
            is_revolving(db.session.get(Account, account_id)) for account_id in account_ids
        ),
        is_envelope=False,
        dated_by_a_payday=_repeats_on_paydays(row),
    )


def is_on_a_card(row: Transaction | Transfer) -> bool:
    """Return whether *row*'s money is on a card, or goes to one, whatever its item is on.

    A card is refused as a transfer's source, so only the end it reaches can be one.

    Args:
        row: The row.
    """
    return is_revolving(row.to_account if isinstance(row, Transfer) else row.account)


def _dated_by_a_payday(row: Transaction | Transfer) -> bool:
    """Return whether *row* is due when its paycheck begins, rather than on a day of its own.

    Nobody gave it a day, or its schedule dates it by its paychecks
    (:func:`~app.services.recurrence.dated_by_a_payday`).

    Args:
        row: A row with a due day.
    """
    return row.stated_due_date is None or _repeats_on_paydays(row)


def _repeats_on_paydays(row: Transaction | Transfer) -> bool:
    """Return whether *row*'s schedule dates it by its paychecks; ``False`` with no schedule."""
    rule = None if row.template is None else row.template.recurrence_rule
    return rule is not None and dated_by_a_payday(rule, row.place_in_line)


def scheduled_day_of(row: Transaction | Transfer, due: date, calendar: PayCalendar) -> date:
    """Return the day that says which paycheck *row*'s item is in when it is due *due*.

    :func:`~app.services.recurrence.placing_day` by what its definition says now.

    Args:
        row: A row of a definition.
        due: The day its schedule gives it, or gave it.
        calendar: The owner's pay calendar.

    Returns:
        The day, *due* itself on any day the banks are open.

    Raises:
        app.services.recurrence.RecurrenceResolutionError: See :func:`money_day_of`.
    """
    if bank_day(due, before=False) == due:
        return due
    definition = row.template
    return placing_day(
        due, calendar,
        closed_days=definition_closed_days(
            definition, lambda account_id: db.session.get(Account, account_id),
        ),
        envelopes=leftover_setting_of(definition).envelope_paychecks(),
        dated_by_a_payday=_repeats_on_paydays(row),
    )


def scheduled_paycheck_of(
    row: Transaction | Transfer, due: date, calendar: PayCalendar,
) -> DerivedPeriod | None:
    """Return the saved paycheck *row*'s schedule puts it in when it is due *due*.

    Args:
        row: A row of a definition that repeats.
        due: The date its schedule names it by, its ``occurs_on`` or another its place takes.
        calendar: The owner's pay calendar.

    Returns:
        The paycheck, or ``None`` where no saved one is its.

    Raises:
        app.services.recurrence.RecurrenceResolutionError: See :func:`money_day_of`.
    """
    return period_of_occurrence(
        row.template.recurrence_rule, scheduled_day_of(row, due, calendar), calendar,
        place_in_line=row.place_in_line,
    )


__all__ = [
    "is_on_a_card",
    "money_day_going",
    "money_day_of",
    "money_day_once_written",
    "scheduled_day_of",
    "scheduled_paycheck_of",
]
