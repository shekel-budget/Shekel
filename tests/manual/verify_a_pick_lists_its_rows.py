"""Pick an account on a bank line, in a real browser, and see the list of his items follow.

step#5198 (ruling#7804).  *On my grid already* opens with the items the line is asked about, and
those turn on the account picked under *Transfer*.  The list is fetched once, when it is first
looked at, so a pick made after that has to have it drawn again, with what was ticked still ticked.
Only a browser shows that the pick is heard from the other form and that one answer does not undo
the other.
``tests/test_routes/test_the_reconcile_page/test_his_items_a_line_could_be.py`` holds which items
are listed.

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
from tests._ledger_rows import a_transaction
from tests._made_transfers import a_card
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import a_later_period, create_transfer
from tests.manual._app_window import COMPUTER, AppWindow, chromium

#: A phone upright, the narrowest the app is drawn for.
PHONE = {"width": 360, "height": 740}

_WATER = "Water"
_PAYMENT = "Transfer to Everyday Card (transfer leg)"


class Line(AppWindow):
    """The one bank line of the Reconcile page."""

    def opens(self, words: str) -> None:
        """Open what one of its answers folds away."""
        self.page.locator(".bank-line summary", has_text=words).click()
        self.settle()

    def picks_the_card(self) -> None:
        """Say the money went to the card, under *Transfer*."""
        account = self.page.locator('.bank-line select[name^="other_account-"]')
        account.select_option(label="Everyday Card")
        self.settle()

    def listed(self) -> dict[str, bool]:
        """Each item the list holds, and whether it is ticked."""
        return {
            item.locator(".bank-item-name").inner_text():
                item.locator("input").first.is_checked()
            for item in self.page.locator(".bank-item").all()
        }


@pytest.fixture(name="line", params=[COMPUTER, PHONE], ids=["computer", "phone"])
def _line(request, auth_client, seed_user) -> Iterator[Line]:
    """$500.00 left Checking the day before payday, and $450.00 is planned to the card on it.

    A $80.00 water bill is planned in the line's own paycheck.
    """
    checking, later = seed_user["account"], a_later_period(seed_user)
    payday = later.start_date
    create_transfer(
        seed_user, checking, a_card(seed_user), later, amount=Decimal("450.00"), due_date=payday,
    )
    a_transaction(seed_user, name=_WATER, amount="80.00")
    a_bank_line(
        seed_user, an_import(seed_user), amount="-500.00", posted_on=payday - timedelta(days=1),
        description="ONLINE PAYMENT",
    )
    db.session.commit()
    with chromium() as browser:
        line = Line(browser.new_context(viewport=request.param).new_page(), auth_client)
        line.visit(f"/accounts/{checking.id}/statements/reconcile")
        yield line


def test_the_account_picked_under_transfer_is_followed(line):
    """The payment planned to the card joins the list, and the ticked bill stays ticked."""
    line.opens("On my grid already")
    assert line.listed() == {_WATER: False}
    line.page.locator(".bank-item input").first.click()
    line.settle()
    line.opens("Transfer")
    line.sent.clear()

    line.picks_the_card()

    assert sorted(path.rsplit("/", 1)[1] for path in line.sent) == ["match", "transfer"]
    assert "planned in the 01/19 - 02/01 paycheck" in line.page.locator(
        "[id^=transfer-question-]",
    ).inner_text()
    line.opens("On my grid already")
    assert line.listed() == {_WATER: True, _PAYMENT: False}


def test_a_pick_on_a_line_whose_list_was_never_opened_asks_for_no_list(line):
    """The list is fetched when it is first looked at, with the pick already made."""
    line.opens("Transfer")
    line.sent.clear()

    line.picks_the_card()

    assert [path.rsplit("/", 1)[1] for path in line.sent] == ["transfer"]
    line.opens("On my grid already")
    assert line.listed() == {_WATER: False, _PAYMENT: False}
