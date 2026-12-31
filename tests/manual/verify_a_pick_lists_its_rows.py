"""Pick an envelope or an account on a bank line's card, in a real browser, and see MATCH follow.

step#5198 (ruling#7804).  MATCH opens with the rows the card is asking about, and those turn on
what is picked: the envelope under ADD and the account under TRANSFER.  The pane is fetched once,
when its tab is first shown, so a pick made after that has to have it drawn again, with what was
ticked still ticked.  Only a browser shows that the pick is heard from another tab and that one
answer does not undo the other.
``tests/test_routes/test_statement_reconcile/test_a_row_planned_for_another_paycheck.py`` holds
which rows each answer lists.

The browser talks to the app in-process (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_pick_lists_its_rows.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from tests._ledger_rows import a_purchase, a_transaction
from tests._made_transfers import a_card
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import a_later_period, create_transfer
from tests.manual._app_window import COMPUTER, AppWindow, chromium

#: A phone upright, the narrowest the app is drawn for.
PHONE = {"width": 360, "height": 740}

_WATER, _SHOP = "Water", "Groceries: weekly shop"
_PAYMENT = "Transfer to Everyday Card (transfer leg)"


class Card(AppWindow):
    """The one bank line's card on the Bank page."""

    def tab(self, verb: str) -> None:
        """Press one of the card's four tabs."""
        self.page.locator(f'.rec-verb-tab[data-verb="{verb}"]').click()
        self.settle()

    def picks(self, control: str, words: str) -> None:
        """Pick the option of *control* that says *words*, on the tab that is open."""
        select = self.page.locator(f'.rec-card select[name^="{control}-"]')
        select.select_option(
            select.locator("option", has_text=words).first.get_attribute("value"),
        )
        self.settle()

    def ticks(self, row: str) -> None:
        """Tick the MATCH row called *row*, and wait for its answer."""
        self.page.locator(".rec-row-pick", has_text=row).locator("input").first.click()
        self.settle()

    def listed(self) -> dict[str, bool]:
        """Each row the MATCH pane lists, and whether it is ticked."""
        return {
            row.locator(".rec-row-name").inner_text():
                row.locator("input").first.is_checked()
            for row in self.page.locator(".rec-row-pick").all()
        }


@pytest.fixture(name="card", params=[COMPUTER, PHONE], ids=["computer", "phone"])
def _card(request, auth_client, seed_user) -> Iterator[Card]:
    """$500.00 left Checking the day before payday, and $450.00 is planned to the card on it.

    A $80.00 water bill is planned in the line's own paycheck, and $50.00 is written down in
    Groceries for payday itself, under no store's name.
    """
    checking, later = seed_user["account"], a_later_period(seed_user)
    payday = later.start_date
    create_transfer(
        seed_user, checking, a_card(seed_user), later, amount=Decimal("450.00"), due_date=payday,
    )
    a_transaction(seed_user, name=_WATER, amount="80.00")
    groceries = a_transaction(seed_user, name="Groceries", amount="500.00", is_envelope=True)
    a_purchase(
        seed_user, groceries, amount="50.00", description="weekly shop", purchased_on=payday,
    )
    a_bank_line(
        seed_user, an_import(seed_user), amount="-500.00", posted_on=payday - timedelta(days=1),
        description="ONLINE PAYMENT",
    )
    db.session.commit()
    with chromium() as browser:
        card = Card(browser.new_context(viewport=request.param).new_page(), auth_client)
        card.visit(f"/accounts/{checking.id}/statements/reconcile")
        card.page.locator(".rec-card summary").first.click()
        card.tab("match")
        assert card.listed() == {_WATER: False}
        yield card


def test_the_account_picked_under_transfer_is_followed(card):
    """The payment planned to the card joins the list, and the ticked bill stays ticked."""
    card.ticks(_WATER)
    card.tab("transfer")
    card.sent.clear()

    card.picks("other_account", "Everyday Card")

    assert sorted(path.rsplit("/", 1)[1] for path in card.sent) == ["match", "transfer"]
    assert "(planned in the 01/19 - 02/01 paycheck)" in card.page.locator(
        "[id^=transfer-question-]",
    ).inner_text()
    card.tab("match")
    assert card.listed() == {_WATER: True, _PAYMENT: False}


def test_the_envelope_picked_under_add_is_followed_and_taken_back(card):
    """Its purchase joins the list, and leaves it when no envelope is picked."""
    card.tab("add")
    card.picks("destination", "Groceries")
    card.tab("match")
    assert card.listed() == {_WATER: False, _SHOP: False}

    card.tab("add")
    card.picks("destination", "choose where this goes")
    card.tab("match")
    assert card.listed() == {_WATER: False}


def test_a_pick_on_a_card_whose_match_was_never_opened_asks_for_no_list(card):
    """The list is fetched when its tab is first shown, with the pick already made."""
    card.page.reload()
    card.settle()
    card.page.locator(".rec-card summary").first.click()
    card.tab("transfer")
    card.sent.clear()

    card.picks("other_account", "Everyday Card")

    assert [path.rsplit("/", 1)[1] for path in card.sent] == ["transfer"]
    card.tab("match")
    assert card.listed() == {_WATER: False, _PAYMENT: False}
