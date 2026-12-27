"""A card's payoff sent early, from typing the card's balance to what Checking is left with.

One owner's days, each step through the page he takes it on (step#7183).  The parts have tests of
their own; this says that they meet.

**The example.**  Checking holds $1,000.00.  $200.00 was owed on the card on Jan 17, and $400.00
and $250.00 were bought since: $850.00.  He sends $600.00 of it on Jan 27 without marking Jan 30's
automatic payment Paid, and types the $250.00 the card's website shows on Jan 28.  By hand
Checking ends at 1,000 - 600 - 250 = $150.00 once Feb 13's payment has paid the rest.  Had a
refund brought the card down, nothing was sent, and it ends at 1,000 - 250 = $750.00.
"""

import re
from datetime import date

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from tests._grid_reads import grid_page
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import (
    _answered,
    _window,
)
from tests.test_routes.test_grid._helpers import _row_figures
from tests.test_routes.test_grid.test_a_payment_that_may_be_sent_is_noted import _lines
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_routes.test_one_window_after_a_cards_balance import (  # pylint: disable=unused-import
    _bought,
    _choice,
    _client,
    _on_jan_28,
    _says_yes,
    _the_card,
    _the_payoff_sent,
)
from tests.test_routes.test_the_cards_page_asks_about_a_payment import _box, _page, _saved
from tests.test_services.test_statement_match._builders import a_bank_line, an_import

from .test_a_match_asks_about_a_payment import _Reconcile

_JAN_21 = date(2026, 1, 21)
_JAN_28 = date(2026, 1, 28)


def _ends_at(client):
    """What the grid projects Checking to end Feb 13's paycheck with, once the card is paid off.

    It draws Jan 16's first, the one Jan 28 is in, and then Jan 30's.
    """
    return _row_figures(grid_page(client), "Projected End Balance")[2]


@pytest.mark.parametrize(("already_in", "ends"), [(True, "$150"), (False, "$750")])
def test_an_import_brings_it_up(  # pylint: disable=too-many-arguments
    client, seed_user, card, payment, *, already_in, ends,
):
    """He ticks nothing with the balance, and his card's bank file shows the purchases posted.

    Pylint: ``too-many-arguments`` (6/5) -- the example's fixtures, and the case.
    """
    # He types $250.00, leaves the window's list alone, and saves.  Not ticked, the $650.00 bought
    # is owed on top of it (ruling#5060): 1,000 - (250 + 650) = $100.00.
    assert _answered(client, _window(client, card, "250.00")).status_code == 200
    assert (_ends_at(client), _lines(client)) == ("$100", [])

    # The card's file is imported, and he matches its two charges on the Reconcile page.
    file = an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX)
    lines = [
        a_bank_line(seed_user, file, amount=amount, posted_on=day, description="MARKET")
        for amount, day in (("-400.00", _JAN_21), ("-250.00", _JAN_28))
    ]
    db.session.commit()
    page = _Reconcile(client, card)
    for line, amount in zip(lines, ("-400.00", "-250.00"), strict=True):
        page.picks(line, amount)
    assert "2 applied" in page.applies(*lines)

    # The $650.00 is in the $250.00, so 1,000 - 250 = $750.00, too high by the $600.00 sent.  The
    # grid says so, and the card's page asks.
    assert _ends_at(client) == "$750"
    [(note, page_that_asks)] = _lines(client)
    assert note == "$600.00 may already be sent to Visa"
    box = _box(client.get(page_that_asks).get_data(as_text=True))
    assert re.search(r'name="payment_amount-[^"]*"[^>]*value="600.00"', box)

    said = _says_yes(box, payment) if already_in else _choice(box, payment, "out")
    assert _saved(client, box, **said).status_code == 204

    assert (_ends_at(client), _lines(client)) == (ends, [])
    assert _box(_page(client, card)) is None
