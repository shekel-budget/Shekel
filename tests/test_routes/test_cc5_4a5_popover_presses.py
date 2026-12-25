"""Plan step ``credit_card:CC-5-4a-5``: every popover press posts what its page named.

Ruling **R-CC127** (developer 2026-09-30), verbatim: *"Each warning also sends
back the bank lines it named, and the function compares them with what it
would undo. At 10:10 they differ, so nothing is saved and the popover reloads
with '...'; press again to go ahead ... A button with no warning sends
nothing, so it can undo a match only by naming its ruling in code, and a test
that submits exactly what the page shows fails if a warning is missing."*
Ruling **R-CC128** (developer 2026-10-04, "Redraw all"): *"The whole popover
redraws from what is true now ... Every box and warning comes from one moment,
so the second press is checked against a page that is current everywhere."*

What is graded here is what each press POSTS -- read off the rendered card,
never a hand-picked payload (the form's controls, a button's ``hx-vals``) --
and what the door does with it: the press goes ahead when its page named
exactly what it frees; a page out of date (a match undone in another tab, or
made after the card was drawn) is answered with the card redrawn and nothing
written, and the redrawn card's own press goes ahead; a request carrying no
field is a press that named nothing.  The row delete's dialog is graded in
``test_cc5_4a5_delete_dialog``, and Status set back to Projected in
``test_an_undo_names_the_line_it_frees``.  **Paid and Received name nothing**
(step#6229): an unpaid item holds no payment, so neither frees a line, and the
captions graded here until then (rulings **R-CC56**'s second, **R-CC129** and
**R-CC130**) went with the kept payment they named.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.statement_match import release_match
from tests._events import event_of, events_of, matches, payment_of
from tests.test_routes.test_cc5_4a3_captions import (
    _claimed,
    _form_fields,
    _hotel,
    _matched_transfer,
    _popover,
    _transfer_popover,
)
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are
# the one way a test reads the acts the statement screen lists; the convention
# ``test_statement_reconcile`` keeps.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import accepted_acts


def _vals(html, method, path):
    """What the button pressing *method* on *path* sends beside the request.

    Its ``hx-vals`` JSON, or ``{}`` for a button carrying none.
    """
    tag = re.search(
        rf'<button[^>]*hx-{method}="{re.escape(path)}"[^>]*>', html, re.S,
    )
    assert tag is not None, f"the card renders no {method} button for {path}"
    found = re.search(r"hx-vals='([^']*)'", tag.group(0))
    return json.loads(found.group(1)) if found else {}


def _delete_vals(html, txn_id):
    """What the card's Delete button sends: the lines and purchases its dialog named."""
    return _vals(html, "delete", f"/transactions/{txn_id}")


def dialog_delete_values(client, txn_id):
    """What the popover's Delete sends if pressed now: its dialog's ``hx-vals``.

    The bank lines and the purchases the dialog names as the card is drawn at
    this moment (rulings R-CC127 / R-CC131) -- for a test that deletes a row
    the way the card does, rather than with a hand-picked query.

    Args:
        client: A signed-in test client.
        txn_id: The row.

    Returns:
        The query the Delete button sends.
    """
    response = client.get(f"/transactions/{txn_id}/full-edit")
    assert response.status_code == 200
    return _delete_vals(response.get_data(as_text=True), txn_id)


