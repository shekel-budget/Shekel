"""The Books vs bank page names a payment his typed balance had before the bank posted it.

Plan step **step#6768**, its task#6847, on screen: the example of
``tests/test_services/test_cash_walk/test_money_in_an_earlier_balance.py``, $200.00 sent to
the card and inside the $800.00 typed for Jan 17, posted Jan 18, read on Jan 22.
"""

import re
from datetime import date

import pytest

from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_cash_walk.test_money_in_an_earlier_balance import (
    a_card_owing_a_thousand,
    the_payment_in_its_balance,
)


@pytest.fixture(name="page")
def _the_page(request, seed_user, seed_periods):
    """A reader of the card's Books vs bank pages, on Jan 22, the example's payment made."""
    card = a_card_owing_a_thousand(seed_user, seed_periods)
    the_payment_in_its_balance(seed_user, seed_periods, card)
    with _held_at(date(2026, 1, 22)):
        client = request.getfixturevalue("auth_client")

        def read(path=""):
            """The words of the page at *path* below the card's Books vs bank."""
            response = client.get(f"/accounts/{card.id}/statements/agreement{path}")
            assert response.status_code == 200
            return " ".join(
                re.sub(r"<[^>]+>", " ", response.get_data(as_text=True)).split()
            )

        yield read


def test_both_days_say_so_and_none_disagrees(page):
    """Jan 17 had it in the balance typed, Jan 18's posting moves the balance no more."""
    said = page()

    assert "0 days that disagree" in said
    assert "$200.00 already in the balance you typed, posted by your bank later" in said
    assert "$200.00 of it in your balance since an earlier day" in said
    assert "$200.00 waiting to post" in said
    assert "not posted by your bank yet" not in said


def test_each_day_opened_names_the_other(page):
    """Jan 17 says the day the bank posted it, and Jan 18 the day he had it from."""
    assert (
        "(already in the balance you typed, posted by your bank 2026-01-18)"
        in page("/day?day=2026-01-17")
    )
    assert "(in your balance since 2026-01-17)" in page("/day?day=2026-01-18")
