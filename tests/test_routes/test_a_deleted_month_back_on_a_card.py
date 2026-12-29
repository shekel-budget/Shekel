"""
Shekel Budget App -- a deleted month brought back onto a card is counted by it once

Step#5217, its task#7222, and the Decision "A month you bring back onto a card is due the day it
was due before you deleted it, or today if the card's balance was typed without it."  A card's
typed balance holds every bill dated on or before its day (ruling#2926), so a bill back too early
is never paid, and one back too late is counted twice.

The card owes $0.00 by the balance typed for Jan 20, and each payday pays what it owes.  Streaming
is $100.00 every paycheck, set up today, Jan 22, so Jan 16's is due Jan 22 on the card and Jan 16
on checking.  Paydays are every second Friday from Jan 2, 2026.  Checking holds $1,000.00.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.extensions import db
from tests._card_payments import checking_and_card, payday_payoff, payment_price
from tests._card_terms import a_visa
from tests._definition_edits import delete_by_its_popover
from tests._held_clock import held_at, signed_in_on
from tests._recurring_items import row_answering
from tests._test_helpers import (
    append_balance_assertion,
    create_account_of_type,
    month_brought_back,
    months_offered,
    restate_account_opening,
)
from tests._typed_balances import true_up_card
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import (
    _EVERY_PAYCHECK,
    _FEB_3,
    _JAN_16,
    _JAN_18,
    _JAN_20,
    _JAN_22,
    _JAN_24,
    _JAN_25,
    _JAN_28,
    _JAN_29,
    _JAN_30,
    _dates,
    _edit,
    _send,
    _set_up,
)


@pytest.fixture(name="on_jan_22")
def _on_jan_22(request):
    """Today is Jan 22, inside Jan 16's paycheck."""
    request.getfixturevalue("seed_periods")
    with held_at(_JAN_22):
        yield


@pytest.fixture(name="the_card")
def _the_card(request, seed_user):
    """``(card, payoff)``: a card owing $0.00 on Jan 20, and what pays it off each payday."""
    request.getfixturevalue("on_jan_22")
    card = a_visa(seed_user)
    payoff = payday_payoff(seed_user, card)
    db.session.commit()
    true_up_card(card, "0.00", _JAN_20)
    return card, payoff


def _typed_since(card, item):
    """$0.00 typed for *card* for Jan 25, once a month of *item* was deleted."""
    (deleted,) = item.deleted_occurrences
    append_balance_assertion(
        db.session, card, Decimal("0.00"), datetime(2026, 1, 25, 18, tzinfo=timezone.utc),
        recorded_at=deleted.created_at + timedelta(minutes=1),
    )
    db.session.commit()


def _owes(seed_user, card, payoff, as_of):
    """What the card owes on Jan 29, and what Jan 30's payment is, read on *as_of*."""
    return (
        -checking_and_card(seed_user, card, as_of, _JAN_29)[1],
        payment_price(payoff, _JAN_30, as_of),
    )


_NOTHING = (Decimal("0.00"), Decimal("0.00"))
_ONE = (Decimal("100.00"), Decimal("100.00"))


class TestABillThatWasOnTheCard:
    """Back on the card it was deleted from."""

    def test_it_is_due_the_day_it_came_onto_the_card(
        self, the_card, auth_client, seed_user,
    ):
        """Due Jan 22, after the $0.00 of Jan 20: Jan 30 pays its $100.00 again.

        On its schedule's day, Jan 16, the $0.00 would be taken to hold it.
        """
        card, payoff = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        with signed_in_on(auth_client, _JAN_24):
            delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))
            assert _owes(seed_user, card, payoff, _JAN_24) == _NOTHING

            month_brought_back(bill, _JAN_16)

            assert _dates(bill)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]
            assert _owes(seed_user, card, payoff, _JAN_24) == _ONE

    def test_a_balance_that_held_it_holds_it_still(self, the_card, auth_client, seed_user):
        """Due Jan 18, inside the $0.00 of Jan 20: back there, it is not owed a second time."""
        card, payoff = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK, starts_on=_JAN_18.isoformat(),
        )
        with signed_in_on(auth_client, _JAN_24):
            delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))

            month_brought_back(bill, _JAN_16)

            assert _dates(bill)[0] == (_JAN_18, _JAN_18)
            assert _owes(seed_user, card, payoff, _JAN_24) == _NOTHING

    def test_a_balance_typed_without_it_does_not_hold_it(
        self, the_card, auth_client, seed_user,
    ):
        """Deleted, then $0.00 typed for Jan 25; back on Jan 28 it is due then, and is paid."""
        card, payoff = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))
        _typed_since(card, bill)
        with signed_in_on(auth_client, _JAN_28):
            month_brought_back(bill, _JAN_16)

            assert _dates(bill)[:2] == [(_JAN_28, _JAN_28), (_JAN_30, _JAN_22)]
            assert _owes(seed_user, card, payoff, _JAN_28) == _ONE

    def test_a_later_balance_does_not_let_it_go(self, the_card, auth_client, seed_user):
        """Due Jan 18, inside the $0.00 of Jan 20, and $0.00 again for Jan 25: due Jan 18 still."""
        card, payoff = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK, starts_on=_JAN_18.isoformat(),
        )
        delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))
        _typed_since(card, bill)
        with signed_in_on(auth_client, _JAN_28):
            month_brought_back(bill, _JAN_16)

            assert _dates(bill)[0] == (_JAN_18, _JAN_18)
            assert _owes(seed_user, card, payoff, _JAN_28) == _NOTHING

    def test_its_paycheck_can_have_ended(self, the_card, auth_client, seed_user):
        """Deleted, $0.00 typed for Jan 25, and back on Feb 3: due then, not back on Jan 16."""
        card, _payoff_of_it = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))
        _typed_since(card, bill)
        with signed_in_on(auth_client, _FEB_3):
            month_brought_back(bill, _JAN_16)

            assert _dates(bill)[0] == (_FEB_3, _FEB_3)

    def test_one_still_to_come_is_due_its_own_day(self, the_card, auth_client, seed_user):
        """Jan 30's, deleted, the balance typed for Jan 25: no balance has reached its day."""
        card, _payoff = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        delete_by_its_popover(auth_client, row_answering(bill, _JAN_30))
        _typed_since(card, bill)
        with signed_in_on(auth_client, _JAN_25):
            month_brought_back(bill, _JAN_30)

        assert _dates(bill)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]


