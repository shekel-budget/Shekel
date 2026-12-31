"""One saved payday put on another day, as an owner's press puts it (step#7747)."""

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services.pay_calendar import PayCalendar, calendar_for
from app.services.pay_period_lines import planned
from app.services.payday_move import PaydayMove


def put_payday_on(user_id, payday, now):
    """Put the paycheck of *payday* on *now*, commit, and return the plan it carried out."""
    before = calendar_for(user_id)
    after = PayCalendar.from_paydays(
        paydays=[(row_id, now if day == payday else day) for row_id, day in before.paydays],
        eras=before.eras, user_id=user_id, history_opens_on=before.history_opens_on,
    )
    plan = planned(user_id, PaydayMove(before=before, after=after))
    db.session.query(PayPeriod).filter_by(user_id=user_id, start_date=payday).update(
        {PayPeriod.start_date: now}, synchronize_session=False,
    )
    ids = {day: row_id for row_id, day in after.paydays}
    plan.restate_answers()
    plan.settle_bills(ids)
    plan.restate_rules(ids)
    db.session.commit()
    db.session.expire_all()
    return plan
