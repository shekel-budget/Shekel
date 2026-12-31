"""
Shekel Budget App -- an account's opening moved earlier adds the bills it had left out

Step#4601, its task#7049 and the Decision of 2026-12-25 for it (finding#4882).  A recurring
item's dates start above the opening of every account it moves money in (ruling **R-PC85**),
so an opening leaves out what is dated by then.  Moved to an earlier day it left the bills
between the two days unmade until each was next edited, and the balance too high by them until
then.  The save that moves the opening adds them now, in the same transaction, from today's
paycheck on, and says how many.

**The money unless a case says otherwise.**  Today is Jan 22, in the paycheck of Jan 16 to 29.
An account's books open Jan 20, checking at $1,000.00 or a Visa at $0.00, with a $100.00 bill
on it each month from Jan 18, whose first charge that opening left out.  Every bill is made, and
every opening moved, by the page's own form.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.routes.accounts import opening as opening_routes
from app.services import cash_ledger
from app.services.balance_at import BalanceContext, cash_balance_at
from tests._definition_edits import save_edit
from tests._held_clock import held_at
from tests._test_helpers import create_account_of_type, months_deleted, restate_account_opening
from tests.test_routes.test_card_books_open_inside_a_paycheck import (
    _card_opened,
    _restated_by_its_form,
)
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import (
    _EVERY_MONTH,
    _dates,
    _first_row,
    _price_by_hand,
    _send,
    _set_up,
)

_JAN_3 = date(2026, 1, 3)
_JAN_10 = date(2026, 1, 10)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)
_JAN_29 = date(2026, 1, 29)
_FEB_18 = date(2026, 2, 18)

_ONE_ADDED = "1 planned item the later opening had left out was added, from this paycheck on."

# Asked for ahead of the signed-in client: a sign-in followed by a move of the clock ends it.
pytestmark = pytest.mark.usefixtures("on_jan_22", "seed_periods")


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22."""
    with held_at(_JAN_22):
        yield


def _opened_jan_20(seed_user, kind, name):
    """An account of *kind* whose books open Jan 20, checking or savings at $1,000.00."""
    if kind == "Credit Card":
        return _card_opened(seed_user, _JAN_20, name=name)
    account = create_account_of_type(
        seed_user, db.session, kind, name,
        anchor_balance=Decimal("1000.00"), observed_on=_JAN_20,
    )
    restate_account_opening(db.session, account, _JAN_20)
    db.session.commit()
    return account


@pytest.fixture(name="checking")
def _checking(seed_user):
    """A second checking account, its books open Jan 20 at $1,000.00."""
    return _opened_jan_20(seed_user, "Checking", "Second Checking")


def _billed(client, seed_user, account, starts_on=_JAN_18):
    """The $100.00 monthly bill on *account*, from *starts_on*."""
    return _set_up(
        client, seed_user, account, _EVERY_MONTH, starts_on=starts_on.isoformat(),
    )


def _due(definition):
    """The due dates of *definition*'s live rows, in order."""
    return [due for due, _came_on in _dates(definition)]


def _held(seed_user, account, day):
    """What *account* holds at the end of *day*, read Jan 22."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_22)
    return cash_balance_at(account, ctx, day)


def _opened_on(account):
    """The day *account*'s books open."""
    return cash_ledger.required_books_start(account.id).opened_on


def test_the_bill_left_out_is_added_and_the_balance_counts_it(
    auth_client, seed_user, checking,
):
    """finding#4882: opened Jan 10, Jan 18's $100.00 is owed, so Jan 29 holds $900.00.

    It read $1,000.00 until the bill was next edited.
    """
    bill = _billed(auth_client, seed_user, checking)
    assert _due(bill)[0] == _FEB_18
    assert _held(seed_user, checking, _JAN_29) == Decimal("1000.00")

    page = _restated_by_its_form(auth_client, checking, _JAN_10)

    # Said last: "that figure" is the opening's $1,000.00, which the message names first.
    assert (
        "Your balance is now that figure plus everything you have recorded since. Balances "
        f"you typed are unchanged, and each is checked against it. {_ONE_ADDED}"
    ) in page
    assert _due(bill)[:2] == [_JAN_18, _FEB_18]
    assert _held(seed_user, checking, _JAN_29) == Decimal("900.00")
    assert _opened_on(checking) == _JAN_10


