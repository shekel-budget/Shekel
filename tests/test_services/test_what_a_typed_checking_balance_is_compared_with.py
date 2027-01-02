"""What a balance typed for Checking is compared with: the records, less what had not posted.

step#1226's Decision.  What he types is SECU's AVAILABLE balance, which already has a purchase
out of it that SECU has not posted.  Checking's records hold that purchase only once it posts.
So the comparison takes it off, before the balance is saved (the form's preview) and after
(the account page), and one function answers both
(:func:`app.services.balance_at._outstanding.could_hold`).

Checking opened with $1,000.00.  $40.00 of groceries are bought on Jan 8 and $960.00 is typed
for Jan 10: ``1,000 - 40 = 960``, and nothing is unexplained.  *Compared with the records alone
it read $40.00 of spend nobody had recorded.*
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AcctCategoryEnum
from app.extensions import db
from app.models.ref import AccountType
from app.services.balance_at import (
    BalanceContext,
    cash_balance_at,
    cash_outstanding_difference,
    records_balance_at,
)
from tests._events import bought, in_balance, paid, shown
from tests._test_helpers import (
    add_txn,
    append_balance_assertion,
    create_account_of_type,
    create_envelope_txn,
    generate_row_of,
    make_expense_template,
    settle_instant_on,
)

_ZERO = Decimal("0.00")
_JAN_8 = date(2026, 1, 8)
_JAN_10 = date(2026, 1, 10)
_JAN_11 = date(2026, 1, 11)
_JAN_13 = date(2026, 1, 13)


@pytest.fixture(name="groceries")
def _groceries(seed_user, seed_periods):
    """A $300.00 envelope on Checking, in the paycheck Jan 2 opens."""
    return create_envelope_txn(
        seed_user, db.session, seed_periods[0], "Groceries", Decimal("300.00"),
    )


def _before_saving(seed_user, account, day=_JAN_10):
    """``(records, taken off)``: what the form compares a balance for *day* with."""
    db.session.commit()
    records = records_balance_at(
        account, BalanceContext.build(seed_user["user"].id), day,
    )
    return records.balance, records.not_posted


def _once_typed(seed_user, account, balance):
    """*balance* typed for Jan 10, and ``(records, taken off, unexplained)`` on the page."""
    typed = append_balance_assertion(
        db.session, account, Decimal(balance), settle_instant_on(_JAN_10),
    )
    db.session.commit()
    return typed, _on_the_page(seed_user, account)


def _on_the_page(seed_user, account):
    """``(records, taken off, unexplained)`` as the account page has them now."""
    db.session.expire_all()
    read = cash_outstanding_difference(
        account, BalanceContext.build(seed_user["user"].id),
    )
    return read.books, read.left_out.not_posted, read.amount


def test_a_purchase_still_waiting_is_taken_off(seed_user, groceries):
    """1,000 - 40 = $960.00 in the form and on the page, and Checking holds $1,000.00."""
    checking = seed_user["account"]
    bought(groceries, Decimal("40.00"), _JAN_8)

    assert _before_saving(seed_user, checking) == (Decimal("960.00"), Decimal("-40.00"))
    _, page = _once_typed(seed_user, checking, "960.00")

    assert page == (Decimal("960.00"), Decimal("-40.00"), _ZERO)
    assert cash_balance_at(
        checking, BalanceContext.build(seed_user["user"].id), _JAN_10,
    ) == Decimal("1000.00")


def test_one_the_bank_has_posted_since_is_too(seed_user, groceries):
    """It posted Jan 13, so Jan 10's comparison is what it was: 960.00 and nothing unexplained."""
    checking = seed_user["account"]
    bought(groceries, Decimal("40.00"), _JAN_8, bank_day=_JAN_13)

    assert _before_saving(seed_user, checking) == (Decimal("960.00"), Decimal("-40.00"))
    _, page = _once_typed(seed_user, checking, "960.00")

    assert page == (Decimal("960.00"), Decimal("-40.00"), _ZERO)
    # And a balance for the 13th has it in the records, with nothing to take off.
    assert _before_saving(seed_user, checking, _JAN_13) == (Decimal("960.00"), _ZERO)


def test_one_ticked_as_in_the_balance_comes_off_once(seed_user, groceries):
    """$960.00 typed, then the purchase ticked as in it: a record now, and still $960.00."""
    checking = seed_user["account"]
    purchase = bought(groceries, Decimal("40.00"), _JAN_8)
    typed, _ = _once_typed(seed_user, checking, "960.00")

    in_balance(typed, purchase)
    db.session.commit()

    assert _on_the_page(seed_user, checking) == (Decimal("960.00"), _ZERO, _ZERO)


