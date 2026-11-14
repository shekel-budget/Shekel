"""
Shekel Budget App -- a statement due on a day whose balance is already stated

Plan step **credit_card:CC-6**, its task plan#4185: a payment dated by the
card's last true-up is inside that figure (ruling **plan#2963**), so one
planned for a statement due on the day of a true-up would pay none of it:
checking would send it while the card went on owing what was stated, and its
next payment would pay that again.  So the page draws a sentence in place of
the form, and the door refuses a page drawn before the true-up.

The card and the calendar are :mod:`tests.test_routes.test_card_statement_payment`'s:
$800 on the Visa Jan 3, on the statement closing Jan 5 and due Jan 27, payoff
rows each payday from Checking, Jan 16's cancelled.  **Today is held at Jan
27**, the due date itself.
"""

from datetime import date

import pytest
from markupsafe import escape

from tests._test_helpers import freeze_today
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_card_statement_payment import (
    _DOOR,
    _flashes,
    _page,
    _planned,
    _press,
    _unpaid,
)
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up

_JAN_27 = date(2026, 1, 27)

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
            assert _DOOR not in page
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
            assert dict(form_fields(page, _DOOR))["shown_statement"] == "800.00"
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