def test_one_that_moves_to_another_account_later_is_added(
    auth_client, seed_user, checking,
):
    """It is Checking's from Mar 1, and Jan 18's $100.00 is this account's still."""
    bill = _billed(auth_client, seed_user, checking)
    save_edit(
        auth_client, bill, account_id=str(seed_user["account"].id),
        effective_from="2026-03-01",
    )

    assert _ONE_ADDED in _restated_by_its_form(auth_client, checking, _JAN_10)

    assert _due(bill)[:2] == [_JAN_18, _FEB_18]
    assert _held(seed_user, checking, _JAN_29) == Decimal("900.00")


def test_a_cards_bill_is_added_by_its_own_date(auth_client, seed_user):
    """On the Visa it is dated Jan 18, inside the $0.00 typed for Jan 20, which stands."""
    card = _opened_jan_20(seed_user, "Credit Card", "Visa")
    bill = _billed(auth_client, seed_user, card)
    assert _due(bill)[0] == _FEB_18

    page = _restated_by_its_form(auth_client, card, _JAN_10)

    assert f"restating those later balances is what clears it. {_ONE_ADDED}" in page
    assert _dates(bill)[0] == (_JAN_18, _JAN_18)
    assert _held(seed_user, card, _JAN_19) == Decimal("-100.00")
    assert _held(seed_user, card, _JAN_29) == Decimal("0.00")


def test_moved_earlier_again_it_adds_nothing(auth_client, seed_user, checking):
    """Jan 10 and then Jan 3: the Jan 18 bill is there already, and nothing is said of it."""
    bill = _billed(auth_client, seed_user, checking)
    _restated_by_its_form(auth_client, checking, _JAN_10)
    due = _due(bill)

    page = _restated_by_its_form(auth_client, checking, _JAN_3)

    assert "Books restated" in page
    assert "had left out" not in page
    assert _due(bill) == due


def test_rows_already_there_are_left_as_they_are(auth_client, seed_user, checking):
    """A row priced by hand, one cancelled and one paid are as they were, and one deleted is gone.
    """
    bill = _billed(auth_client, seed_user, checking)
    rows = db.session.query(Transaction).filter_by(
        template_id=bill.id,
    ).order_by(Transaction.occurs_on).all()
    priced, deleted, cancelled, paid = (row.id for row in rows[:4])
    place = rows[1].place_in_line
    _price_by_hand(auth_client, rows[0], "123.45")
    assert auth_client.delete(f"/transactions/{deleted}").status_code == 200
    assert auth_client.post(f"/transactions/{cancelled}/cancel").status_code == 200
    assert auth_client.post(f"/transactions/{paid}/mark-done").status_code == 200

    def _rows():
        """Every row of the bill, with each fact a pass could rewrite."""
        db.session.expire_all()
        return {
            row.id: (
                row.occurs_on, row.due_date, row.pay_period_id, row.status_id,
                row.is_deleted, row.is_override, row.version_id,
            )
            for row in db.session.query(Transaction).filter_by(template_id=bill.id)
        }

    before = _rows()
    assert len({before[one][3:6] for one in (priced, cancelled, paid)}) == 3
    assert deleted not in before and months_deleted(bill) == [(place, None)]

    page = _restated_by_its_form(auth_client, checking, _JAN_10)

    after = _rows()
    assert _ONE_ADDED in page
    assert {one: facts for one, facts in after.items() if one in before} == before
    assert [after[one][0] for one in after.keys() - before.keys()] == [_JAN_18]
    assert len(months_deleted(bill)) == 1


def test_a_paycheck_that_has_ended_gets_nothing(auth_client, seed_user, checking):
    """Monthly from Jan 10, opened Jan 3: Jan 10 is in the paycheck that ended Jan 15."""
    bill = _billed(auth_client, seed_user, checking, starts_on=_JAN_10)
    due = _due(bill)

    page = _restated_by_its_form(auth_client, checking, _JAN_3)

    assert "Books restated" in page
    assert "had left out" not in page
    assert _due(bill) == due
    assert _JAN_10 not in due


