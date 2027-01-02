"""
Shekel Budget App -- a card's screens say so where its day goes by the bank's file

Step#7917, ruling#7986.  A balance typed for a card stands until one file shows that whole day;
then the day goes by the file (``tests/test_services/test_balance_at/
test_a_day_the_cards_bank_has_closed.py``).  Each screen that shows the balance he typed says so:

* Balance history keeps what he typed, and shows the file's under it (:class:`TestTheHistory`);
* the Outstanding difference box goes, and comes back with the next balance typed
  (:class:`TestTheOutstandingDifference`);
* the balance form says so before he saves, and the save says it too (:class:`TestTheForm`);
* the card's own budget grid starts from it (:func:`test_the_grid_starts_from_it`);
* the question about a payment nobody marked says both figures (:class:`TestTheQuestion`);
* the statements page says that a file can move a card (:func:`test_the_statements_page`).

**The one example**, unless a test says otherwise: $0.00 typed for Jan 20 at noon, a $30.00 bill
posted that evening, and the file of Jan 24 that shows it.  By the file the card owes $30.00.
**The control** is the file that ends on Jan 20, which has not shown the whole of it.
"""

import re

import pytest

from tests._card_files import answered, jan, visa_with_files
from tests._card_payments import one_off_payment, payday_payoff
from tests._held_clock import held_at
from tests._recurring_items import row_answering

from .test_a_cards_balance_asks_before_it_is_saved import (
    _compared,
    _editor,
    _enter,
    _says,
)

_STARTS = "Your bank file already shows the whole of Jan 20, so Shekel will go by the file"
_FOOTER = "Where a balance is also shown by your bank file"


@pytest.fixture(name="today", autouse=True)
def _today():
    """Today is Jan 28, from before the client signs in."""
    with held_at(jan(28)):
        yield


@pytest.fixture(name="client")
def _client(request):
    """The signed-in client."""
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="visa")
def _visa(seed_user, seed_periods):
    """A Visa owing nothing, its books open before every day here."""
    return visa_with_files(seed_user, seed_periods)


def _page(client, path):
    """What *path* reads as, tags gone."""
    return _says(_html(client, path))


def _html(client, path):
    """*path*, whole."""
    response = client.get(path)
    assert response.status_code == 200
    return response.get_data(as_text=True)


class TestTheHistory:
    """Each row keeps the balance typed; one the file has closed shows the file's under it."""

    def test_the_row_shows_both(self, client, visa):
        """$0.00 typed and $30.00 by the file, which the records come to: no correction."""
        visa.types_0_and_30_posts_that_evening()

        for page in ("balance-history", "card"):
            said = _page(client, f"/accounts/{visa.card.id}/{page}")
            assert (
                "$0.00 owed by your bank file $30.00 owed $30.00 owed $0.00" in said
            ), page
            assert _FOOTER in said, page

    def test_a_day_not_shown_whole_shows_his_alone(self, client, visa):
        """The records' $30.00 less the $0.00 typed: a correction of $30.00 less owed."""
        visa.types_0_and_30_posts_that_evening(through=jan(20))

        said = _page(client, f"/accounts/{visa.card.id}/balance-history")

        assert "$0.00 owed $30.00 owed -$30.00" in said
        assert "by your bank file" not in said


class TestTheOutstandingDifference:
    """The box asks about the last balance typed until the file answers it (ruling#7986)."""

    def _asks(self, client, visa):
        """Whether the card's page and the box's own fragment draw it, which agree."""
        drawn = {
            "Outstanding difference" in _page(client, f"/accounts/{visa.card.id}/{page}")
            for page in ("outstanding-difference", "card")
        }
        assert len(drawn) == 1
        return drawn.pop()

    def test_it_goes_and_the_next_balance_brings_it_back(self, client, visa):
        """Gone for Jan 20, and there again for a balance typed for Jan 27, after the file."""
        visa.types_0_and_30_posts_that_evening()
        assert not self._asks(client, visa)

        visa.types("35.00", jan(27))

        assert self._asks(client, visa)

    def test_a_day_not_shown_whole_keeps_it(self, client, visa):
        """The file of Jan 20 may lack what posted that night, so the box still asks."""
        visa.types_0_and_30_posts_that_evening(through=jan(20))

        assert self._asks(client, visa)


