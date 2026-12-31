"""
Shekel Budget App -- Write Down What Shekel Shows for the Paychecks Ahead

The nightly job of step#7101 (ruling#7899).  A balance shown for a later paycheck changes with
every edit of the plan, so the plan ahead is written down after each payday, and a finished
paycheck can be compared with what had been shown for it.

It runs every night and writes on few of them: what is due, and for which accounts, is
``app.services.forecast_keeping``'s to say, which is one forecast a paycheck for checking and for
each card, from the day after the payday.  So a night that is missed is made up by the next, and
a second run the same day writes nothing.

**It takes every owner's write lock before it reads anything**, by
``app.services.user_write_lock.lock_every_user_writes``, as the two-factor reset does: a save made
while it ran could otherwise leave a forecast holding one half of the plan from before the save
and the other from after it.  No save waits long, since it is held about a second an owner, at
night.  All of a run is one transaction, so a run that fails wrote nothing.

Usage:
    python -m scripts.keep_forecasts

Production invocation: a one-shot container of the app service, which logs in as the web server
does and can do no more than it, run in production's stack by the service the timer starts
(packages/homelab-shekel/shekel-keep-forecasts.service, which holds the command;
docs/runbook.md 1, Schedule).
"""

from sqlalchemy.orm import Session, scoped_session

from app.models.kept_forecast import KeptForecast
from app.models.pay_schedule import PaySchedule
from app.models.user import User
from app.services.balance_at import BalanceContext
from app.services.forecast_keeping import keep_forecasts_due
from app.services.user_write_lock import lock_every_user_writes
from scripts._script_lib import run_in_app_context


def keep_every_owners(session: scoped_session[Session]) -> list[KeptForecast]:
    """Write down each forecast that is due today, for every owner, and commit.

    Every owner with a pay schedule is asked.  A companion has none: a companion sees the
    owner's paychecks.

    Args:
        session: The session the services write through, ``db.session``.

    Returns:
        The forecasts written, an owner at a time; an empty list where none was due.
    """
    lock_every_user_writes()
    owners = session.query(User).join(
        PaySchedule, PaySchedule.user_id == User.id,
    ).order_by(User.id).all()
    kept = [
        forecast
        for owner in owners
        for forecast in keep_forecasts_due(BalanceContext.build(owner.id), owner.settings)
    ]
    session.commit()
    return kept


def main() -> None:
    """Build the app, write down what is due and say how many forecasts were written."""
    written = run_in_app_context(lambda session: len(keep_every_owners(session)))
    print(f"Forecasts written: {written}")


if __name__ == "__main__":
    main()