def _undo_elsewhere(seed_user, line):
    """The statement screen's Undo of the one match on checking, *line*'s, in another tab."""
    assert _claimed(seed_user, line)
    (act,) = accepted_acts(seed_user)
    release_match(act.match_id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()


def _redrawn(response, card_id):
    """Assert *response* is ruling R-CC128's redraw of *card_id*; return its body."""
    assert response.status_code == 400
    assert response.headers["HX-Retarget"] == f"#{card_id}"
    assert response.headers["HX-Reswap"] == "outerHTML"
    assert response.headers["Shekel-Designed-Fragment"] == "1"
    html = response.get_data(as_text=True)
    assert f'id="{card_id}"' in html, "the body IS the card it replaces"
    assert "Nothing was saved: this page was out of date." in html
    assert "Here it is as it is now; press again to go ahead." in html
    return html


def _committed():
    """Commit, then forget every loaded row: what a later request would read.

    A refused press's rollback is graded by what a COMMIT after it writes, not
    by ``session.dirty`` (an error path's re-fetch autoflushes the staged
    change and empties ``dirty`` either way).
    """
    db.session.commit()
    db.session.expire_all()


class TestTheSaveIsCheckedAgainstWhatItsCardNamed:
    """The card's Save: the form's hidden ``shown_lines``."""

    def test_a_stale_zero_save_is_redrawn_and_the_second_press_goes_ahead(
        self, app, auth_client, seed_user,
    ):
        """R-CC128's own example: 0.00 typed at 10:00, the match undone at 10:05."""
        with app.app_context():
            txn, line = _hotel(seed_user)
            fields = _form_fields(_popover(auth_client, txn.id))
            assert fields["shown_lines"] == str(line.id)
            fields["settled_amount"] = "0.00"
            _undo_elsewhere(seed_user, line)

            response = auth_client.patch(f"/transactions/{txn.id}", data=fields)

            html = _redrawn(response, f"txn-full-edit-{txn.id}")
            assert "matched-to-" not in html, "nothing is matched now"
            _committed()
            row = db.session.get(Transaction, txn.id)
            assert payment_of(row).amount == Decimal("120.00"), "the $120.00 record stands"

            fresh = _form_fields(html)
            assert fresh["shown_lines"] == ""
            assert fresh["settled_amount"] == "120.00", "what you typed is gone"
            fresh["settled_amount"] = "0.00"
            again = auth_client.patch(f"/transactions/{txn.id}", data=fresh)

            assert again.status_code == 200
            _committed()
            assert payment_of(db.session.get(Transaction, txn.id)) is None

    def test_a_save_without_the_field_is_refused_on_the_cell(
        self, app, auth_client, seed_user,
    ):
        """No card posts this; a request that names nothing and would free a line is refused."""
        with app.app_context():
            txn, line = _hotel(seed_user)
            fields = _form_fields(_popover(auth_client, txn.id))
            del fields["shown_lines"]
            fields["settled_amount"] = "0.00"

            response = auth_client.patch(f"/transactions/{txn.id}", data=fields)

            assert response.status_code == 400
            assert "HX-Retarget" not in response.headers, (
                "a request no popover posted has no card to redraw"
            )
            assert "this page was out of date" in response.get_data(as_text=True)
            _committed()
            assert _claimed(seed_user, line)
            assert len(matches()) == 1


class TestTheTransferPopover:
    """The transfer card: its Save's ``shown_lines``."""

    def test_a_stale_transfer_zero_save_is_redrawn_and_the_second_press_goes_ahead(
        self, app, auth_client, seed_user,
    ):
        """R-CC128 on the transfer card: 0.00 typed, the match undone elsewhere, Save.

        The card is redrawn with nothing written; the redrawn card's own Save
        of 0.00 then takes both legs' payments off.
        """
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user, legs=("checking",))
            xfer_id = xfer.id
            fields = _form_fields(_transfer_popover(auth_client, xfer_id))
            assert fields["shown_lines"] == str(line.id)
            fields["settled_amount"] = "0.00"
            _undo_elsewhere(seed_user, line)

            response = auth_client.patch(
                f"/transfers/instance/{xfer_id}", data=fields,
            )

            html = _redrawn(response, f"xfer-full-edit-{xfer_id}")
            _committed()
            assert db.session.get(Transfer, xfer_id).status_id == (
                ref_cache.status_id(StatusEnum.DONE)
            )

            fresh = _form_fields(html)
            assert fresh["shown_lines"] == ""
            fresh["settled_amount"] = "0.00"
            again = auth_client.patch(
                f"/transfers/instance/{xfer_id}", data=fresh,
            )

            assert again.status_code == 200
            _committed()
            assert db.session.get(Transfer, xfer_id).status_id == (
                ref_cache.status_id(StatusEnum.DONE)
            )
            assert not events_of(db.session.get(Transfer, xfer_id)), (
                "a $0.00 record moves nothing on either leg"
            )