def test_an_item_on_another_account_is_untouched(auth_client, seed_user, checking):
    """The bill is on a savings account opened Jan 20 too, and it is checking that moves."""
    savings = _opened_jan_20(seed_user, "Savings", "Rainy Day")
    bill = _billed(auth_client, seed_user, savings)
    due = _due(bill)
    # A row missing here for a reason that is not the opening: this save has no say on it.
    restate_account_opening(db.session, savings, _JAN_10)
    db.session.commit()

    page = _restated_by_its_form(auth_client, checking, _JAN_10)

    assert "had left out" not in page
    assert _due(bill) == due


def test_a_transfer_into_the_account_is_added(auth_client, seed_user):
    """$200.00 a month into savings from Jan 18: savings holds $1,200.00 by Jan 29."""
    savings = _opened_jan_20(seed_user, "Savings", "Rainy Day")
    extra = _send(
        auth_client, seed_user, savings, _EVERY_MONTH, starts_on=_JAN_18.isoformat(),
    )
    assert _due(extra)[0] == _FEB_18

    page = _restated_by_its_form(auth_client, savings, _JAN_10)

    assert _ONE_ADDED in page
    assert _due(extra)[:2] == [_JAN_18, _FEB_18]
    assert _held(seed_user, savings, _JAN_29) == Decimal("1200.00")


@pytest.mark.parametrize("checking_opened, first_due", [(_JAN_20, _FEB_18), (_JAN_19, _JAN_18)])
def test_a_transfer_waits_for_the_other_account_too(
    auth_client, seed_user, checking_opened, first_due,
):
    """Jan 18 is a Sunday and Jan 19 a bank holiday, so its transfer leaves checking on Jan 20.

    A balance given for the end of Jan 20 holds it, and it stays out.  One given for Jan 19 does
    not, and it is added.
    """
    savings = _opened_jan_20(seed_user, "Savings", "Rainy Day")
    restate_account_opening(db.session, seed_user["account"], checking_opened)
    db.session.commit()
    extra = _send(
        auth_client, seed_user, savings, _EVERY_MONTH, starts_on=_JAN_18.isoformat(),
    )
    assert _due(extra)[0] == _FEB_18

    page = _restated_by_its_form(auth_client, savings, _JAN_10)

    assert "Books restated" in page
    assert ("had left out" in page) is (first_due == _JAN_18)
    assert _due(extra)[0] == first_due


def test_a_save_that_changes_only_the_figure_adds_nothing(
    auth_client, seed_user, checking,
):
    """Opened the same day at $1,500.00: a bill missing for another reason stays missing."""
    bill = _billed(auth_client, seed_user, checking)
    db.session.delete(_first_row(bill))
    db.session.commit()
    due = _due(bill)

    response = auth_client.post(f"/accounts/{checking.id}/opening", data={
        "opened_on": _JAN_20.isoformat(), "opening_equity": "1500.00",
        "asks_owed": "false",
    }, follow_redirects=True)

    page = response.data.decode()
    assert "Books restated" in page
    assert "had left out" not in page
    assert _due(bill) == due


def test_the_opening_and_the_bills_are_saved_together(
    auth_client, seed_user, checking, monkeypatch,
):
    """The adding fails: the opening is still Jan 20, and no bill was made."""
    bill = _billed(auth_client, seed_user, checking)
    due = _due(bill)

    def _fails(_account):
        """Stand in for a pass that cannot finish."""
        raise RuntimeError("the pass did not finish")

    monkeypatch.setattr(opening_routes, "add_rows_an_earlier_opening_admits", _fails)
    with pytest.raises(RuntimeError, match="the pass did not finish"):
        _restated_by_its_form(auth_client, checking, _JAN_10)
    db.session.rollback()

    assert _opened_on(checking) == _JAN_20
    assert _due(bill) == due
