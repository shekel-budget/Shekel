"""
Shekel Budget App -- What a submit says of money left over

An item's answer for money left over is dated by paycheck (step#6530), and a form states one
answer and the paycheck it starts with.  :func:`stated_answer` reads the two off a submit,
for the save that stores them, and :func:`setting_left` is the whole setting the save would
leave, for what is worked out before it: the date typed in "Next due" and the edit page's
list of dates (step#5216), since an envelope is due on its payday and a bill on its own day.

Route-tier: it reads a schema's payload and the owner's calendar, and hands plain values on.
No writes.
"""
from datetime import date
from typing import Any

from app.exceptions import ValidationError
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.schemas.validation import LEFTOVER_ANSWER_KEY, LEFTOVER_START_KEY
from app.services.leftover_setting_service import AnswerSave, setting_after
from app.services.pay_calendar import DerivedPeriod, PayCalendar
from app.utils.leftover import NO_SETTING, LeftoverSetting

#: What a "Starting with" the owner's schedule does not hold reads: a paycheck of
#: another owner's, or one removed since the form was drawn.
NOT_ONE_OF_YOUR_PAYCHECKS = (
    "The paycheck picked under Money left over is not on your schedule. Pick "
    "another and save again."
)


def paychecks_from(calendar: PayCalendar, today: date) -> list[DerivedPeriod]:
    """Return the saved paycheck holding *today* and every later one, soonest first."""
    return [
        period for period in calendar.current_and_future(today)
        if period.period_id is not None
    ]


def current_payday(calendar: PayCalendar, today: date) -> date:
    """Return the first day of the current paycheck, whose answer is an item's own now.

    *today* itself for an owner's schedule that has run out: an answer dated today holds
    for every paycheck still to be made.
    """
    paychecks = paychecks_from(calendar, today)
    return paychecks[0].start_date if paychecks else today


def stated_answer(
    data: dict[str, Any], template: TransactionTemplate, calendar: PayCalendar, today: date,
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


def setting_left(
    template: TransactionTemplate | TransferTemplate, data: dict[str, Any],
    calendar: PayCalendar, today: date,
) -> LeftoverSetting:
    """Return the setting *template* has once what a form states is saved.

    Args:
        template: The definition being edited, before any write.
        data: The schema-loaded payload, left as it is.
        calendar: Its owner's schedule.
        today: The owner's day.

    Returns:
        What :func:`~app.services.leftover_setting_service.save_answer` would store: the
        stored setting for a payload that names no answer, and none for a transfer, whose
        money is never left over.

    Raises:
        ValidationError: See :func:`stated_answer`.
    """
    if not isinstance(template, TransactionTemplate):
        return NO_SETTING
    answered = stated_answer(dict(data), template, calendar, today)
    if answered is None:
        return template.leftover_setting
    return setting_after(template, answered)


__all__ = [
    "NOT_ONE_OF_YOUR_PAYCHECKS",
    "current_payday",
    "paychecks_from",
    "setting_left",
    "stated_answer",
]
