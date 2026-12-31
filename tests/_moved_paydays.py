"""One saved payday put on another day, as an owner's press puts it (step#7747)."""

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services import pay_period_admin


def put_payday_on(user_id, payday, now):
    """Put the paycheck of *payday* on *now* and commit."""
    paycheck = db.session.query(PayPeriod.id).filter_by(user_id=user_id, start_date=payday)
    pay_period_admin.put_payday_on(user_id, paycheck.scalar(), now)
    db.session.commit()
