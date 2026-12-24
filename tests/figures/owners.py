"""Whose figures are read, on which days, and the browser their pages are read with."""

from collections.abc import Callable
from contextvars import Context
from dataclasses import dataclass
from datetime import date, timedelta

from flask import Flask
from flask.testing import FlaskClient

from app.extensions import db
from app.models.account import Account
from app.models.user import User
from app.services import cash_ledger
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import PeriodWindow
from app.services.scenario_resolver import get_baseline_scenario
from app.utils.dates import days_in_range
from tests.figures.names import NothingMeasured
from tests.manual.forged_sign_in import signed_in_client

#: How far past the last saved paycheck a daily figure is read: a year, so that a plan that
#: comes once a year falls once among the days no saved paycheck covers, which the app
#: estimates with code no earlier day reaches (``balance_at._cash_estimate``).
_DAYS_PAST_THE_LAST_PAYCHECK = 366


@dataclass(frozen=True)
class Owner:
    """One user whose figures are read.

    Attributes:
        user_id: Their ``auth.users.id``.
        client: A browser signed in as them.
    """

    user_id: int
    client: FlaskClient


def scenario_holders(app: Flask) -> "dict[int, bool]":
    """Return whether each user holds a scenario, by user id.

    Asked of the records before any figure is, so a user the balance seam refuses (a
    companion, who reads their owner's) is recorded and never caught.
    """
    with app.app_context():
        return {
            user_id: get_baseline_scenario(user_id) is not None
            for (user_id,) in db.session.query(User.id).order_by(User.id)
        }


def signed_in_owner(app: Flask, user_id: int) -> Owner:
    """Return *user_id* signed in, their paychecks saved as far ahead as the app keeps them.

    The grid adds the paychecks a rolling schedule lacks when it is opened
    (``pay_period_rolling.top_up_rolling_window``), so it is opened once here, before any
    figure is read: every family then reads the same paychecks, whichever is read first.

    Raises:
        NothingMeasured: The grid did not open.
    """
    client = signed_in_client(app, user_id)
    answer = client.get("/grid")
    if answer.status_code != 200:
        raise NothingMeasured(f"/grid answered user {user_id} {answer.status_code}")
    return Owner(user_id=user_id, client=client)


def on_its_own[Answer](call: "Callable[..., Answer]", *args: object, **named: object) -> Answer:
    """Return ``call(*args, **named)``, run with no app context of the caller's to be found.

    A family is read inside an app context, and Flask runs a request made there in that same
    one, where Flask-Login keeps the first user it finds: every later browser is then answered as
    that user (``tests/_per_request_globals.py``).  Run by this, a request gets a context of its
    own, as each does in production.
    """
    return Context().run(call, *args, **named)


def accounts_of(user_id: int) -> "list[Account]":
    """Return every account of *user_id*, archived ones too, by id."""
    return (
        db.session.query(Account)
        .filter(Account.user_id == user_id)
        .order_by(Account.id)
        .all()
    )


def saved_paychecks(ctx: BalanceContext) -> PeriodWindow:
    """Return every saved paycheck of the owner *ctx* reads, first to last.

    Raises:
        NothingMeasured: They have none, so there is no forecast to read.
    """
    saved = ctx.calendar().saved()
    if not saved:
        raise NothingMeasured(f"user {ctx.user_id} holds a scenario and no paycheck")
    return saved


def grid_window(ctx: BalanceContext) -> "dict[str, int]":
    """Return the ``periods`` and ``offset`` with which ``/grid`` draws every saved paycheck.

    Raises:
        NothingMeasured: Today is in none of them, so the grid draws no table.
    """
    saved = saved_paychecks(ctx)
    current = ctx.calendar().period_containing(ctx.as_of)
    if current is None:
        raise NothingMeasured(f"no saved paycheck of user {ctx.user_id} covers {ctx.as_of}")
    return {
        "periods": len(saved), "offset": saved[0].period_index - current.period_index,
    }


def paydays(ctx: BalanceContext) -> "dict[int, date]":
    """Return the payday of every saved paycheck, by the paycheck's id."""
    return {period.period_id: period.start_date for period in saved_paychecks(ctx)}


def civil_days(ctx: BalanceContext, accounts: "list[Account]") -> "list[date]":
    """Return every civil day a daily figure of *ctx*'s owner is read on.

    One range for all their accounts: from the day before the first of them opened, or before
    the first paycheck where that is earlier, to :data:`_DAYS_PAST_THE_LAST_PAYCHECK` days
    past the last one's end.  A loan opens on its origination (``cash_ledger.books_starts``),
    which can be years before the first paycheck.
    """
    saved = saved_paychecks(ctx)
    opened = cash_ledger.books_starts([account.id for account in accounts])
    first = min([saved[0].start_date, *(start.opened_on for start in opened.values())])
    return days_in_range(
        first - timedelta(days=1),
        saved[-1].end_date + timedelta(days=_DAYS_PAST_THE_LAST_PAYCHECK),
    )