class TestTheForm:
    """A balance typed for a day the file shows whole: the form says so, and so does the save."""

    def test_it_says_so_before_he_saves(self, client, visa):
        """$10.00 typed for Jan 20, which no line of the day explains, once Jan 26 is shown.

        Five days past it a payment sent by then would have posted, so the file's $30.00
        stands, and the records come to that.
        """
        visa.types_0_and_30_posts_that_evening(through=jan(26))

        said = _compared(
            client, _editor(client, visa.card),
            anchor_balance="10.00", observed_on="2026-01-20",
        )

        assert (
            "Your records $30.00 You entered $10.00 By your bank file $30.00 Difference $0.00 "
            "as of Jan 20, 2026 · your records agree with the file"
        ) in said
        assert f"{_STARTS} and not by what you enter." in said

    def test_a_figure_the_file_does_not_explain_stands(self, client, visa):
        """$35.00 typed for Jan 20, which no line of the day explains, with Jan 24 the last shown.

        It may hold a payment still to post, so it is what the day goes by.
        """
        visa.types_0_and_30_posts_that_evening()

        said = _compared(
            client, _editor(client, visa.card),
            anchor_balance="35.00", observed_on="2026-01-20",
        )

        assert "You entered $35.00 Difference $5.00" in said
        assert "bank file" not in said

    def test_it_says_so_beside_a_question(self, client, seed_user, seed_periods, visa):
        """A $50.00 payment of Jan 16 nobody marked is asked about, and moves no figure here."""
        visa.types_0_and_30_posts_that_evening()
        one_off_payment(seed_user, visa.card, seed_periods[1], "50.00", jan(16))

        said = _compared(
            client, _editor(client, visa.card),
            anchor_balance="0.00", observed_on="2026-01-20",
        )

        assert "Save asks whether 1 unpaid payment is already in this balance." in said
        assert f"{_STARTS}, $30.00, and not by what you enter." in said

    def test_the_save_says_so(self, client, visa):
        """Enter pressed before the form has compared anything: the message says it."""
        visa.types_0_and_30_posts_that_evening(through=jan(26))

        response = _enter(client, visa.card, "10.00", jan(20))

        assert response.status_code == 200
        said = _says(response.get_data(as_text=True))
        assert "$10.00 owed as of Jan 20, 2026" in said
        assert (
            "Your bank file shows that whole day, so Shekel goes by it: $30.00 owed ."
        ) in said
        assert visa.owed(jan(20), jan(28)) == ["30.00", "30.00"]

    def test_a_save_for_a_later_day_says_nothing_of_it(self, client, visa):
        """Jan 27 is past the file's last day."""
        visa.types_0_and_30_posts_that_evening()

        response = _enter(client, visa.card, "35.00", jan(27))

        assert response.status_code == 200
        assert "bank file" not in response.get_data(as_text=True)
        assert visa.owed(jan(28)) == ["35.00"]


@pytest.mark.parametrize("through, starts_from", [
    (jan(24), "-$30"), (jan(20), "$0"),
], ids=["shown_whole", "not_yet"])
def test_the_grid_starts_from_it(client, visa, through, starts_from):
    """The balance in the header of the card's own grid, and as Cancel puts it back.

    The grid draws a debt below zero.
    """
    visa.types_0_and_30_posts_that_evening(through=through)

    for page in (
        f"/grid?account_id={visa.card.id}", f"/accounts/{visa.card.id}/anchor-display",
    ):
        [drawn] = re.findall(
            r'<div id="anchor-display".*?</div>', _html(client, page), re.DOTALL,
        )
        assert _says(drawn).startswith(starts_from), page


class TestTheQuestion:
    """$800.00 owed, $200.00 sent and its line skipped, $600.00 typed, and $30.00 that evening.

    The records come to ``800 + 30 = $830.00`` and the file to ``800 - 200 + 30 = $630.00``:
    $200.00 lower.  *By the $600.00 alone it would be $230.00*, which is no payment he sent.
    """

    _SAID = (
        "You typed $600.00 owed for Jan 17 . By your bank file, which shows that whole day, it "
        "is $630.00 owed . That is $200.00 less than your records come to"
    )

    @pytest.fixture(name="payment")
    def _payment(self, seed_user, visa):
        """Jan 16's payoff, which nobody marked Paid."""
        visa.charged("800.00")
        payment = row_answering(payday_payoff(seed_user, visa.card), jan(16))
        bill = visa.bill("30.00", jan(17))
        visa.types("600.00", jan(17))
        sent, late = visa.file(
            "630.00", (jan(10), "200.00"), (jan(17), "-30.00"), through=jan(21),
        )
        visa.skips(sent)
        answered(late, bill)
        return payment

    @pytest.mark.usefixtures("payment")
    def test_on_the_cards_page(self, client, visa):
        """The band's question."""
        assert self._SAID in _page(client, f"/accounts/{visa.card.id}/card")

    def test_in_the_payments_popup(self, client, payment):
        """The same words, from the one macro."""
        assert self._SAID in _page(
            client,
            f"/transfers/{payment.id}/full-edit?leg_account_id={payment.from_account_id}",
        )


def test_the_statements_page(client, seed_user, visa):
    """On a card a file can set a day he typed; on checking a file moves nothing."""
    moves = "Shekel may go by the file for that day, and the card's Balance history says so."
    nothing = "That part changes no balance."

    card = _page(client, f"/accounts/{visa.card.id}/statements")
    checking = _page(client, f"/accounts/{seed_user['account'].id}/statements")

    assert (moves in card, nothing in card) == (True, False)
    assert (moves in checking, nothing in checking) == (False, True)
