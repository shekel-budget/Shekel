"""step#6229: Status set back to Projected takes the payment away; the page says what it frees.

An undo removes a row's payment, or both of a transfer's, so a bank line
matched to it waits to be matched again.  The rule every such press keeps
(ruling **R-CC127**) holds here: the popover names the line under Status, its
Save posts the line back, and a press whose page named another is refused with
the card redrawn and nothing written.  Until step#6229 a set-back kept the
payment and its match, so neither popover named anything there.

What each press posts is read off the rendered form, never hand-picked.  What
the service does with it is ``test_cc5_4a3_movement_removal``'s; Undo CC's own
button, on a row put on the card, is ``test_undo_cc_on_the_card``'s.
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
from tests.test_routes.test_cc5_4a3_captions import (
    _claimed,
    _form_fields,
    _frees,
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


def _undo_payload(html):
    """The Save the card emits with Status set to Projected and nothing else touched."""
    return _form_fields(html) | {"status_id": str(_projected())}


class TestABill:
    """A $120.00 Hotel paid on Checking."""

    def test_the_line_is_named_under_status_and_the_save_frees_it(
        self, app, auth_client, seed_user,
    ):
        """Matched to its HOTEL -$120.00 line: named, posted, undone; the line is free again."""
        with app.app_context():
            hotel, line = _hotel(seed_user)

            html = _popover(auth_client, hotel.id)

            assert f'id="undo-withdraws-{hotel.id}"' in html
            assert (
                "Setting Status to Projected takes this payment away and "
                f"{_frees(seed_user)}"
            ) in html
            payload = _undo_payload(html)
            assert payload["shown_lines"] == str(line.id)

            response = auth_client.patch(f"/transactions/{hotel.id}", data=payload)

            assert response.status_code == 200
            _committed()
            row = db.session.get(Transaction, hotel.id)
            assert (row.status_id, row.settled_on) == (_projected(), None)
            assert row.entries == []
            assert db.session.query(StatementMatch).count() == 0
            assert not _claimed(seed_user, line)

    def test_an_unmatched_payment_names_nothing_and_the_save_undoes_it(
        self, app, auth_client, seed_user,
    ):
        """No match: no caption, no line posted, and the payment goes."""
        with app.app_context():
            hotel = a_transaction(seed_user, name="Hotel", amount="120.00")
            db.session.commit()
            _settle(seed_user, hotel)

            html = _popover(auth_client, hotel.id)

            assert "undo-withdraws-" not in html
            payload = _undo_payload(html)
            assert payload["shown_lines"] == ""
            response = auth_client.patch(f"/transactions/{hotel.id}", data=payload)

            assert response.status_code == 200
            _committed()
            row = db.session.get(Transaction, hotel.id)
            assert row.status_id == _projected()
            assert row.entries == []

    def test_a_save_naming_no_line_is_redrawn_and_the_second_press_goes_ahead(
        self, app, auth_client, seed_user,
    ):
        """No line posted: refused, nothing written; then the redrawn card's own Save."""
        with app.app_context():
            hotel, line = _hotel(seed_user)
            payload = _undo_payload(_popover(auth_client, hotel.id)) | {"shown_lines": ""}

            redrawn = _redrawn(
                auth_client.patch(f"/transactions/{hotel.id}", data=payload),
                f"txn-full-edit-{hotel.id}",
            )

            _committed()
            row = db.session.get(Transaction, hotel.id)
            assert row.status.is_settled
            assert len(row.covering_movements) == 1
            assert _claimed(seed_user, line)
            assert f'id="undo-withdraws-{hotel.id}"' in redrawn

            response = auth_client.patch(
                f"/transactions/{hotel.id}", data=_undo_payload(redrawn),
            )

            assert response.status_code == 200
            _committed()
            assert db.session.get(Transaction, hotel.id).entries == []
            assert not _claimed(seed_user, line)


class TestATransfer:
    """A $500.00 Checking -> Savings transfer marked Paid."""

    @pytest.mark.parametrize("legs", [("checking",), ("savings",), ("checking", "savings")])
    def test_the_lines_are_named_under_status_and_the_save_frees_them(
        self, app, auth_client, seed_user, legs,
    ):
        """One side matched, the other, or both: each named line is freed, both records go."""
        with app.app_context():
            xfer, lines = _matched_transfer(seed_user, legs=legs)

            html = _transfer_popover(auth_client, xfer.id)

            caption = html[html.index(f'id="undo-withdraws-{xfer.id}"'):].split("</div>")[0]
            assert "Setting Status to Projected takes this payment away and" in caption
            for line in lines:
                assert line.description in caption
            payload = _undo_payload(html)
            assert set(payload["shown_lines"].split(",")) == {str(line.id) for line in lines}

            response = auth_client.patch(f"/transfers/instance/{xfer.id}", data=payload)

            assert response.status_code == 200
            _committed()
            xfer = db.session.get(Transfer, xfer.id)
            assert xfer.status_id == _projected()
            assert (xfer.settled_figure, xfer.settled_figure_source_id) == (None, None)
            assert side_records_by_key(xfer) == {}
            assert db.session.query(StatementMatch).count() == 0

    def test_a_save_naming_no_line_is_refused_and_writes_nothing(
        self, app, auth_client, seed_user,
    ):
        """No line posted for the matched checking side: redrawn, the payment standing."""
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user)
            payload = _undo_payload(_transfer_popover(auth_client, xfer.id)) | {
                "shown_lines": "",
            }

            _redrawn(
                auth_client.patch(f"/transfers/instance/{xfer.id}", data=payload),
                f"xfer-full-edit-{xfer.id}",
            )

            _committed()
            xfer = db.session.get(Transfer, xfer.id)
            assert xfer.status.is_settled
            assert len(side_records_by_key(xfer)) == 2
            assert _claimed(seed_user, line)
