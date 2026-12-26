"""
Shekel Budget App -- When an owner's paychecks started

The one writer of ``budget.pay_schedule.history_opens_on``, and what the day does to the bills
that repeat (step#5216, its task#6398).  Below the first paycheck the application holds, the
owner's pay rhythm runs back to that day, and a bill limited to so many a month is counted on
a month's paydays, those included: saved after its bills were made, the day can make the first
paycheck's payday the second of its month.  So the lines that repeat by paycheck are restated
in the same act, as :mod:`app.services.pay_period_write` does for every change of the paydays
themselves, and every bill keeps the date it has.

*Until that task the writer was* ``pay_schedule_service``'s *and restated nothing: with at most
one a month and January's $100.00 paid, February's unpaid $100.00 moved to March at the next
save and was never owed.*  It is a module of its own because the lines are worked out above
that service: :mod:`app.services.pay_period_lines` reads a calendar, which is built from it.

Flask-isolated: plain data in, a flushed row out, and never a commit.
"""

from datetime import date

from app.exceptions import ValidationError
from app.extensions import db
from app.models.pay_schedule import PaySchedule
from app.services import pay_calendar, pay_schedule_service
from app.services.pay_period_lines import planned
from app.services.payday_move import PaydayMove


def set_history_opening(
    user_id: int, history_opens_on: date | None,
) -> PaySchedule:
    """Store how far back this owner's paychecks reach.

    Plan step **balance:X-bh-2** (ruling **balance:R-IA**).  The ONE writer of
    ``history_opens_on``, for the two doors that ask the question:
    registration, which asks it beside the payday and cadence it already asks
    for, and the pay-periods settings section, which is where an owner corrects
    it or states it for the first time -- every owner who registered before
    this column existed holds ``NULL``, and ``NULL`` is not a state a sign-up
    form can revisit.

    **It is a door of its own rather than a field of the era**
    (:func:`~app.services.pay_era_write.mint_era`), and the lifecycles are
    why.  An era is minted by
    ``pay_period_write.record_paydays`` whenever a batch states a rhythm --
    a first schedule, a cadence corrected going forward -- and when a job
    began is not a fact a batch of paydays states: only the EARLIEST era runs
    backward below the record, so a floor per era would be a column with one
    meaningful row, and threading it through the mint would either restate
    the owner's answer on every new era or add a "leave this one alone"
    argument, which is the conditional-write shape
    :func:`~app.services.pay_schedule_service.set_rolling` already avoids by
    being separate.

    **``None`` is a real value to write, not a skip.**  Clearing the field is
    how an owner WITHDRAWS a statement -- after which the engine counts only
    their recorded paydays again -- so this door stores what it is given.

    A schedule row must already exist, exactly as ``set_rolling`` requires:
    the value bounds a rhythm, and an owner with no row has no cadence for a
    rhythm to run at.  Registration satisfies that by writing its paydays --
    and with them the schedule row -- before it calls here.

    **Every bill keeps its date** (:func:`~app.services.line_on_new_paydays.restated`):
    no payday moves, so all that is restated is where a limited line goes on from, and no
    change of an item's answer for money left over is.

    Args:
        user_id: The owning user's id.
        history_opens_on: The day the owner's paychecks began, or ``None``
            to state nothing, which counts only the record.

    Returns:
        The updated :class:`PaySchedule` row, flushed.

    Raises:
        ValidationError: The user has no schedule row, the day falls outside
            the window ``ck_pay_schedule_history_opens_range`` admits, or it
            falls after the owner's first recorded payday.
        PayCalendarError: The owner's schedule is one the application cannot derive.
    """
    pay_schedule_service.reject_out_of_range_history_opening(history_opens_on)
    schedule = pay_schedule_service.get_schedule(user_id)
    if schedule is None:
        raise ValidationError(
            "Generate a pay-period schedule before saying when your "
            "paychecks started."
        )
    before = pay_calendar.calendar_for(user_id)
    pay_schedule_service.reject_history_opening_after_payday(
        history_opens_on, before.opening_bound(),
    )
    schedule.history_opens_on = history_opens_on
    db.session.flush()
    planned(user_id, PaydayMove(
        before=before,
        after=pay_calendar.calendar_for(user_id),
        kept=frozenset(payday for _period_id, payday in before.paydays),
    )).restate_rules({payday: period_id for period_id, payday in before.paydays})
    return schedule


__all__ = ["set_history_opening"]
