"""A balance typed for a day before the account opened: every door refuses it (finding#1444).

Until step#7251 it was accepted, and moved nothing anyone could see.  An account's typed balances
are read from its opening's own on, so one typed for an earlier day would be shown nowhere; what
the account held then is said by changing its opening, which each refusal names.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.services.account_projection import is_revolving
from tests._test_helpers import create_account_via_service

#: What each door says instead, past the two days it names.
_WHAT_TO_DO = "change when its books opened, on the account"


@pytest.fixture(name="opened_on")
def _opened_on(seed_periods_today):
    """A paycheck's first day, some weeks before today."""
    return seed_periods_today[2].start_date


@pytest.fixture(name="account", params=["Savings", "Credit Card"])
def _account(request, seed_user, opened_on):
    """An account added holding $300.00 on *opened_on*, or a card owing it."""
    owed = Decimal("-300.00") if request.param == "Credit Card" else Decimal("300.00")
    account = create_account_via_service(
        seed_user, db.session, request.param, "Opened lately", owed, opened_on,
    )
    db.session.commit()
    return account


def _said_for(account, day, figure="120.00"):
    """The balance form's boxes, naming *day*: a card's asks what is owed, and says that it did."""
    boxes = {"anchor_balance": figure, "observed_on": day.isoformat()}
    return boxes | ({"asks_owed": "true"} if is_revolving(account) else {})


def _balances_typed_for(account):
    """How many balances are stored for *account*."""
    return db.session.query(AccountAnchorHistory).filter_by(account_id=account.id).count()


def test_the_save_refuses_it(auth_client, account, opened_on):
    """The day before it opened: refused in the form, and nothing stored."""
    answer = auth_client.patch(
        f"/accounts/{account.id}/true-up", data=_said_for(account, opened_on - timedelta(days=1)),
    )

    assert answer.status_code == 400
    assert _WHAT_TO_DO in answer.get_data(as_text=True)
    assert _balances_typed_for(account) == 1


def test_the_figures_shown_before_the_save_refuse_it(auth_client, account, opened_on):
    """The comparison under the boxes says so as the day is typed, and compares nothing."""
    answer = auth_client.get(
        f"/accounts/{account.id}/anchor-difference",
        query_string=_said_for(account, opened_on - timedelta(days=1)),
    )

    assert _WHAT_TO_DO in answer.get_data(as_text=True)


def test_the_first_day_the_box_takes_is_the_day_it_opened(auth_client, account, opened_on):
    """The browser's own bound is the save's, and that day is taken."""
    form = auth_client.get(f"/accounts/{account.id}/anchor-form").get_data(as_text=True)

    assert f'min="{opened_on.isoformat()}"' in form
    saved = auth_client.patch(
        f"/accounts/{account.id}/true-up", data=_said_for(account, opened_on),
    )
    assert saved.status_code == 200
    assert _balances_typed_for(account) == 2
