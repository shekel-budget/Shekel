"""The notice after a card's terms are saved names that payment's own next day, never one gone by.

What the save moves, and the rest of its notice, is ``test_a_terms_change_moves_the_payments``'s.
Each case is a card due on the 27th, saved as due on the 20th.
"""

from datetime import date

import pytest

from tests._held_clock import signed_in_on
from tests._recurring_items import monthly_bill
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _card_with_payment,
    _corrected,
)

_JAN_3 = date(2026, 1, 3)
_FEB_14 = date(2026, 2, 14)


@pytest.mark.usefixtures("seed_periods")
def test_one_still_unpaid_from_before_today_is_not_next(auth_client, seed_user):
    """On Feb 14 Jan 27's is unpaid and overdue: the next is Feb 20's."""
    with signed_in_on(auth_client, _FEB_14):
        card, _payment = _card_with_payment(seed_user)

        (said,) = _corrected(auth_client, card)

    assert said.endswith("The next payment is due Feb 20, 2026.")


@pytest.mark.usefixtures("seed_periods")
def test_another_items_earlier_day_is_not_the_payments(auth_client, seed_user):
    """Rent is due Jan 10, before the card's payment on Jan 20."""
    with signed_in_on(auth_client, _JAN_3):
        card, _payment = _card_with_payment(seed_user)
        monthly_bill(seed_user, seed_user["account"], date(2026, 1, 10))

        (said,) = _corrected(auth_client, card)

    assert said.endswith("The next payment is due Jan 20, 2026.")
