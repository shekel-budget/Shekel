"""Cancelling an envelope that holds a purchase is refused, and says what it holds.

ruling#2033 (step#6230).  The case: checking opens at $1,000.00, and Groceries plans
$100.00 this paycheck and holds a $40.00 purchase.  Cancelling says nothing will be spent
on Groceries, which the purchase says is not so.  The window's "Skip it this time" says so
in its place; graded here are the doors a page from before the purchase, or from before the
window, may still press: the skip's own, and a Save that posts Status as Cancelled.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.row_valuation import settled_figure
from app.utils.dates import display_today
from tests._cards import add_card
from tests._events import bought, payment_of, purchases_of
from tests._form_controls import press
from tests._popups import bills_popup
from tests._test_helpers import (
    cancelled_by_hand,
    create_envelope_txn,
    leftover_answer_for,
    one_off_row_of,
)
from tests.test_routes._undo_button import why_not

#: This paycheck in ``seed_periods_today``.
_NOW = 4

_HOLDS_ONE = (
    "Groceries holds 1 purchase ($40.00). Remove it to skip Groceries, "
    "or close Groceries at what was spent."
)


@pytest.fixture(name="groceries")
def _groceries(seed_user, seed_periods_today):
    """The $100.00 envelope, holding nothing."""
    row = create_envelope_txn(
        seed_user, db.session, seed_periods_today[_NOW], "Groceries", Decimal("100.00"),
    )
    db.session.commit()
    return row


def _spent(groceries, *amounts, **where):
    """Record a purchase of each of *amounts* today, which the bank took today."""
    for amount in amounts:
        bought(
            groceries, Decimal(amount), display_today(),
            **{"bank_day": display_today(), **where},
        )
    db.session.commit()


def _by_the_button(client, row):
    """Press "Skip it this time", as a window drawn before the purchase does."""
    return client.post(f"/transactions/{row.id}/cancel")


def _by_an_older_page(client, row, **typed):
    """Save with Status set to Cancelled and *typed* beside it, as an older page posts it."""
    saved = press(bills_popup(client, row), "Save", **typed)
    saved.posted["status_id"] = [str(ref_cache.status_id(StatusEnum.CANCELLED))]
    return saved.send(client)


_EITHER_WAY = pytest.mark.parametrize(
    "cancel", [_by_the_button, _by_an_older_page], ids=["the skip", "an older page"],
)


def _is(row, status):
    """Whether *row* is in *status*, read afresh."""
    db.session.expire_all()
    return db.session.get(Transaction, row.id).status_id == ref_cache.status_id(status)


def _checking(seed_user):
    """Checking's balance today, read afresh."""
    return cash_balance_at(
        seed_user["account"], BalanceContext.build(seed_user["user"].id), display_today(),
    )


class TestTheCancelIsRefused:
    """Nothing changes, and the words say what is there and what to do."""

    @_EITHER_WAY
    def test_one_purchase(self, auth_client, seed_user, groceries, cancel):
        """The row stays open, the purchase stays under it and checking stays at $960.00."""
        _spent(groceries, "40.00")
        held = purchases_of(groceries)

        response = cancel(auth_client, groceries)

        assert response.status_code == 400
        assert _HOLDS_ONE in response.get_data(as_text=True)
        assert _is(groceries, StatusEnum.PROJECTED)
        assert purchases_of(groceries) == held
        assert _checking(seed_user) == Decimal("960.00")

    @pytest.mark.parametrize(("amounts", "come_to"), [
        (("40.00", "25.00"), "$65.00"),
        # Bought and taken back: $0.00 in all, and two records of money that moved.
        (("40.00", "-40.00"), "$0.00"),
    ])
    def test_more_than_one(self, auth_client, groceries, amounts, come_to):
        """The count and what they come to, never whether that is anything."""
        _spent(groceries, *amounts)

        response = _by_the_button(auth_client, groceries)

        assert response.status_code == 400
        assert (
            f"Groceries holds 2 purchases ({come_to}). Remove them to skip Groceries, "
            "or close Groceries at what was spent."
        ) in response.get_data(as_text=True)
        assert _is(groceries, StatusEnum.PROJECTED)

    def test_a_purchase_still_on_its_way_to_the_bank(self, auth_client, groceries):
        """No bank day yet: the money is spent all the same."""
        _spent(groceries, "40.00", bank_day=None)

        response = _by_the_button(auth_client, groceries)

        assert response.status_code == 400
        assert _HOLDS_ONE in response.get_data(as_text=True)
        assert _is(groceries, StatusEnum.PROJECTED)

    def test_a_purchase_on_a_card(self, auth_client, seed_user, groceries):
        """Bought on the Visa under checking's envelope: it is Groceries' spending."""
        visa = add_card(seed_user)
        db.session.commit()
        _spent(groceries, "40.00", bank_day=None, account=visa)

        response = _by_the_button(auth_client, groceries)

        assert response.status_code == 400
        assert _HOLDS_ONE in response.get_data(as_text=True)
        assert _is(groceries, StatusEnum.PROJECTED)

    def test_what_else_the_save_typed_is_not_kept(self, auth_client, groceries):
        """Status set to Cancelled beside a new amount: neither is stored."""
        _spent(groceries, "40.00")
        amount = groceries.estimated_amount

        response = _by_an_older_page(auth_client, groceries, estimated_amount="250.00")

        assert response.status_code == 400
        assert _HOLDS_ONE in response.get_data(as_text=True)
        assert _is(groceries, StatusEnum.PROJECTED)
        assert db.session.get(
            Transaction, groceries.id,
        ).estimated_amount == amount


