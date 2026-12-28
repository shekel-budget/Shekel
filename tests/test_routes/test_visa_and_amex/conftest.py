"""The two cards of ``test_due_date_repeat_read_pass``'s calendar, a Visa due on the 27th and
an Amex due on the 10th, and $200.00 that goes to the Visa on each due date.
"""

from datetime import date

import pytest

from app.extensions import db
from tests.test_routes._not_in_the_balance import says_it_is_not_in
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_services.test_due_date_repeat_read_pass import _card

from ._helpers import _another, _paying

_JAN_3 = date(2026, 1, 3)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)


@pytest.fixture(name="visa")
def _visa(request, auth_client, seed_user):
    """The card due on the 27th, added on Jan 3.

    *seed_periods* is asked for only so the paychecks exist.
    """
    request.getfixturevalue("seed_periods")
    with _later(auth_client, _JAN_3):
        card = _card(seed_user)
        db.session.commit()
    return card


@pytest.fixture(name="amex")
def _amex(request, auth_client, seed_user):
    """A second card, due on the 10th.

    *visa* is asked for only so the paychecks exist first.
    """
    request.getfixturevalue("visa")
    return _another(auth_client, seed_user, "Amex", 10)


@pytest.fixture(name="payment")
def _the_payment(auth_client, seed_user, visa):
    """The payment into the Visa, January's paid on Jan 28."""
    template = _paying(auth_client, seed_user, visa)
    with _later(auth_client, _JAN_28):
        says_it_is_not_in(auth_client, _row_of(template, _JAN_27))
        _pay(auth_client, _row_of(template, _JAN_27))
    return template
