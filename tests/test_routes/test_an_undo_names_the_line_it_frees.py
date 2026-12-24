"""step#6229: Undo takes the payment away, and its question names the bank line it frees.

An undo removes a row's payment, or both of a transfer's, so a bank line
matched to it waits to be matched again.  The rule every such press keeps
(ruling **R-CC127**) holds here: the button's question names the line, the
button posts it back, and a press whose page named another is refused with
the page redrawn and nothing written.  A paid item's page set it back through
its Status box, and a caption under that box named the line, until task#6502
gave it the button (ruling#6495).

What each press posts is read off the button (``_undo_button``), never
hand-picked.  What the service does with it is
``test_cc5_4a3_movement_removal``'s; a row on a card's is
``test_undo_payment_on_the_card``'s, and what the button says on each kind of
item ``test_the_paid_page_by_kind``'s.
"""

from __future__ import annotations

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._test_helpers import side_records_by_key
from tests.test_routes._undo_button import undo_button
from tests.test_routes.test_cc5_4a3_captions import (
    _claimed,
    _hotel,
    _matched_transfer,
    _popover,
    _settle,
    _transfer_popover,
)
from tests.test_routes.test_cc5_4a5_popover_presses import _committed, _redrawn
# Pylint: ``shekel-private-module-import`` -- the one way a test stages a
# plain bill as the statement-match suites do; ``test_cc5_4a3_captions``'s.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import a_transaction


def _projected():
    """The status id the popover's Status box posts for Projected."""
    return ref_cache.status_id(StatusEnum.PROJECTED)


def _frees(*lines):
    """What the question ends on: *lines* by day and figure, as the page prints them."""
    named = " and ".join(
        f"{line.posted_on.month}/{line.posted_on.day} ${abs(line.amount)}" for line in lines
    )
    return (
        f"The bank's {named} line{'s' if len(lines) > 1 else ''} will be unexplained "
        "again on your statement screen."
    )


class TestABill:
    """A $120.00 Hotel paid on Checking."""

    def test_the_line_is_named_and_the_press_frees_it(self, app, auth_client, seed_user):
        """Matched to its HOTEL -$120.00 line: named, posted, undone; the line is free again."""
        with app.app_context():
            hotel, line = _hotel(seed_user)
            button = undo_button(_popover(auth_client, hotel.id))
            assert button.question.endswith(f" {_frees(line)}")
            assert button.values["shown_lines"] == str(line.id)

            response = button.press(auth_client)

            assert response.status_code == 200
            assert response.headers["HX-Trigger"] == "gridRefresh"
            _committed()
            row = db.session.get(Transaction, hotel.id)
            assert (row.status_id, row.settled_on) == (_projected(), None)
            assert row.entries == []
            assert db.session.query(StatementMatch).count() == 0
            assert not _claimed(seed_user, line)

    def test_an_unmatched_payment_names_nothing_and_the_press_undoes_it(
        self, app, auth_client, seed_user,
    ):
        """No match: no line in the question, none posted, and the payment goes."""
        with app.app_context():
            hotel = a_transaction(seed_user, name="Hotel", amount="120.00")
            db.session.commit()
            _settle(seed_user, hotel)
            button = undo_button(_popover(auth_client, hotel.id))
            assert "The bank's" not in button.question
            assert button.values["shown_lines"] == ""

            assert button.press(auth_client).status_code == 200

            _committed()
            row = db.session.get(Transaction, hotel.id)
            assert row.status_id == _projected()
            assert row.entries == []

    def test_a_press_naming_no_line_is_redrawn_and_the_second_goes_ahead(
        self, app, auth_client, seed_user,
    ):
        """No line posted: refused, nothing written; then the redrawn page's own button."""
        with app.app_context():
            hotel, line = _hotel(seed_user)
            button = undo_button(_popover(auth_client, hotel.id))
            button.values["shown_lines"] = ""

            redrawn = _redrawn(button.press(auth_client), f"txn-full-edit-{hotel.id}")

            _committed()
            row = db.session.get(Transaction, hotel.id)
            assert row.status.is_settled
            assert len(row.covering_movements) == 1
            assert _claimed(seed_user, line)
            button = undo_button(redrawn)
            assert button.values["shown_lines"] == str(line.id)

            assert button.press(auth_client).status_code == 200

            _committed()
            assert db.session.get(Transaction, hotel.id).entries == []
            assert not _claimed(seed_user, line)


class TestATransfer:
    """A $500.00 Checking -> Savings transfer marked Paid."""

    @pytest.mark.parametrize("legs", [("checking",), ("savings",), ("checking", "savings")])
    def test_the_lines_are_named_and_the_press_frees_them(
        self, app, auth_client, seed_user, legs,
    ):
        """One side matched, the other, or both: each named line is freed, both records go."""
        with app.app_context():
            xfer, lines = _matched_transfer(seed_user, legs=legs)
            button = undo_button(_transfer_popover(auth_client, xfer.id))
            assert button.question.endswith(f" {_frees(*lines)}")
            assert set(button.values["shown_lines"].split(",")) == {
                str(line.id) for line in lines
            }

            response = button.press(auth_client)

            assert response.status_code == 200
            _committed()
            xfer = db.session.get(Transfer, xfer.id)
            assert xfer.status_id == _projected()
            assert (xfer.settled_figure, xfer.settled_figure_source_id) == (None, None)
            assert side_records_by_key(xfer) == {}
            assert db.session.query(StatementMatch).count() == 0

    def test_a_press_naming_no_line_is_refused_and_writes_nothing(
        self, app, auth_client, seed_user,
    ):
        """No line posted for the matched checking side: redrawn, the payment standing."""
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user)
            button = undo_button(_transfer_popover(auth_client, xfer.id))
            button.values["shown_lines"] = ""

            redrawn = _redrawn(button.press(auth_client), f"xfer-full-edit-{xfer.id}")

            _committed()
            xfer = db.session.get(Transfer, xfer.id)
            assert xfer.status.is_settled
            assert len(side_records_by_key(xfer)) == 2
            assert _claimed(seed_user, line)

            assert undo_button(redrawn).press(auth_client).status_code == 200
            _committed()
            assert side_records_by_key(db.session.get(Transfer, xfer.id)) == {}
