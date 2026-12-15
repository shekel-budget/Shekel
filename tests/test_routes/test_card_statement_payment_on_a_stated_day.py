"""
Shekel Budget App -- a statement due today, its balance stated that day or not

Plan step **credit_card:CC-6**, its task plan#4185: a payment dated by the
card's last true-up is inside that figure (ruling **plan#2963**), so one
planned for a statement due on the day of a true-up would pay none of it:
checking would send it while the card went on owing what was stated, and its
next payment would pay that again.  So the page draws a sentence in place of
the form, and the door refuses a page drawn before the true-up.

With no true-up that day the form is drawn (task plan#4191, from plan#4119's
review, L2): a payment planned dated today lands tomorrow (ruling **R-G**), and
still pays the statement by its due date, which counts what is dated by it.

The card and the calendar are :mod:`tests.test_routes.test_card_statement_payment`'s:
$800 on the Visa Jan 3, on the statement closing Jan 5 and due Jan 27, payoff
rows each payday from Checking, Jan 16's cancelled.  **Today is held at Jan
27**, the due date itself.
"""

from datetime import date
from decimal import Decimal

import pytest
from markupsafe import escape

from tests._test_helpers import freeze_today
from tests.test_routes.test_a_terms_change_moves_the_payments import _figure, _row_on
from tests.test_routes.test_card_statement_payment import (
    _NAME,
    _door,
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

#: The door's refusal and the page's sentence, one constant
#: (``card_statement_payment.DUE_DATE_STATED``).
_STATED = (
    "The balance you entered for Jan 27, 2026 already counts any payment made "
    "that day, so a payment dated Jan 27, 2026 cannot be planned. After you "
    "pay, enter the card's new balance."
)


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock the doors and their passes read at Jan 27."""
    freeze_today(monkeypatch, _JAN_27)


class TestADueDateWhoseBalanceIsStated:
    """The warning stands, and no payment dated its due date can be planned."""

    def test_the_page_draws_the_sentence_in_place_of_the_form(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$800 owed stated today: still below the minimum, no form, the sentence.

        The payment asked of Jan 27 lands Jan 28 (ruling R-G) and reads the
        true-up, ``800.00`` owed, so the ``25.00`` minimum is still to pay.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            _true_up(card, "800.00", _JAN_27)

            page = _page(auth_client, card)

            assert "The statement closing Jan 5 needs at least" in page
            assert _door(card.id) not in page
            assert (
                f'id="card-statement-2026-01-27-stated">{escape(_STATED)}</p>'
            ) in page

    def test_a_page_drawn_before_the_true_up_is_refused(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The form drawn before $800 was stated today, pressed after: nothing planned.

        Drawn first, the statement offered ``25.00``, ``800.00`` and
        ``800.00``; the true-up then holds any payment dated today, so the door
        refuses in the page's own sentence, before it compares the figures.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            page = _page(auth_client, card)
            assert dict(_form(page, card.id))["shown_statement"] == "800.00"
            _true_up(card, "800.00", _JAN_27)

            resp = _press(auth_client, card, page, "statement")

            assert resp.status_code == 302
            assert _flashes(auth_client) == [_STATED]
            assert not _planned(card)

    def test_a_typed_amount_is_refused_too(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$100 typed on that page: refused the same way, as no amount can count."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            page = _page(auth_client, card)
            _true_up(card, "800.00", _JAN_27)

            _press(auth_client, card, page, "typed", "100.00")

            assert _flashes(auth_client) == [_STATED]
            assert not _planned(card)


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
