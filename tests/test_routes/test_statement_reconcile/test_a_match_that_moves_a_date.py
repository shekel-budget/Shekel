"""What the owner sees on the Reconcile page before a match moves a purchase's date.

finding#4861, built by step#4856.  The sentences are the service's and are graded in
``test_statement_match/test_a_match_that_moves_a_date.py``; what is graded here is that each
one is ON THE PAGE where the press is: beside the card's one-click OK, on the row the owner
ticks, and on the bulk control.
"""

import re
from datetime import timedelta

import pytest

from app.extensions import db
from tests._events import event
from tests._ledger_rows import a_purchase, a_transaction
from tests._statement_forms import card_markup
from tests._statement_rows import a_bank_line, an_import
from tests.test_routes._reconcile_page import match_url, opened_page, reconcile_page


def _text(markup):
    """Return *markup* as the words a reader sees, single-spaced."""
    return " ".join(re.sub(r"<[^>]+>", " ", markup).split())


@pytest.fixture(name="bank_day")
def _bank_day(seed_user):
    """The day the bank posted the line, inside the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=6)


@pytest.fixture(name="envelope")
def _envelope(seed_user):
    """The envelope every purchase here is in."""
    return a_transaction(
        seed_user, name="Groceries", amount="100.00", is_envelope=True,
    )


@pytest.fixture(name="line")
def _line(seed_user, bank_day):
    """One `$25.00` charge."""
    return a_bank_line(
        seed_user, an_import(seed_user), amount="-25.00", posted_on=bank_day,
    )


class TestTheCardSaysItBesideTheOneClickOK:
    """The summary, which is all an owner reads before pressing OK."""

    def test_the_summary_says_from_which_day_to_which(
        self, auth_client, seed_user, bank_day, envelope, line,
    ):
        """A purchase typed three days after the bank posted its charge."""
        typed = bank_day + timedelta(days=3)
        a_purchase(seed_user, envelope, amount="25.00", purchased_on=typed)
        db.session.commit()

        page = reconcile_page(auth_client, seed_user)

        summary = card_markup(page, line.id).split("</summary>")[0]
        assert f"moving its purchase date from {typed} to {bank_day}" in (
            _text(summary)
        )
        assert "data-rec-one-click" in summary, (
            "the card offers no one-click OK, so nothing here is being warned"
        )

    def test_the_bulk_control_says_it_changes_the_date(
        self, auth_client, seed_user, bank_day, envelope, line,
    ):
        """The caption, on the control whose class the card carries."""
        a_purchase(
            seed_user, envelope, amount="25.00",
            purchased_on=bank_day + timedelta(days=3),
        )
        db.session.commit()

        page = reconcile_page(auth_client, seed_user)

        assert 'data-sweep-class="redate"' in card_markup(page, line.id)
        assert 'data-rec-sweep="redate"' in page
        assert (
            "OK all 1 line(s) that change the date you recorded for a purchase"
        ) in _text(page)


class TestEachRowSaysIt:
    """The MATCH pane, on both of the ways it reaches the owner."""

    @pytest.fixture(name="staged")
    def _staged(self, seed_user, bank_day, envelope, line):
        """Two purchases no tier proposes: one the bank contradicts, one not.

        Neither is `$25.00`, so both are rows the owner would tick by hand.
        """
        late = a_purchase(
            seed_user, envelope, amount="31.07", description="Food Lion",
            purchased_on=bank_day + timedelta(days=2),
        )
        early = a_purchase(
            seed_user, envelope, amount="12.40", description="Aldi",
            purchased_on=bank_day - timedelta(days=2),
        )
        db.session.commit()
        return late, early, line

    @staticmethod
    def _row(pane, line, purchase):
        """Return the words one row's label prints."""
        found = re.search(
            rf'id="row-{line.id}-purchase-{purchase.ref}"(.*?)</label>',
            pane, re.S,
        )
        assert found is not None, f"the pane lists no row for {purchase!r}"
        return _text("<input " + found.group(1))

    @pytest.mark.parametrize("surface", ["fragment", "page"])
    def test_a_row_the_owner_has_not_ticked_says_what_a_match_would_move(
        self, auth_client, seed_user, bank_day, staged, surface,
    ):
        """Said of the late one and never of the early one."""
        late, early, line = staged
        if surface == "fragment":
            pane = auth_client.post(
                match_url(seed_user["account"].id, line.id),
                data={"csrf_token": "x"},
            ).get_data(as_text=True)
        else:
            pane = card_markup(
                opened_page(auth_client, seed_user, line.id), line.id,
            )

        typed = event(late.ref).happened_on
        assert (
            "a match moves its purchase date from "
            f"{typed:%m/%d} to {bank_day:%m/%d}"
        ) in self._row(pane, line, late)
        assert "purchase date" not in self._row(pane, line, early)
