"""
Shekel Budget App -- the day a repeating row's own rule gives it

What a repeat says of one row it wrote: the day it dates it (:func:`rule_day_of_row`),
whether the row still sits where the repeat puts it (:func:`sits_off_its_rule_day`), and
whether a card company takes the payment by itself on that day
(:func:`taken_on_its_due_date`).

**It stands below the reader of money that moved** (:mod:`app.services.money_moved`), which
asks the last of them: a payment whose day only a bank line or a ticked balance gives was
paid on its due date, where the card takes it then (step#7254).  The first two were
:mod:`app.services.card_today`'s and the third ``transfer_service``'s; both stand above that
reader.

Reads its rows and the owner's calendar; writes nothing, and no Flask import.
"""

from datetime import date

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.pay_calendar import DerivedPeriod, PayCalendar, calendar_for
from app.services.recurrence import (
    cadence_at,
    compute_due_date,
    follows_card_due_dates,
)
from app.services.saved_money_day import scheduled_paycheck_of
from app.utils.due_days import day_on_a_card


def rule_day_of_row(row: Transaction | Transfer, period: DerivedPeriod) -> date:
    """Return the day repeating *row*'s rule dates it, sitting in *period*.

    What the passes wrote, read back: the rule's day for the occurrence the row answers,
    no earlier than the day the row came onto its card
    (:func:`~app.utils.due_days.day_on_a_card`).  A reader asking the rule alone
    would call a row the card dated a moved one.

    Args:
        row: A row answering an occurrence, its ``template`` and rule loaded or loadable.
        period: The paycheck to date it in: its own, or one it is moving to.

    Returns:
        The day.
    """
    return day_on_a_card(
        compute_due_date(
            row.template.recurrence_rule, row.occurs_on, period,
            place_in_line=row.place_in_line,
        ),
        row.on_card_from,
    )


def sits_off_its_rule_day(row: Transaction | Transfer, calendar: PayCalendar) -> bool:
    """Whether repeating *row* sits outside its date's paycheck, or is due another day.

    The comparison :func:`~app.services.card_today.date_left_by_a_move` makes of a row on a
    card, asked too of a held row on any account when its schedule's dates move
    (:meth:`~app.services._line_dates.LineDates.moves`): the owner put this one where it
    is, so the move is not the schedule's to make.  Its rule's funding is read as it
    stands, with what that cannot tell (``date_left_by_a_move`` says).

    Args:
        row: A row answering an occurrence, its ``template`` and rule loaded or loadable.
        calendar: The owner's calendar.

    Returns:
        ``True`` when the row's paycheck is not the one its schedule puts its ``occurs_on`` in
        (:func:`~app.services.saved_money_day.scheduled_paycheck_of`), or its due date is not
        the one its rule gives it there (:func:`rule_day_of_row`).
    """
    own = scheduled_paycheck_of(row, row.occurs_on, calendar)
    if own is None or row.pay_period_id != own.period_id:
        return True
    return row.due_date != rule_day_of_row(row, own)


def taken_on_its_due_date(transfer: Transfer) -> bool:
    """Return whether the card company takes *transfer* by itself, on its due date.

    True for one repeating on each statement's due date (**ruling#2889**), left where its
    repeat put it.  **One the owner moved is one he sends** (step#6885), like any other
    payment into a card: $800.00 due Jan 27, moved on Jan 14 to pay early, is not taken on
    either day.  Read as taken, it was recorded inside the $800.00 typed for the card that
    day, and the next due date asked for it again.

    Asked of the unit it was planned under, by its place (step#5218: one left from before
    its repeat changed is what it was), through the one statement of which unit a card's
    terms date (``recurrence.follows_card_due_dates``).  **Whether he moved it** is
    ``card_today.date_left_by_a_move``'s test without its question about payoff rows, which
    repeat on paydays and so are never here.

    Args:
        transfer: The transfer being written, holding the paycheck and the dates the act
            leaves it with, its definition loaded or loadable.

    Returns:
        ``True`` for such a payment.  ``False`` for a transfer with no rule: a one-time
        transfer, or a cleared cadence's survivor.

    Raises:
        RecurrenceResolutionError: When the stored rule names a unit this
            application does not model (``recurrence.cadence_at``).
    """
    if not transfer.recurs or not follows_card_due_dates(
        cadence_at(transfer.template.recurrence_rule, transfer.place_in_line).unit,
    ):
        return False
    moved = (
        transfer.is_override
        and transfer.occurs_on is not None
        and is_revolving(transfer.to_account)
        and sits_off_its_rule_day(transfer, calendar_for(transfer.user_id))
    )
    return not moved
