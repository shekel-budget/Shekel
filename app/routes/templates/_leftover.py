"""
Shekel Budget App -- Template routes: the recurring form's "Money left over".

What the form SHOWS of an item's answer (:class:`LeftoverFormState`), and what a
submit STATES about it (:func:`stated_answer`), step#6530 and ruling#6635.  The form
says one answer and, on an edit, the paycheck it starts with: this one unless the
owner picks a later one.  Storing it is
:mod:`app.services.leftover_setting_service`'s.

Boundary discipline: route-tier, so it reads the owner's calendar and hands plain
values to the template and the service.  No writes.
"""

from dataclasses import dataclass
from datetime import date

from app.exceptions import ValidationError
from app.models.transaction_template import TransactionTemplate
from app.schemas.validation import LEFTOVER_ANSWER_KEY, LEFTOVER_START_KEY
from app.services.leftover_setting_service import (
    AnswerHistoryRow,
    AnswerSave,
    build_answer_history,
)
from app.services.pay_calendar import DerivedPeriod, PayCalendar
from app.utils.dates import day_with_year_if_not_this

#: What a "Starting with" the owner's schedule does not hold reads: a paycheck of
#: another owner's, or one removed since the form was drawn.
NOT_ONE_OF_YOUR_PAYCHECKS = (
    "The paycheck picked under Money left over is not on your schedule. Pick "
    "another and save again."
)


@dataclass(frozen=True)
class PaycheckStart:
    """One paycheck an answer can start with, as "Starting with" lists it."""

    period_id: int
    label: str


@dataclass(frozen=True)
class LeftoverFormState:
    """What the form's "Money left over" opens on.

    Attributes:
        in_force: The answer the current paycheck reads, which the form picks; ``None``
            on a new item, where nothing is picked (ruling#6635, "4B"), and on income.
        starts: The current paycheck and each later one saved, soonest first, for
            "Starting with".  Empty on a new item: it has no paycheck to keep.
        changes_later: Whether a change is already set for a later paycheck.
            "Starting with" then shows from the start, since picking that paycheck
            with today's answer is how it is taken back (a Decision on step#6530).
        history: The panel's lines, newest first.
    """

    in_force: int | None = None
    starts: tuple[PaycheckStart, ...] = ()
    changes_later: bool = False
    history: tuple[AnswerHistoryRow, ...] = ()


def _paychecks_from(calendar: PayCalendar, today: date) -> list[DerivedPeriod]:
    """Return the saved paycheck holding *today* and every later one, soonest first."""
    return [
        period for period in calendar.current_and_future(today)
        if period.period_id is not None
    ]


def _first_day(paychecks: list[DerivedPeriod], today: date) -> date:
    """Return the first day of the first of *paychecks*, or *today* where there is none.

    None is an owner's schedule that has run out: an answer dated today holds for
    every paycheck still to be made.
    """
    return paychecks[0].start_date if paychecks else today


def current_payday(calendar: PayCalendar, today: date) -> date:
    """Return the first day of the current paycheck, whose answer is an item's own now."""
    return _first_day(_paychecks_from(calendar, today), today)


def edit_form_leftover(
    template: TransactionTemplate, calendar: PayCalendar, today: date,
) -> LeftoverFormState:
    """Return what the edit form of *template* opens on.

    Args:
        template: The stored item.
        calendar: Its owner's schedule.
        today: The owner's day.

    Returns:
        The :class:`LeftoverFormState`.
    """
    paychecks = _paychecks_from(calendar, today)
    payday = _first_day(paychecks, today)
    setting = template.leftover_setting
    said = ("this paycheck", "next paycheck")
    return LeftoverFormState(
        in_force=None if template.is_income else setting.answer_on(payday),
        starts=tuple(
            PaycheckStart(
                period_id=paycheck.period_id,
                label=day_with_year_if_not_this(paycheck.start_date) + (
                    f" ({said[position]})" if position < len(said) else ""
                ),
            )
            for position, paycheck in enumerate(paychecks)
        ),
        changes_later=any(
            change.effective_date > payday for change in setting.changes
        ),
        history=tuple(build_answer_history(template, payday)),
    )


def stated_answer(
    data: dict, template: TransactionTemplate, calendar: PayCalendar, today: date,
) -> AnswerSave | None:
    """Take what a submit says of money left over out of *data*.

    Args:
        data: The schema-loaded payload.  Both keys leave it: neither is a field the
            item's other edits write.
        template: The stored item.
        calendar: Its owner's schedule, which is the ownership check: a paycheck it
            does not hold is not one of theirs.
        today: The owner's day.

    Returns:
        The save, starting with the paycheck picked, or the current one where the
        form showed no "Starting with"; ``None`` for a payload that names no answer.
        A paycheck now past is taken, though the form lists none: a form drawn
        before a payday and saved after it stores the one its owner saw picked.

    Raises:
        ValidationError: The paycheck picked is not on the owner's schedule.
    """
    answer_id = data.pop(LEFTOVER_ANSWER_KEY, None)
    period_id = data.pop(LEFTOVER_START_KEY, None)
    if answer_id is None:
        return None
    if period_id is None:
        payday = current_payday(calendar, today)
    else:
        picked = calendar.period_by_id(period_id)
        if picked is None:
            raise ValidationError(NOT_ONE_OF_YOUR_PAYCHECKS)
        payday = picked.start_date
    return AnswerSave(
        answer_id=answer_id,
        type_id=data.get("transaction_type_id", template.transaction_type_id),
        payday=payday,
    )


__all__ = [
    "LeftoverFormState",
    "NOT_ONE_OF_YOUR_PAYCHECKS",
    "PaycheckStart",
    "current_payday",
    "edit_form_leftover",
    "stated_answer",
]
