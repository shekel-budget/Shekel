"""A bank line whose day moves while its card is open: the warning stays until the card is
drawn again.

task#5055, **finding#4893**.  A match moves a purchase logged after its line posted to the day
the bank says the line was MADE, and releasing the match does not put the old day back, so the
accept door refuses a line whose day is not the one the card showed (ruling
**bank_import:R-BI14**).  The card carries that day as a hidden input.  Until this task the
MATCH pane carried a copy of it, stamped afresh each time the pane was priced, so the refusal
showed once: the owner's next tick posted the new day back, the sentence went, and the press
moved the purchase to a day the card was not showing (measured 2026-12-21).

A page drawn again is the other half (task#5106): its header prints the day recorded now, so the
pane drawn with it is priced on that day.  It was priced on the day the OLD page had shown, so a
press refused from a card opened by ``?open=`` came back with the new day in its header and, under
it, a pane still saying to reload the page.

**Capital One's card file is the source that can do it, and it has not been seen to.**  It
states the day outright and names each line, so a later download can state another day for a
line the app already holds; none of the 112 lines that more than one of the three real files
holds had moved (measured 2026-12-21).  So these cases move the day the way a real one would
move, by uploading a second file.

Each case is read off what the page rendered and posted back as a browser would, htmx's swap
included (:func:`_swapped`).
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatch
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service
from tests._test_helpers import create_account_of_type, typed
from tests.manual.reconcile_pages import PaneSpan
from tests.test_routes._statement_forms import reconcile_form_fields
from tests.test_routes.test_statements._helpers import _upload
from tests.test_services.test_statement_import import _ofx_builder as ofx
from tests.test_services.test_statement_match._builders import a_transaction

from ._helpers import _apply_action, _match_url, _open_url, _url

#: What the refusal opens with, on the pane and on the receipt alike.
_REFUSED = "reviewed against a different day"


def _pane(page, line_id):
    """Return the MATCH pane *page* holds for one card, as text.

    Args:
        page: The page as the owner has it.
        line_id: The bank line whose card the pane is for.

    Returns:
        The pane's markup, start tag to end tag.
    """
    start, end = PaneSpan(line_id, page).span
    return page[start:end]


def _swapped(page, line_id, pane):
    """Return *page* after htmx has put *pane* where its MATCH element was.

    ``hx-swap="outerHTML"``: the element goes whole, with every control inside it, so what the
    card submits next is what the page still holds outside it plus what the pane brought.

    Args:
        page: The page as the owner has it.
        line_id: The bank line whose card the pane is for.
        pane: The fragment the server answered with.

    Returns:
        The page as the owner now has it.
    """
    start, end = PaneSpan(line_id, page).span
    return page[:start] + pane + page[end:]


class TestTheDayMovesUnderAnOpenCard:
    """One $40.00 charge on the card, matched to the purchase logged for it two days late."""

    @pytest.fixture(name="card")
    def _card(self, db, seed_user):
        """The owner's one credit card, owing nothing."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("0.00"),
        )
        db.session.commit()
        return card

    @pytest.fixture(name="shown_on")
    def _shown_on(self, seed_user):
        """The day the first file says the charge was made."""
        return seed_user["bootstrap_period"].start_date + timedelta(days=5)

    @pytest.fixture(name="purchase")
    def _purchase(self, db, seed_user, card, shown_on):
        """The purchase, on the card in Checking's Groceries.

        Put there by the CC tick, the card's one door for a purchase under a row on another
        account: "Paid from" names the cash a purchase was paid with, never a card
        (ruling#3227), so a purchase cannot be paid from the card by naming it there
        (task#5405).  Dated two days after the charge posted, which the charge itself
        refutes: the one shape whose day a match moves.
        """
        groceries = a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        purchase = entry_service.create_entry(
            groceries.id, seed_user["user"].id,
            entry_service.EntryDetails(
                figure=typed(Decimal("40.00")),
                description="Corner Market",
                purchased_on=shown_on + timedelta(days=3),
                on_card=True,
                card_account_id=card.id,
            ),
        )
        db.session.commit()
        return purchase

    @staticmethod
    def _import(auth_client, card, shown_on, made):
        """Upload the card's file saying the charge was made on *made*.

        The same line id, posting day and amount each time, which is what makes a second file
        speak about the line the first one recorded.
        """
        posted = shown_on + timedelta(days=1)
        answered = _upload(
            auth_client, card.id,
            ofx.build(
                [ofx.line(
                    posted, "-40.00", "CORNER MARKET", made=made,
                    line_id="202600000001",
                )],
                start=shown_on - timedelta(days=4), end=posted,
                balance="-40.00", as_of=f"{posted:%Y%m%d}170000.000",
            ),
            source="capital_one_card_ofx", filename="card.ofx",
        )
        assert answered.status_code == 200

    @staticmethod
    def _repriced(auth_client, card, line, page):
        """Return *page* after the pane is asked for again with what it holds."""
        answered = auth_client.post(
            _match_url(card.id, line.id),
            data=MultiDict(reconcile_form_fields(page)),
        )
        assert answered.status_code == 200
        return _swapped(page, line.id, answered.get_data(as_text=True))

    @staticmethod
    def _drawn(auth_client, card, opened=None):
        """Return the card's Reconcile page, drawn from what is recorded now.

        With *opened*, the bank line whose MATCH pane the page draws itself."""
        answered = auth_client.get(
            _url(card.id) if opened is None else _open_url(card.id, opened.id),
        )
        assert answered.status_code == 200
        return answered.get_data(as_text=True)

    @staticmethod
    def _pressed(auth_client, card, line, page):
        """Return what Apply answers with the open card OK'd, pressed where *page* sends it."""
        action = _apply_action(page)
        assert action.split("?")[0] == _url(card.id)
        answered = auth_client.post(
            action,
            data=MultiDict(
                reconcile_form_fields(page) + [("ok", str(line.id))],
            ),
        )
        assert answered.status_code == 200
        return answered.get_data(as_text=True)

    def test_the_warning_STAYS_through_every_change_and_the_press_is_refused(
        self, auth_client, db, card, purchase, shown_on,
    ):
        """The day the header prints is the day the door is told, however often the pane is
        priced: nothing is recorded and the purchase keeps its own day."""
        restated = shown_on - timedelta(days=2)
        self._import(auth_client, card, shown_on, shown_on)
        line = db.session.query(BankStatementLine).one()
        page = self._drawn(auth_client, card)
        assert f"made {shown_on}" in page

        self._import(auth_client, card, shown_on, restated)
        db.session.expire_all()
        assert db.session.query(BankStatementLine).one().transaction_on == restated

        for change in range(1, 4):
            page = self._repriced(auth_client, card, line, page)
            assert f"made {shown_on}" in page
            assert (
                f"it was shown as {shown_on} and the bank now states {restated}"
            ) in page, f"the warning is gone at change {change}"

        assert _REFUSED in self._pressed(auth_client, card, line, page)
        db.session.expire_all()
        assert db.session.query(StatementMatch).count() == 0
        assert db.session.get(
            TransactionEntry, purchase.id,
        ).purchased_on == shown_on + timedelta(days=3)

    def test_the_card_drawn_AGAIN_shows_the_new_day_and_takes_the_match(
        self, auth_client, db, card, purchase, shown_on,
    ):
        """The way out the sentence names: once the header prints the bank's day, the same
        press records the match and moves the purchase to the day it printed."""
        restated = shown_on - timedelta(days=2)
        self._import(auth_client, card, shown_on, shown_on)
        line = db.session.query(BankStatementLine).one()
        self._import(auth_client, card, shown_on, restated)

        page = self._drawn(auth_client, card)
        assert f"made {restated}" in page
        page = self._repriced(auth_client, card, line, page)
        assert _REFUSED not in page

        assert _REFUSED not in self._pressed(auth_client, card, line, page)
        db.session.expire_all()
        assert db.session.query(StatementMatch).count() == 1
        assert db.session.get(
            TransactionEntry, purchase.id,
        ).purchased_on == restated

    def test_a_refused_press_draws_the_open_cards_pane_on_the_day_its_header_prints(
        self, auth_client, db, card, purchase, shown_on,
    ):
        """The receipt says why the press was refused; the card under it is drawn again whole,
        so its pane is about the day its header prints and the next press takes the match."""
        restated = shown_on - timedelta(days=2)
        self._import(auth_client, card, shown_on, shown_on)
        line = db.session.query(BankStatementLine).one()
        page = self._drawn(auth_client, card, opened=line)
        assert f"made {shown_on}" in page
        ticked = [
            field for field in reconcile_form_fields(page)
            if field[0] == f"rows-{line.id}"
        ]
        assert len(ticked) == 1, "the page does not hold the purchase ticked"

        self._import(auth_client, card, shown_on, restated)
        answer = self._pressed(auth_client, card, line, page)

        pane = _pane(answer, line.id)
        assert _REFUSED in answer.replace(pane, ""), "the receipt lost the refusal"
        assert f"made {restated}" in answer
        assert f"made {shown_on}" not in answer
        assert _REFUSED not in pane
        assert "There is nothing to accept" not in pane
        # The bank's -40.00 against the purchase's -40.00.
        assert "These add up. Nothing is left over." in pane
        assert [
            field for field in reconcile_form_fields(answer)
            if field[0] == f"rows-{line.id}"
        ] == ticked
        db.session.expire_all()
        assert db.session.query(StatementMatch).count() == 0
        assert db.session.get(
            TransactionEntry, purchase.id,
        ).purchased_on == shown_on + timedelta(days=3)

        assert _REFUSED not in _pane(
            self._repriced(auth_client, card, line, answer), line.id,
        )
        assert _REFUSED not in self._pressed(auth_client, card, line, answer)
        db.session.expire_all()
        assert db.session.query(StatementMatch).count() == 1
        assert db.session.get(
            TransactionEntry, purchase.id,
        ).purchased_on == restated
