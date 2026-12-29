"""
Shekel Budget App -- Template routes: the recurring form's "Money left over".

What the form SHOWS of an item's answer (:class:`LeftoverFormState`), step#6530 and
ruling#6635.  The form says one answer and, on an edit, the paycheck it starts with:
this one unless the owner picks a later one.  Reading what a submit states about it is
:mod:`app.routes._leftover_answer`'s, and storing it
:mod:`app.services.leftover_setting_service`'s.

Boundary discipline: route-tier, so it reads the owner's calendar and hands plain
values to the template and the service.  No writes.
"""

from dataclasses import dataclass
from datetime import date

from app.models.transaction_template import TransactionTemplate
from app.routes._leftover_answer import current_payday, paychecks_from
from app.services.leftover_setting_service import (
    AnswerHistoryRow,
    build_answer_history,
)
from app.services.pay_calendar import PayCalendar
from app.utils.dates import day_with_year_if_not_this


@dataclass(frozen=True)
class PaycheckStart:
    """One paycheck something can start with, as a form lists it."""

    period_id: int
    label: str


def paycheck_starts(calendar: PayCalendar, today: date) -> tuple[PaycheckStart, ...]:
    """Return the current paycheck and each later one saved, soonest first.

    "Dec 17 (this paycheck)", "Dec 31 (next paycheck)", "Jan 14, 2027".
    """
    said = ("this paycheck", "next paycheck")
    return tuple(
        PaycheckStart(
            period_id=paycheck.period_id,
            label=day_with_year_if_not_this(paycheck.start_date) + (
                f" ({said[position]})" if position < len(said) else ""
            ),
        )
        for position, paycheck in enumerate(paychecks_from(calendar, today))
    )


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
    payday = current_payday(calendar, today)
    setting = template.leftover_setting
    return LeftoverFormState(
        in_force=None if template.is_income else setting.answer_on(payday),
        starts=paycheck_starts(calendar, today),
        changes_later=any(
            change.effective_date > payday for change in setting.changes
        ),
        history=tuple(build_answer_history(template, payday)),
    )


__all__ = [
    "LeftoverFormState",
    "PaycheckStart",
    "edit_form_leftover",
    "paycheck_starts",
]
