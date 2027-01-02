"""A year's refund that came is counted once, whatever item of it is in the plan (step#7648).

A refund's item can be archived and the refund counted again from the Taxes tab, so two items
can each hold a row of one return's one year: brought back beside the one that was received, or
moved into its year.  Whichever row holds the money, every other of that return and year is worth
nothing.

``tests/_tax_returns.py``'s filer: 2026's federal return gives $130.06 back, and $125.00 of it
came.  **Today is held at 2027-03-01**, before the refund's planned day, and sixty saved
paychecks end in April 2028.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.cash_ledger import amounts_by_key
from tests._definition_edits import post_edit
from tests._events import paid, paid_in_part
from tests._settle_days import undo_payment
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    record,
    tax_return_item,
    years_of_pay,
)
from tests._test_helpers import freeze_today

_FIRST = date(2027, 3, 15)
_CAME = Decimal("125.00")
#: What the return's refund is called where an archived item has its usual name.
_AGAIN = "Federal refund, counted again"
_NOTHING = Decimal("0.00")


@pytest.fixture(name="browser")
def _browser(monkeypatch, request, seed_user):
    """The filer's browser, signed in on the day held."""
    freeze_today(monkeypatch, date(2027, 3, 1))
    years_of_pay(seed_user, saved=60)
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="before")
def _before(browser, seed_user):
    """What checking stands at on July 1, 2027 with no refund in the plan."""
    assert browser
    return _checking(seed_user)


def _checking(owner):
    """What checking stands at on July 1, 2027, after every day a case plans the refund for."""
    db.session.expire_all()
    ctx = BalanceContext.build(owner["user"].id)
    return cash_balance_at(owner["account"], ctx, date(2027, 7, 1))


def _press(client, item, button):
    """Press *item*'s own *button* on the Recurring page: archive, or unarchive."""
    assert client.post(f"/templates/{item.id}/{button}").status_code == 302
    db.session.expire_all()
    assert item.is_active == (button == "unarchive")


def _row_in_2027(item):
    """*item*'s row on the plan for tax year 2026."""
    return db.session.query(Transaction).filter(
        Transaction.template_id == item.id,
        Transaction.is_deleted.is_(False),
        Transaction.occurs_on.between(date(2027, 1, 1), date(2027, 12, 31)),
    ).one()


def _worth(item):
    """What *item*'s row for tax year 2026 is worth, on a fresh read pass."""
    db.session.expire_all()
    row = _row_in_2027(item)
    return amounts_by_key([row], BalanceContext.build(item.user_id).amounts())[row.id]


def test_the_first_one_brought_back_after_the_second_came(browser, before, seed_user):
    """Archived, counted again and received; then that one archived and the first brought back."""
    first = tax_return_item(seed_user, FEDERAL, _FIRST)
    _press(browser, first, "archive")
    second = tax_return_item(seed_user, FEDERAL, _FIRST, called=_AGAIN)
    record(_row_in_2027(second), "125.00", date(2027, 2, 24))
    assert _checking(seed_user) - before == _CAME
    _press(browser, second, "archive")

    _press(browser, first, "unarchive")

    assert _worth(first) == _NOTHING
    assert _checking(seed_user) - before == _CAME


def test_the_second_one_moved_into_the_year_the_first_came_for(browser, before, seed_user):
    """Received and archived; the next one, for March 2028, is moved to June 1, 2027."""
    first = tax_return_item(seed_user, FEDERAL, _FIRST)
    record(_row_in_2027(first), "125.00", date(2027, 2, 24))
    _press(browser, first, "archive")
    second = tax_return_item(seed_user, FEDERAL, date(2028, 3, 15), called=_AGAIN)

    assert post_edit(browser, second, starts_on="2027-06-01").status_code == 200

    db.session.expire_all()
    assert _row_in_2027(second).due_date == date(2027, 6, 1)
    assert _worth(second) == _NOTHING
    assert _checking(seed_user) - before == _CAME


def test_one_that_came_in_two_parts_is_the_years(browser, before, seed_user):
    """$100.00 and $25.00 came, then it was marked received with no more to come: $125.00 in all.

    Its item is archived and the refund counted again for the same year.
    """
    first = tax_return_item(seed_user, FEDERAL, _FIRST)
    received = _row_in_2027(first)
    paid_in_part(received, Decimal("100.00"), on=date(2027, 2, 24))
    paid_in_part(received, Decimal("25.00"), on=date(2027, 2, 26))
    paid(received, amount=_NOTHING)
    db.session.commit()
    _press(browser, first, "archive")
    second = tax_return_item(seed_user, FEDERAL, _FIRST, called=_AGAIN)

    assert _worth(second) == _NOTHING
    assert _checking(seed_user) - before == _CAME


def test_undone_the_one_in_the_plan_is_worth_its_year_again(browser, before, seed_user):
    """Nothing is stored: with the payment taken back, the year is still to come, once.

    Its row is unpaid again though its item is archived, so both have one for the year.
    """
    first = tax_return_item(seed_user, FEDERAL, _FIRST)
    _press(browser, first, "archive")
    second = tax_return_item(seed_user, FEDERAL, _FIRST, called=_AGAIN)
    received = _row_in_2027(second)
    record(received, "125.00", date(2027, 2, 24))
    _press(browser, second, "archive")
    _press(browser, first, "unarchive")
    undo_payment(received)

    assert (_worth(first), _worth(second)) == (FEDERAL_2026, _NOTHING)
    assert _checking(seed_user) - before == FEDERAL_2026


def test_the_received_one_keeps_its_own_figure(browser, seed_user):
    """What it was planned at is not taken from it by its own payment."""
    assert browser
    item = tax_return_item(seed_user, FEDERAL, _FIRST)
    record(_row_in_2027(item), "125.00", date(2027, 2, 24))

    assert _worth(item) == FEDERAL_2026
