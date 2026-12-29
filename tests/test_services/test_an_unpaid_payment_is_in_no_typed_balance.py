"""
Shekel Budget App -- a payment into a card not marked paid is in no balance typed for the card

Step#6528, its task#6701 (**ruling#6503** and **ruling#6516**).  Whether the card had the money
when its balance was typed is a thing only the owner knows, so nothing takes it as inside: until
the payment is marked paid both accounts still have it to leave, tomorrow, or on its date if
that is later.  The save that types the balance asks him; these are the figures with nothing
answered.  An extra payment's two cases, sent and not sent, are
``test_card_bill_counts_from_its_date.py``'s.

**The failing control**, measured on 2026-12-24 before the task, for $300.00 typed over the Jan 16
payoff, never sent, and $800.00 typed Jan 17: the card forgot the $300.00, Jan 30 asked $800.00
and checking ended at 1,000 - 300 - 800 = -$100.00, where $200.00 is right.

**The card**: $800.00 bought Jan 3, its books open Jan 1.  **Paydays are Jan 2, Jan 16, Jan 30 and
Feb 13.**  Checking opens at $1,000.00.
"""

from datetime import date
from decimal import Decimal

import pytest
from tests._card_charges import plan_charge
from tests._card_payments import (
    checking_and_card,
    one_off_payment,
    payday_payoff,
    payment_due,
    payment_price,
    type_over_payment,
)
from tests._card_terms import a_visa
from tests._typed_balances import true_up_card


_JAN_1 = date(2026, 1, 1)
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_11 = date(2026, 1, 11)
_JAN_12 = date(2026, 1, 12)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_30 = date(2026, 1, 30)
_FEB_1 = date(2026, 2, 1)
_FEB_2 = date(2026, 2, 2)


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


class TestAPayoffTypedOver:
    """$300.00 typed over the Jan 16 payoff, the card's balance typed Jan 17 (ruling#6516)."""

    @pytest.mark.parametrize("owed, asked, checking", [
        ("800.00", Decimal("500.00"), Decimal("200.00")),
        ("500.00", Decimal("200.00"), Decimal("500.00")),
    ], ids=["never-sent", "sent-and-not-said"])
    def test_the_next_payoff_counts_it_as_still_to_come(
        self, seed_user, card, owed, asked, checking,
    ):
        """Both accounts have the $300.00 leave tomorrow, and the card reads what was typed.

        $800.00 typed: Jan 30 asks 800 - 300 = $500.00 and checking ends at 1,000 - 300 -
        500 = $200.00.  $500.00 typed because it was sent, and nobody said so: 500 - 300 =
        $200.00 and 1,000 - 300 - 200 = $500.00, $300.00 high until he says it is in there.
        """
        payoff = payday_payoff(seed_user, card)
        type_over_payment(payment_due(payoff, _JAN_16), "300.00")
        true_up_card(card, owed, _JAN_17)

        assert checking_and_card(seed_user, card, _JAN_17, _JAN_17) == (
            Decimal("1000.00"), -Decimal(owed),
        )
        assert checking_and_card(seed_user, card, _JAN_17, date(2026, 1, 18)) == (
            Decimal("700.00"), Decimal("300.00") - Decimal(owed),
        )
        assert payment_price(payoff, _JAN_30, _JAN_17) == asked
        assert checking_and_card(seed_user, card, _JAN_17, _JAN_30)[0] == checking


class TestItStaysStillToCome:
    """Neither a payday nor the card's opening day changes it."""

    def test_two_paydays_later(self, seed_user, seed_periods, card):
        """$200.00 dated Jan 5, $800.00 typed Jan 10, read Feb 1: it leaves both on Feb 2.

        The card: -$800.00, then 200 - 800 = -$600.00.  Checking: $1,000.00, then $800.00.
        """
        one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)
        true_up_card(card, "800.00", _JAN_10)

        assert checking_and_card(seed_user, card, _FEB_1, _FEB_1) == (
            Decimal("1000.00"), Decimal("-800.00"),
        )
        assert checking_and_card(seed_user, card, _FEB_1, _FEB_2) == (
            Decimal("800.00"), Decimal("-600.00"),
        )

    def test_dated_the_day_the_cards_books_open(self, seed_user, seed_periods, card):
        """$200.00 dated Jan 1, read Jan 11: both accounts have it leave on Jan 12.

        The opening held it until this task: checking paid it and the card never took it.
        """
        one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_1)

        assert checking_and_card(seed_user, card, _JAN_11, _JAN_11) == (
            Decimal("1000.00"), Decimal("-800.00"),
        )
        assert checking_and_card(seed_user, card, _JAN_11, _JAN_12) == (
            Decimal("800.00"), Decimal("-600.00"),
        )