def test_the_skip_of_an_envelope_that_holds_a_purchase(auth_client, groceries):
    """The refusal's own words, before anything is pressed."""
    assert why_not(bills_popup(auth_client, groceries), "Skip it this time") is None

    _spent(groceries, "40.00")

    assert why_not(
        bills_popup(auth_client, groceries), "Skip it this time",
    ) == _HOLDS_ONE


class TestWhatTheWordsSayToDo:
    """Each act the refusal names is one the owner can take."""

    @_EITHER_WAY
    def test_an_envelope_that_holds_nothing_cancels(self, auth_client, groceries, cancel):
        """The control: with no purchase there is nothing to refuse."""
        assert cancel(auth_client, groceries).status_code == 200
        assert _is(groceries, StatusEnum.CANCELLED)

    def test_remove_it_then_cancel(self, auth_client, seed_user, groceries):
        """The purchase was never real: checking is back at $1,000.00, then the row cancels."""
        _spent(groceries, "40.00")
        (purchase,) = purchases_of(groceries)

        removed = auth_client.delete(
            f"/transactions/{groceries.id}/entries/{purchase.ref}",
        )

        assert removed.status_code == 200
        assert _by_the_button(auth_client, groceries).status_code == 200
        assert _is(groceries, StatusEnum.CANCELLED)
        assert _checking(seed_user) == Decimal("1000.00")

    def test_mark_it_paid(self, auth_client, seed_user, groceries):
        """The purchase was real: Groceries closes at the $40.00 and checking stays at $960.00."""
        _spent(groceries, "40.00")
        held = purchases_of(groceries)

        paid = press(bills_popup(auth_client, groceries), "Close it now").send(auth_client)

        assert paid.status_code == 200
        assert _is(groceries, StatusEnum.DONE)
        assert purchases_of(groceries) == held
        assert _checking(seed_user) == Decimal("960.00")

    def test_mark_it_paid_where_its_item_takes_no_purchases(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A bill is paid what is left of it, beside what was bought (step#6239, not R-BAL78).

        A one-time Groceries with $40.00 bought, its item made "Unpaid until paid" behind
        the doors, which refuse it while the row holds a purchase (step#6530).
        Cancelling is refused as before, and Paid, which the refusal names, records the
        $60.00 left of its $100.00: checking is at 1000 - 40 - 60.
        """
        groceries = one_off_row_of(
            seed_periods_today[_NOW], name="Groceries", amount="100.00",
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=seed_user["categories"]["Groceries"].id,
            is_envelope=True,
        )
        db.session.commit()
        _spent(groceries, "40.00")
        held = purchases_of(groceries)
        groceries.template.leftover_answer_id = leftover_answer_for()
        db.session.commit()
        db.session.expire_all()
        assert not groceries.tracks_purchases, "precondition: a bill holding a purchase"

        refused = _by_the_button(auth_client, groceries)
        paid = press(
            bills_popup(auth_client, groceries), "Paid from Checking",
        ).send(auth_client)

        assert refused.status_code == 400
        assert _HOLDS_ONE in refused.get_data(as_text=True)
        assert paid.status_code == 200
        assert _is(groceries, StatusEnum.DONE)
        assert payment_of(groceries).amount == Decimal("60.00")
        assert settled_figure(groceries) == Decimal("100.00")
        assert purchases_of(groceries) == held
        assert _checking(seed_user) == Decimal("900.00")


class TestARowCancelledByHand:
    """Only entering Cancelled is refused, so a row that is there already is never stuck."""

    def test_saving_it_as_it_is(self, auth_client, groceries):
        """Status posted as it stands: nothing is refused."""
        _spent(groceries, "40.00")
        cancelled_by_hand(db.session, groceries)

        assert _by_the_button(auth_client, groceries).status_code == 200
        assert _is(groceries, StatusEnum.CANCELLED)

    def test_setting_it_back(self, auth_client, groceries):
        """Cancelled to Projected, which is the way out of the state."""
        _spent(groceries, "40.00")
        cancelled_by_hand(db.session, groceries)

        response = press(
            bills_popup(auth_client, groceries), "Put it back",
        ).send(auth_client)

        assert response.status_code == 200
        assert _is(groceries, StatusEnum.PROJECTED)
