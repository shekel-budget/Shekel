"""
Shekel Budget App -- The day a SAVED row's money moves

:func:`money_day_of` asks the one rule (:func:`app.utils.money_day.money_day`) of a row: a bill, an
income or a transfer the database holds.  An occurrence nothing has saved is asked through its
definition instead (:meth:`~app.services.recurrence.ResolvedRecurrence.money_day`).

**The row says where its money is and when it is due, and its definition says which way it
goes.**  A row its owner moved to another account or another day is on that one, whatever the
definition says now.

Services-boundary discipline (``CLAUDE.md`` Architecture): a row in, a day out; no query of its
own, since a row is loaded with its accounts and its definition with its schedule, no write and no
Flask symbol.
"""

from datetime import date

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.recurrence import dated_by_a_payday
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

    :func:`money_day_of` with the one fact an edit not saved yet can change about a row it
    writes nothing to, for the edit page's list (:mod:`app.services._edit_once_saved`).

    Args:
        row: A row with a due day.
        before: Whether it goes the business day before.

    Raises:
        app.services.recurrence.RecurrenceResolutionError: See :func:`money_day_of`.
    """
    is_transfer = isinstance(row, Transfer)
    return money_day(
        row.due_date,
        before=before,
        # A card is refused as a transfer's source, so only the end it reaches can be one.
        on_a_card=is_revolving(row.to_account if is_transfer else row.account),
        is_envelope=not is_transfer and row.tracks_purchases,
        dated_by_a_payday=_dated_by_a_payday(row),
    )


def _dated_by_a_payday(row: Transaction | Transfer) -> bool:
    """Return whether *row* is due when its paycheck begins, rather than on a day of its own.

    Nobody gave it a day, or its schedule dates it by its paychecks
    (:func:`~app.services.recurrence.dated_by_a_payday`).

    Args:
        row: A row with a due day.
    """
    if row.stated_due_date is None:
        return True
    rule = None if row.template is None else row.template.recurrence_rule
    return rule is not None and dated_by_a_payday(rule, row.place_in_line)


__all__ = ["money_day_going", "money_day_of"]