def test_one_ticked_and_then_shown_later_comes_off_once(seed_user, groceries):
    """Ticked as in the $960.00, and SECU's file then has it Jan 13: still $960.00.

    The tick outlives the line (step#6891), so on Jan 10 it is one of the records, 1,000 - 40,
    and nothing is left to take off for it: taken off as well it would read $920.00.
    """
    checking = seed_user["account"]
    purchase = bought(groceries, Decimal("40.00"), _JAN_8)
    typed, _ = _once_typed(seed_user, checking, "960.00")
    in_balance(typed, purchase)
    shown(purchase, Decimal("-40.00"), _JAN_13)
    db.session.commit()

    assert _on_the_page(seed_user, checking) == (Decimal("960.00"), _ZERO, _ZERO)


def test_a_bill_ticked_and_then_shown_later_is_explained(seed_user, seed_periods):
    """A $40.00 bill ticked as in the $960.00, its line on Jan 13: $960.00, none unexplained.

    *Until step#6891 the line ended the tick.  The tick had recorded the bill after Jan 10, so
    nothing took it off, and $40.00 read as spent and never recorded.*
    """
    checking = seed_user["account"]
    bill = add_txn(
        db.session, seed_user, seed_periods[0], "Electric", "40.00", due_date=_JAN_8,
    )
    typed, _ = _once_typed(seed_user, checking, "960.00")
    shown(in_balance(typed, bill), Decimal("-40.00"), _JAN_13)
    db.session.commit()

    assert _on_the_page(seed_user, checking) == (Decimal("960.00"), _ZERO, _ZERO)


def test_a_bill_he_says_he_paid_by_then_is_taken_off(seed_user, seed_periods):
    """$40.00 paid Jan 8 and entered since, its line on Jan 13: $960.00, none unexplained.

    *Until step#6537 a matched bill was paid the day its line posted, and $40.00 read as spent
    and never recorded.*
    """
    checking = seed_user["account"]
    bill = add_txn(
        db.session, seed_user, seed_periods[0], "Electric", "40.00", due_date=_JAN_8,
    )
    _once_typed(seed_user, checking, "960.00")
    shown(paid(bill, on=_JAN_8), Decimal("-40.00"), _JAN_13)
    db.session.commit()

    assert _on_the_page(seed_user, checking) == (Decimal("960.00"), Decimal("-40.00"), _ZERO)


def test_one_bought_after_the_day_is_not(seed_user, groceries):
    """Bought Jan 11, it could not be out of a balance for Jan 10: $1,000.00."""
    checking = seed_user["account"]
    bought(groceries, Decimal("40.00"), _JAN_11)

    assert _before_saving(seed_user, checking) == (Decimal("1000.00"), _ZERO)
    _, page = _once_typed(seed_user, checking, "1000.00")
    assert page == (Decimal("1000.00"), _ZERO, _ZERO)


def test_a_refund_still_to_come_is_not_added(seed_user, groceries):
    """$15.00 back on Jan 8 and not posted: no bank counts it as available, so $1,000.00."""
    checking = seed_user["account"]
    bought(groceries, Decimal("-15.00"), _JAN_8)

    assert _before_saving(seed_user, checking) == (Decimal("1000.00"), _ZERO)


def test_what_a_debt_owes_leaves_a_purchase_out(seed_user, seed_periods):
    """A lender leaves a pending charge out of what is owed, as the records do: $100.00 owed."""
    db.session.add(AccountType(
        name="Store tab", user_id=seed_user["user"].id,
        category_id=ref_cache.acct_category_id(AcctCategoryEnum.LIABILITY),
    ))
    db.session.flush()
    tab = create_account_of_type(
        seed_user, db.session, "Store tab", "Corner store",
        anchor_balance=Decimal("-100.00"), observed_on=date(2026, 1, 2),
    )
    snacks = generate_row_of(make_expense_template(
        db.session, seed_user, amount="60.00", name="Snacks", is_envelope=True, account=tab,
    ), seed_periods[0])
    bought(snacks, Decimal("40.00"), _JAN_8)

    assert _before_saving(seed_user, tab) == (Decimal("-100.00"), _ZERO)
    _, page = _once_typed(seed_user, tab, "-100.00")
    assert page == (Decimal("-100.00"), _ZERO, _ZERO)


def test_the_form_and_the_page_say_what_came_off(auth_client, seed_user, groceries):
    """Both name the $40.00, so $960.00 of records does not read as a figure from nowhere."""
    checking = seed_user["account"]
    bought(groceries, Decimal("40.00"), _JAN_8)
    db.session.commit()

    form = " ".join(auth_client.get(
        f"/accounts/{checking.id}/anchor-difference",
        query_string={"anchor_balance": "950.00", "observed_on": "2026-01-10"},
    ).get_data(as_text=True).split())
    assert "$960.00" in form
    assert "-$10.00" in form
    assert "leave out $40.00 you spent that your bank had not posted" in form

    _once_typed(seed_user, checking, "950.00")
    page = " ".join(auth_client.get(
        f"/accounts/{checking.id}/outstanding-difference",
    ).get_data(as_text=True).split())
    assert "$960.00" in page
    assert "-$10.00" in page
    assert "Leaves out $40.00 you spent that your bank had not posted" in page
