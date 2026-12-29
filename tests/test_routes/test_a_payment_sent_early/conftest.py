"""The example every file here works: a card's payment is sent and not marked Paid, and then the
card's new balance is typed (step#7183).  Today is Jan 28 in all of them.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from tests._card_charges import groceries_envelope, swipe_card
from tests._card_payments import checking_and_card, payday_payoff
from tests._card_terms import a_visa
from tests._cards import tick_the_purchases
from tests._events import all_events
from tests._typed_balances import true_up_card
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at

_JAN_5 = date(2026, 1, 5)
_JAN_6 = date(2026, 1, 6)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)


@pytest.fixture(name="on_jan_28", autouse=True)
def _on_jan_28():
    """Today is Jan 28, from before the client signs in."""
    with _held_at(_JAN_28):
        yield


@pytest.fixture(name="client")
def _client(request):
    """The signed-in client."""
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user):
    """A card, its $200.00 typed for Jan 17 by the example that needs it."""
    return a_visa(seed_user)


@pytest.fixture(name="bought")
def _bought(seed_user, seed_periods, card):
    """The example's two purchases once $200.00 is typed, all their envelope holds; their ids."""
    true_up_card(card, "200.00", _JAN_17)
    envelope = groceries_envelope(seed_user, seed_periods[1], "650.00")
    for amount, day in (("400.00", _JAN_20), ("250.00", _JAN_27)):
        swipe_card(seed_user, envelope, card, amount, day)
    return [
        event.ref for event in sorted(all_events(), key=lambda event: event.ref)
        if card.id in {side.account_id for side in event.sides}
    ]


@pytest.fixture(name="payment")
def _the_payoff_sent(request, seed_user, card):
    """Jan 30's payoff of everything owed, which he sends on Jan 27.

    *bought* is made first, as it is in the example.
    """
    request.getfixturevalue("bought")
    return _row_of(payday_payoff(seed_user, card), _JAN_30)


@pytest.fixture(name="ends_at")
def _ends_at(seed_user, card):
    """What checking holds once the card is paid off."""
    def read():
        db.session.expire_all()
        checking, held = checking_and_card(seed_user, card, _JAN_28, _FEB_13)
        assert held == Decimal("0.00"), "the card is paid off"
        return checking
    return read


@pytest.fixture(name="typed")
def _typed(request, card):
    """$250.00 typed for Jan 28 with nothing ticked, which the save has nothing to ask about.

    *payment* and *bought* are there before it, as in the example.
    """
    request.getfixturevalue("payment")
    request.getfixturevalue("bought")
    true_up_card(card, "250.00", _JAN_28)


@pytest.fixture(name="ticked")
def _ticked(request, card):
    """The two purchases ticked after that, so the $600.00 comes to light.

    *typed* comes first.
    """
    request.getfixturevalue("typed")
    tick_the_purchases(card)


@pytest.fixture(name="overdue")
def _overdue(seed_user, seed_periods, card):
    """Jan 16's payment, set to pay the $600.00, before anything is ticked.

    A list offers a payment from the day it is due, so here the example runs earlier: $200.00
    typed for Jan 5 and $400.00 bought Jan 6, all $600.00 sent on Jan 27, then $250.00 bought and
    $250.00 typed for Jan 28.
    """
    true_up_card(card, "200.00", _JAN_5)
    payoff = payday_payoff(seed_user, card)
    for period, amount, day in ((0, "400.00", _JAN_6), (1, "250.00", _JAN_27)):
        swipe_card(
            seed_user, groceries_envelope(seed_user, seed_periods[period], amount), card, amount,
            day,
        )
    true_up_card(card, "250.00", _JAN_28)
    return _row_of(payoff, _JAN_16)
