"""
Shekel Budget App -- a statement due today, its balance typed that day or not

Plan step **credit_card:CC-6**, its task#4185, and step#6528 (**ruling#6699**).  A payment not
marked paid is in no typed balance, so the page offers what to pay by the due date, and the
door plans it, whether or not the card's balance was typed that day.  *Until step#6528 a
balance typed on the due date was taken to hold any payment dated that day: the page drew a
sentence in place of the form and the door refused.*

A payment planned dated today lands tomorrow (ruling **R-G**), and still pays the statement by
its due date, which counts what is dated by it (task#4191, from task#4119's review, L2).

The card and the calendar are :mod:`tests.test_routes.test_card_statement_payment`'s:
$800 on the Visa Jan 3, on the statement closing Jan 5 and due Jan 27, payoff
rows each payday from Checking, Jan 16's cancelled.  **Today is held at Jan
27**, the due date itself.
"""

from datetime import date
from decimal import Decimal

import pytest

from tests._test_helpers import freeze_today
from tests.test_routes.test_a_terms_change_moves_the_payments import _figure, _row_on
from tests.test_routes.test_card_statement_payment import (
    _NAME,
    _flashes,
    _form,
    _page,
    _planned,
    _press,
    _unpaid,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up

_JAN_16 = date(2026, 1, 16)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)

@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock the doors and their passes read at Jan 27."""
    freeze_today(monkeypatch, _JAN_27)


class TestADueDateWhoseBalanceIsStated:
    """$800.00 typed today: the form is drawn, and a payment dated today comes off it."""

    def test_the_page_draws_the_form(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$800 owed typed today: below the minimum, and $25.00, $800.00 and $800.00 offered.

        The payment asked of Jan 27 lands Jan 28 (ruling R-G) and reads the
        true-up, ``800.00`` owed, so the ``25.00`` minimum is still to pay.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            _true_up(card, "800.00", _JAN_27)

            page = _page(auth_client, card)
            shown = dict(_form(page, card.id))

            assert "The statement closing Jan 5 needs at least" in page
            assert [
                shown[f"shown_{each}"] for each in ("minimum", "statement", "everything")
            ] == ["25.00", "800.00", "800.00"]

    def test_the_statement_balance_planned_pays_the_card_off(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The form drawn before $800 was typed today, pressed after: $800.00 planned.

        The true-up changed none of the figures the page drew.  The payment lands Jan 28
        and takes the $800.00 typed to 800 - 800 = $0.00, so Jan 30's payoff row asks
        $0.00 and the warning is gone.
        """
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)
            page = _page(auth_client, card)
            _true_up(card, "800.00", _JAN_27)

            _press(auth_client, card, page, "statement")

            assert _flashes(auth_client) == [
                "Planned $800.00 from Checking to Visa, due Jan 27, 2026.",
            ]
            assert _planned(card) == {
                _NAME: (_JAN_27, _JAN_16, seed_user["account"].id),
            }
            assert _figure(_row_on(payoff, _JAN_30).id, seed_user) == Decimal("0.00")
            assert "The statement closing Jan 5" not in _page(auth_client, card)

    def test_a_typed_amount_planned_comes_off_it_too(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$100 typed on that page: planned, and Jan 30's row asks 800 - 100 = $700.00."""
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)
            page = _page(auth_client, card)
            _true_up(card, "800.00", _JAN_27)

            _press(auth_client, card, page, "typed", "100.00")

            assert set(_planned(card)) == {_NAME}
            assert _figure(_row_on(payoff, _JAN_30).id, seed_user) == Decimal("700.00")


class TestADueDateThatIsToday:
    """No true-up today: the form is drawn, and a payment planned today pays by the due date."""

    def test_the_minimum_planned_today_pays_it_by_today(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The minimum pressed on Jan 27: $25.00 due Jan 27, Jan 30's row $775.00, then refused.

        The row is dated Jan 27, in Jan 16's paycheck, and lands Jan 28 (ruling
        R-G), so Jan 30's payoff row, the card at the end of Jan 29, is
        ``800.00 - 25.00 = 775.00``.  Dated by the due date, it pays the
        minimum, so the statement is paid in part, ``800.00 - 25.00 =
        775.00`` left of it.  The same page pressed again posts the $25.00 it
        offered, which the plan no longer offers.
        """
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)
            page = _page(auth_client, card)

            _press(auth_client, card, page, "minimum")

            assert _flashes(auth_client) == [
                "Planned $25.00 from Checking to Visa, due Jan 27, 2026.",
            ]
            assert _planned(card) == {
                _NAME: (_JAN_27, _JAN_16, seed_user["account"].id),
            }
            assert _figure(_row_on(payoff, _JAN_30).id, seed_user) == Decimal("775.00")
            redrawn = _page(auth_client, card)
            assert "needs at least" not in redrawn
            assert (
                '<span class="font-mono">$25.00</span> of the\n'
                '        <span class="font-mono">$800.00</span> statement is paid by Jan 27,'
            ) in redrawn

            _press(auth_client, card, page, "minimum")

            assert _flashes(auth_client) == [
                "What is left to pay of the statement due Jan 27, 2026 has changed "
                "since the page showed it, so nothing was planned. Look at the "
                "figures again and choose.",
            ]
            assert set(_planned(card)) == {_NAME}
