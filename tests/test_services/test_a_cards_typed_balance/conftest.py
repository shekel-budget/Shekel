"""The example both files work: $200.00 owed for Jan 17, a payoff each payday, and two purchases
before the next balance is typed (step#7183).
"""

from datetime import date
from decimal import Decimal

import pytest

from tests._events import all_events
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_services.test_card_bill_counts_from_its_date import (
    _envelope,
    _swipe,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _payoff, _true_up
from tests.test_services.test_card_payment_price import _card

_JAN_17 = date(2026, 1, 17)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)


@pytest.fixture(name="card")
def _the_card(seed_user):
    """A card owing nothing."""
    return _card(seed_user)


@pytest.fixture(name="payoff")
def _the_payoff(seed_user, seed_periods, card):
    """The payoff of everything owed, one each payday of the schedule."""
    assert seed_periods[1].start_date == date(2026, 1, 16), "the example's paydays"
    return _payoff(seed_user, card)


@pytest.fixture(name="buy")
def _buy(seed_user, seed_periods, card, payoff):
    """$200.00 owed for Jan 17, then buy *purchases*, all their envelope holds; their ids."""
    def buy(*purchases):
        assert _row_of(payoff, _JAN_30) is not None, "the payoff he sends"
        _true_up(card, "200.00", _JAN_17)
        envelope = _envelope(
            seed_user, seed_periods[1], str(sum(Decimal(amount) for amount, _day in purchases)),
        )
        for amount, day in purchases:
            _swipe(seed_user, envelope, card, amount, day)
        return [
            event.ref for event in sorted(all_events(), key=lambda event: event.ref)
            if card.id in {side.account_id for side in event.sides}
        ]
    return buy


@pytest.fixture(name="bought")
def _bought(buy):
    """The example's two purchases, the $400.00's id first."""
    return buy(("400.00", _JAN_20), ("250.00", _JAN_27))
