"""A deleted row holds no money and offers no more than that: the add-purchase door refuses it
(H1), every page and button treats it as not found and the status seam refuses a payment record
on it (R-CC89), the delete dialog's un-archive sentence and purchase count (R-CC86), and a
deleted statement-minted envelope counting as leaving (R-CC84).
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.models.statement_match import StatementMatch, StatementMatchCreation
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service, match_press, status_seam, transaction_service
from app.utils.dates import display_today
from tests._test_helpers import make_every_period_rule, typed
from tests.test_services.test_statement_match._builders import a_purchase_in_a_minted_envelope
from tests._cards import add_card

from ._helpers import _occurrence, _settle, _popover_form, _holds_nothing_and_locks_nothing


def _delete_question(auth_client, row_id):
    """The delete button's ``hx-confirm`` on *row_id*'s full-edit card."""
    html = auth_client.get(f"/transactions/{row_id}/full-edit").data.decode()
    found = re.search(
        r'hx-delete="/transactions/' + str(row_id)
        + r'"[^>]*?hx-confirm="([^"]*)"',
        html, flags=re.S,
    )
    assert found is not None
    return found.group(1)


class TestADeletedRowTakesNoPurchase:
    """H1: the add-purchase door refuses a deleted row, as the settle doors do."""

    def test_a_stale_page_cannot_put_a_purchase_under_a_deleted_occurrence(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Delete the occurrence, then post a purchase to it as a stale grid would.

        Before review 2's guard: 200, the hidden row held the $12.34, its
        period locked ``HOLDS_MOVEMENT`` and Reset was refused, with no screen
        able to reach the row.  Review 2's guard answered 400 with a sentence;
        since ruling **R-CC89** the ownership door answers first, a 404 --
        whose body names the row since ruling **R-CC104**, graded in
        :class:`TestAStaleTabIsToldTheRowWasDeleted`.  This test grades the
        status and that nothing was written.
        """
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Groceries", amount="300.00",
                is_envelope=True,
            )
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            response = auth_client.post(
                f"/transactions/{row_id}/entries",
                data={"amount": "12.34", "description": "KROGER",
                      "purchased_on": display_today().isoformat()},
            )

            assert response.status_code == 404
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_the_door_itself_refuses_with_its_sentence(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """R-CC89 layer 3: ``create_entry`` refuses a deleted row in words.

        A route no longer reaches it with one (the test above); a service
        caller that skipped the ownership door does, and meets the sentence
        before the database's refusal.
        """
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Groceries", amount="300.00",
                is_envelope=True,
            )
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            # Named, never numbered (ruling R-CC98, developer 2026-09-23).
            with pytest.raises(ValidationError, match=(
                "Groceries was deleted: a purchase cannot be recorded under it"
            )):
                entry_service.create_entry(
                    row_id, user_id,
                    entry_service.EntryDetails(
                        figure=typed(Decimal("12.34")),
                        description="KROGER",
                        purchased_on=display_today(),
                    ),
                )
            db.session.rollback()
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_the_live_occurrence_still_takes_one(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The control: the same post on the row before its delete lands."""
        with app.app_context():
            _template, row = _occurrence(
                seed_user, seed_periods_today[3], name="Groceries",
                amount="300.00", is_envelope=True,
            )
            response = auth_client.post(
                f"/transactions/{row.id}/entries",
                data={"amount": "12.34", "description": "KROGER",
                      "purchased_on": display_today().isoformat()},
            )
            assert response.status_code == 200
            assert db.session.query(TransactionEntry).filter_by(
                transaction_id=row.id,
            ).count() == 1


class TestADeletedRowIsNotFound:
    """R-CC89 layer 2: every page and button treats a deleted row as not found.

    Each answers 404 and writes nothing.  What the body SAYS at the three
    doors ruling R-CC104 amended -- Mark Paid, the popover's Save, add
    purchase, which name the row -- is :class:`TestAStaleTabIsToldTheRowWasDeleted`'s;
    these grade the status and the state.
    """

    def test_a_stale_popovers_actual_correction_is_not_found(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Review 3's P1: the Paid Hotel is deleted, then a second tab saves Actual $125.00.

        Before: the second tab's ``GET .../full-edit`` answered 200 with a
        fresh form, and its PATCH answered 200 and wrote a dated $125.00
        payment record under the hidden row -- its period locked
        ``HOLDS_MOVEMENT`` and Reset was refused for good.  The form is the
        popover's own (read while the row was live), carrying the version the
        delete left, so only the ownership door stands between it and the
        seam.  Both answer 404; the PATCH's body names the row (ruling
        R-CC105's Save sentence, graded in
        :class:`TestAStaleTabIsToldTheRowWasDeleted`).
        """
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            _settle(row, period.start_date)
            row_id, user_id = row.id, seed_user["user"].id
            payload = _popover_form(auth_client, row_id)
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200
            db.session.expire_all()
            payload["version_id"] = str(
                db.session.get(Transaction, row_id).version_id,
            )
            payload["settled_amount"] = "125.00"

            opened = auth_client.get(f"/transactions/{row_id}/full-edit")
            saved = auth_client.patch(f"/transactions/{row_id}", data=payload)

            assert (opened.status_code, saved.status_code) == (404, 404)
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_the_live_rows_correction_still_saves(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The control: the same form on the live Paid Hotel records $125.00."""
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            _settle(row, period.start_date)
            payload = _popover_form(auth_client, row.id)
            payload["settled_amount"] = "125.00"

            saved = auth_client.patch(f"/transactions/{row.id}", data=payload)

            assert saved.status_code == 200
            db.session.expire_all()
            assert [
                entry.amount for entry in db.session.query(TransactionEntry)
                .filter_by(transaction_id=row.id)
            ] == [Decimal("125.00")]

    def test_a_stale_mark_credit_is_not_found(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Review 3's P4: a stale Mark Credit on a deleted $80.00 occurrence.

        Before: 200, the hidden row turned Credit and a LIVE $80.00 card
        payback appeared in the next period, an expense the owner would see
        and could never trace to its source.
        """
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Phone", amount="80.00",
                is_envelope=False,
            )
            row_id = row.id
            projected = ref_cache.status_id(StatusEnum.PROJECTED)
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            response = auth_client.post(f"/transactions/{row_id}/mark-credit")

            assert response.status_code == 404
            db.session.expire_all()
            assert db.session.get(Transaction, row_id).status_id == projected
            assert db.session.query(Transaction).filter_by(
                credit_payback_for_id=row_id,
            ).count() == 0

    def test_the_live_rows_mark_credit_puts_it_on_the_card(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The control: the same press on the live $80.00 row puts it on the card.

        It created one payback until plan task plan#2929; the press writes
        none now (rulings plan#2887 / plan#2888), and the $80.00 moves on the
        card instead.
        """
        with app.app_context():
            card = add_card(seed_user)
            _template, row = _occurrence(
                seed_user, seed_periods_today[3], name="Phone",
                amount="80.00", is_envelope=False,
            )

            response = auth_client.post(f"/transactions/{row.id}/mark-credit")

            assert response.status_code == 200
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            movement = status_seam.covering_movement_of(row)
            assert (movement.account_id, movement.amount) == (card.id, Decimal("80.00"))
            assert db.session.query(Transaction).filter_by(
                credit_payback_for_id=row.id,
            ).count() == 0


class TestTheSeamRefusesADeletedRow:
    """R-CC89 layer 3: the status seam refuses a payment record on a deleted row, in words."""

    def test_the_correction_arm_refuses_before_writing(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The door review 3 walked: the correction arm reached the covering writer.

        A route no longer reaches it with a deleted row (the class above); a
        service caller does, and the seam refuses ahead of any mutation --
        the row keeps its Paid status and holds nothing.
        """
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            _settle(row, period.start_date)
            row_id, user_id = row.id, seed_user["user"].id
            paid = row.status_id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200
            db.session.expire_all()
            deleted = db.session.get(Transaction, row_id)

            # Named, never numbered (ruling R-CC98, developer 2026-09-23).
            with pytest.raises(ValidationError, match=(
                "Hotel was deleted: a payment cannot be recorded under it"
            )):
                transaction_service.apply_requested_status(
                    deleted, paid,
                    stated=transaction_service.StatedRecord(figure=typed(Decimal("125.00"))),
                )
            db.session.rollback()
            assert db.session.get(Transaction, row_id).status_id == paid
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_the_live_rows_correction_is_recorded(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The control: the same call on the live Paid row records $125.00."""
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            _settle(row, period.start_date)

            transaction_service.apply_requested_status(
                row, row.status_id,
                stated=transaction_service.StatedRecord(figure=typed(Decimal("125.00"))),
            )
            db.session.commit()

            db.session.expire_all()
            assert [
                entry.amount for entry in db.session.query(TransactionEntry)
                .filter_by(transaction_id=row.id)
            ] == [Decimal("125.00")]


class TestTheDialogSaysWhatUnarchiveDoes:
    """R-CC86: the un-archive sentence only where un-archive would bring the row back."""

    def test_a_paid_occurrence_does_not_promise_to_come_back(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """A Paid Hotel: no un-archive sentence, and un-archive indeed leaves it hidden."""
        with app.app_context():
            period = seed_periods_today[3]
            template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            _settle(row, period.start_date)
            row_id = row.id

            question = _delete_question(auth_client, row_id)

            assert "This occurrence stays deleted" in question
            assert "un-archiving" not in question
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200
            archived = auth_client.post(f"/templates/{template.id}/archive")
            restored = auth_client.post(f"/templates/{template.id}/unarchive")
            # Both doors ran (review 3's L4): a refused archive or un-archive
            # would leave the row hidden for the wrong reason.
            assert (archived.status_code, restored.status_code) == (302, 302)
            db.session.expire_all()
            assert db.session.get(Transaction, row_id).is_deleted is True

    def test_a_projected_occurrence_promises_it_and_comes_back(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The control: a not-yet-paid Hotel says it, and un-archive restores it."""
        with app.app_context():
            template, row = _occurrence(
                seed_user, seed_periods_today[3], name="Hotel",
                amount="120.00", is_envelope=False,
            )
            row_id = row.id

            question = _delete_question(auth_client, row_id)

            # Ruling R-CC112 (developer 2026-09-24, "State the condition")
            # rewrote the sentence R-CC83 worded: it names the exception
            # un-archive makes for a row the books have moved over.
            assert (
                "Archiving and then un-archiving that item would bring it "
                "back, empty, unless the books have moved over it by then; "
                "the un-archive names any row it keeps deleted." in question
            )
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200
            archived = auth_client.post(f"/templates/{template.id}/archive")
            restored = auth_client.post(f"/templates/{template.id}/unarchive")
            assert (archived.status_code, restored.status_code) == (302, 302)
            db.session.expire_all()
            assert db.session.get(Transaction, row_id).is_deleted is False


class TestTheDialogCountsPurchasesOnly:
    """A Paid bill's own payment record is not 'a purchase under it'."""

    def test_a_paid_bill_names_no_purchase(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Its one entry is its payment: the dialog names the money, not a purchase."""
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            _settle(row, period.start_date)
            assert len(row.entries) == 1 and row.entries[0].covers_settlement

            question = _delete_question(auth_client, row.id)

            assert "purchase" not in question
            assert "Your books record $120.00 as having left your account" in (
                question
            )


class TestATombstoneCountsAsLeaving:
    """R-CC84's reachable case: a statement-minted envelope given a cadence, then deleted."""

    def test_no_created_row_is_reported_kept(self, app, db, seed_user):
        """The act minted the envelope; the owner made it recur; the delete keeps a tombstone.

        Until R-CC84 the delete verb told the act only the rows leaving the
        TABLE, so the tombstone the creation names read as a created row that
        stays (``kept_rows == 1``, measured by review 2).  Now the dialog and
        the receipt agree on 0, and the act and both creation records go.
        """
        with app.app_context():
            _line, created = a_purchase_in_a_minted_envelope(seed_user)
            db.session.commit()
            envelope = db.session.get(Transaction, created.transaction_id)
            assert db.session.query(StatementMatchCreation).filter_by(
                transaction_id=envelope.id,
            ).count() == 1
            make_every_period_rule(db.session, envelope.template)
            db.session.commit()
            db.session.expire_all()
            envelope = db.session.get(Transaction, created.transaction_id)
            assert envelope.recurs is True

            preview = transaction_service.preview_deletion(envelope)
            with match_press.Press(match_press.Shown(preview.withdrawn.line_ids)) as press:
                outcome = transaction_service.delete_transaction(
                    envelope, seed_user["user"].id,
                    # What the dialog names, as the card posts it back (plan step
                    # credit_card:CC-5-4a-5, rulings R-CC127 / R-CC131).
                    press=press,
                    purchases_named=preview.purchase_ids,
                )
            db.session.commit()
            db.session.expire_all()

            assert preview.soft is True
            assert preview.withdrawn == outcome.withdrawn
            assert outcome.withdrawn.kept_rows == 0
            assert db.session.get(Transaction, created.transaction_id).is_deleted
            assert db.session.get(StatementMatch, created.match_id) is None
            assert db.session.query(StatementMatchCreation).count() == 0