def test_a_bill_moved_onto_the_card_since(the_card, auth_client, seed_user):
    """Due Jan 16 on checking and deleted, then moved; back on Jan 28 it is due that day.

    The $0.00 typed for Jan 25 never held it, so Jan 30 pays its $100.00.
    """
    card, payoff = the_card
    bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
    delete_by_its_popover(auth_client, row_answering(bill, _JAN_16))
    _edit(auth_client, bill, account_id=str(card.id))
    _typed_since(card, bill)
    with signed_in_on(auth_client, _JAN_28):
        month_brought_back(bill, _JAN_16)

        assert _dates(bill)[0] == (_JAN_28, _JAN_28)
        assert _owes(seed_user, card, payoff, _JAN_28) == _ONE


def test_a_payment_into_the_card_is_due_the_day_it_was(the_card, auth_client, seed_user):
    """$200.00 more to the card, due Jan 22: no balance holds one not marked paid (ruling#6516)."""
    card, _payoff = the_card
    extra = _send(auth_client, seed_user, card, _EVERY_PAYCHECK)
    delete_by_its_popover(auth_client, row_answering(extra, _JAN_16))
    _typed_since(card, extra)
    with signed_in_on(auth_client, _JAN_28):
        month_brought_back(extra, _JAN_16)

    assert _dates(extra)[0] == (_JAN_22, _JAN_22)


@pytest.mark.parametrize("make", [_set_up, _send], ids=["bill", "transfer"])
class TestACardWhoseBooksOpenAfterTheSchedulesDay:
    """A second card opens Jan 20, inside Jan 16's paycheck: only the day it is due is asked."""

    @staticmethod
    def _second(seed_user):
        """A card whose books open on Jan 20."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Second card",
        )
        restate_account_opening(db.session, card, _JAN_20)
        db.session.commit()
        return card

    @pytest.mark.usefixtures("on_jan_22")
    def test_set_up_on_it(self, auth_client, seed_user, make):
        """Due Jan 22, after the books open, so it is offered and comes back due Jan 22."""
        item = make(auth_client, seed_user, self._second(seed_user), _EVERY_PAYCHECK)
        delete_by_its_popover(auth_client, row_answering(item, _JAN_16))
        assert list(months_offered(item)) == [_JAN_16]

        month_brought_back(item, _JAN_16)

        assert _dates(item)[0] == (_JAN_22, _JAN_22)
        assert not months_offered(item)

    @pytest.mark.usefixtures("on_jan_22")
    def test_its_books_restated_to_open_after_it(self, auth_client, seed_user, make):
        """Due Jan 22 and deleted, then the books open Jan 24: held by them, so not offered."""
        card = self._second(seed_user)
        item = make(auth_client, seed_user, card, _EVERY_PAYCHECK)
        delete_by_its_popover(auth_client, row_answering(item, _JAN_16))
        with signed_in_on(auth_client, _JAN_25):
            assert list(months_offered(item)) == [_JAN_16]

            restate_account_opening(db.session, card, _JAN_24)
            db.session.commit()

            assert not months_offered(item)

    @pytest.mark.usefixtures("on_jan_22")
    def test_moved_onto_it(self, auth_client, seed_user, make):
        """Deleted elsewhere and moved here on Jan 22, it comes onto this card that day."""
        first = seed_user["account"] if make is _set_up else a_visa(seed_user)
        db.session.commit()
        item = make(auth_client, seed_user, first, _EVERY_PAYCHECK)
        delete_by_its_popover(auth_client, row_answering(item, _JAN_16))
        second = str(self._second(seed_user).id)
        _edit(auth_client, item, **(
            {"account_id": second} if make is _set_up else {"to_account_id": second}
        ))

        month_brought_back(item, _JAN_16)

        assert _dates(item)[0] == (_JAN_22, _JAN_22)
