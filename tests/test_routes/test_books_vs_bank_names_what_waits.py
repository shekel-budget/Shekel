"""The Books vs bank page and Reconcile's top line name a card's purchase waiting to post.

Plan step **credit_card:CC-6**, its task#5379 (**ruling#5371**, answer A), on screen: the
example of ``tests/test_services/test_books_vs_bank_names_what_waits.py``, a $55.00
purchase ticked CC on Jan 18 that the bank has not posted, read on Jan 22.  Each case reads
the words the owner sees, and the last that they are gone once the bank posts it and its
line is matched.
"""

from datetime import date

from app.extensions import db
from tests._books_and_bank import bank_line_on, charge_the_bank_has_not_shown
from tests._events import matched
from tests._statement_rows import seed_import
from tests._test_helpers import freeze_today
from tests._bank_page import BankPage

_JAN_18 = date(2026, 1, 18)
_JAN_22 = date(2026, 1, 22)
_JAN_23 = date(2026, 1, 23)
_JAN_28 = date(2026, 1, 28)


def _said(auth_client, path):
    """Return the page's words with every run of whitespace made one space."""
    response = auth_client.get(path)
    assert response.status_code == 200
    return " ".join(response.get_data(as_text=True).split())


class TestTheBooksVersusBankPage:
    """The total, the day and the gap each say what waits."""

    def test_it_names_the_purchase_waiting_and_no_day_disagrees(
        self, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """-$55.00 waiting in total, on Jan 18's row and in its gap; 0 days disagree."""
        freeze_today(monkeypatch, _JAN_22)
        card, _movement, _bill = charge_the_bank_has_not_shown("cc_tick", seed_user, seed_periods)

        said = _said(auth_client, f"/accounts/{card.id}/statements/agreement")

        assert (
            "-$55.00</div> <div class=\"text-muted small\">waiting to post: on the"
            " card in your books, not posted by your bank yet</div>"
        ) in said
        assert "-$55.00 waiting, not posted by your bank yet" in said
        assert "-$55.00 waiting to post" in said
        assert "less what is waiting to post" in said
        assert ">0</div> <div class=\"text-muted small\">days that disagree" in said

    def test_its_day_marks_the_purchase_waiting(
        self, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """Jan 18 opens, and lists the purchase as waiting rather than unexplained."""
        freeze_today(monkeypatch, _JAN_22)
        card, _movement, _bill = charge_the_bank_has_not_shown("cc_tick", seed_user, seed_periods)

        page = _said(auth_client, f"/accounts/{card.id}/statements/agreement")
        day = _said(
            auth_client,
            f"/accounts/{card.id}/statements/agreement/day?day={_JAN_18.isoformat()}",
        )

        assert f"day={_JAN_18.isoformat()}" in page
        assert "bi-hourglass-split" in day
        assert "Kroger <span class=\"text-muted\">(waiting, not posted by your bank yet)" in day

    def test_once_posted_and_matched_nothing_waits(
        self, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """The line posted Jan 23 and matched: no word of waiting is left on the page."""
        card, movement, _bill = charge_the_bank_has_not_shown("cc_tick", seed_user, seed_periods)
        seed_import(
            card, lines=[(_JAN_23, "-55.00")], period=(_JAN_22, _JAN_28),
            file_name="jan2.ofx",
        )
        db.session.commit()
        matched(bank_line_on(card, _JAN_23), movement)
        db.session.commit()
        freeze_today(monkeypatch, date(2026, 1, 24))

        said = _said(auth_client, f"/accounts/{card.id}/statements/agreement")

        assert "waiting" not in said


class TestTheReconcilePage:
    """Nothing apart but the -$55.00 waiting, and nothing left to answer."""

    def test_it_is_caught_up_and_names_what_waits(
        self, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """The bill's line matched: the purchase waiting is all that sets the two apart.

        The bank says $250.00 is owed on Jan 21, and his records 250 + 55 = $305.00.
        """
        card, _movement, bill = charge_the_bank_has_not_shown("cc_tick", seed_user, seed_periods)
        matched(bank_line_on(card, date(2026, 1, 17)), bill)
        db.session.commit()
        freeze_today(monkeypatch, _JAN_22)

        said = BankPage.opened(auth_client, card).named("bank-sums").text()

        assert said == (
            "All caught up Visa matches your bank, $250.00 owed on Jan 21, with $55.00 not"
            " posted there yet"
        )