class TestARefusedPressWithNoCardToDraw:
    """The no-card arm of the refused-press answer (``routes._refused_press``)."""

    def test_it_answers_not_found_and_writes_nothing(
        self, app, auth_client, seed_user,
    ):
        """A press refused as out of date whose card cannot be drawn: the card GET's "not found".

        Reached here by a crafted leg that is not the transfer's (the leg
        resolver falls back, the card's draw rule refuses).  Pinned because
        routing this arm through the door's own refusal was measured worse --
        a soft-deleted transfer drawn as live (the third review) -- and
        nothing else would catch its return.  The "writes nothing" half pins
        the end state only: the press flushes the legs' posting reversal
        before the act refuses, and the request's teardown rollback
        (credit_card:R-CC123) discards it either way, so this check cannot
        tell the arm's rollback from none; the redraw tests grade that
        rollback.
        """
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user, legs=("checking",))
            xfer_id = xfer.id
            fields = _form_fields(_transfer_popover(auth_client, xfer_id))
            assert fields["shown_lines"] == str(line.id)
            fields["settled_amount"] = "0.00"
            fields["leg_account_id"] = "999999"
            _undo_elsewhere(seed_user, line)

            response = auth_client.patch(
                f"/transfers/instance/{xfer_id}", data=fields,
            )

            assert response.status_code == 404
            assert response.get_data(as_text=True) == "Not found"
            assert "Shekel-Designed-Fragment" not in response.headers
            _committed()
            assert db.session.get(Transfer, xfer_id).status_id == (
                ref_cache.status_id(StatusEnum.DONE)
            )
            assert len(event_of(db.session.get(Transfer, xfer_id)).sides) == 2, (
                "the refused $0.00 took neither leg's payment off"
            )

    def test_the_same_crafted_leg_on_a_current_page_goes_ahead(
        self, app, auth_client, seed_user,
    ):
        """The sibling: that 404 is the no-card arm's, not a door refusing a bad leg up front."""
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user, legs=("checking",))
            xfer_id = xfer.id
            fields = _form_fields(_transfer_popover(auth_client, xfer_id))
            assert fields["shown_lines"] == str(line.id)
            fields["settled_amount"] = "0.00"
            fields["leg_account_id"] = "999999"

            response = auth_client.patch(
                f"/transfers/instance/{xfer_id}", data=fields,
            )

            assert response.status_code == 200
            _committed()
            assert not events_of(db.session.get(Transfer, xfer_id))


class TestTheTransferInstanceDeleteRefusesRatherThanFailing:
    """The instance DELETE no template renders: a refusal, not a 500."""

    def test_a_hard_delete_that_would_free_a_line_is_refused_and_writes_nothing(
        self, app, auth_client, seed_user,
    ):
        """An ad-hoc pair with a matched leg: the field-less DELETE names nothing; refused.

        cp1 raised the act's refusal out of this door uncaught, a 500; it is
        the designed 400 now, and the pair and its match stand.
        """
        with app.app_context():
            xfer, (line,) = _matched_transfer(seed_user, legs=("checking",))
            xfer_id = xfer.id
            assert xfer.transfer_template_id is None, "an ad-hoc pair deletes HARD"

            response = auth_client.delete(f"/transfers/instance/{xfer_id}")

            assert response.status_code == 400
            assert response.headers["Shekel-Designed-Fragment"] == "1"
            assert "this page was out of date" in response.get_data(as_text=True)
            _committed()
            kept = db.session.get(Transfer, xfer_id)
            assert kept is not None and not kept.is_deleted
            assert _claimed(seed_user, line)
