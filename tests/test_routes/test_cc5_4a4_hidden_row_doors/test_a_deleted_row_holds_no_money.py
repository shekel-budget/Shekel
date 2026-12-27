"""A deleted row holds no money and offers no more than that: the add-purchase door refuses it
(H1), every page and button treats it as not found, a purchase and a payment are refused on a row
its item's archive hides (R-CC89), the delete dialog's purchase count and its promise (R-CC86), and
a deleted statement-minted envelope counting as leaving (R-CC84).
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.models.transaction import Transaction
from app.services import entry_service, match_press, transaction_service
from app.utils.dates import display_today
from tests._events import (
    Kind,
    Plan,
    all_made,
    events_of,
    made_by,
    matches,
    payment_of,
)
from tests._test_helpers import make_every_period_rule, typed
from tests.test_services.test_statement_match._builders import a_purchase_in_a_minted_envelope
from tests._cards import add_card

from ._helpers import (
    _archived,
    _holds_nothing_and_locks_nothing,
    _is_gone_and_locks_nothing,
    _occurrence,
    _popover_form,
    _settle,
)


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
        able to reach the row.  Since step#5217 there is no row, and the ownership door
        answers 404; its words are graded in :class:`TestAStaleTabIsToldTheRowIsGone`.
        This test grades the status and that nothing was written.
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
            _is_gone_and_locks_nothing(row_id, period, user_id)

    def test_the_door_itself_refuses_with_its_sentence(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """R-CC89 layer 3: ``create_entry`` refuses a row its item's archive hides, in words.

        A route no longer reaches it with one (the test above); a service
        caller that skipped the ownership door does, and meets the sentence
        before the database's refusal.
        """
        with app.app_context():
            period = seed_periods_today[3]
            template, row = _occurrence(
                seed_user, period, name="Groceries", amount="300.00",
                is_envelope=True,
            )
            row_id, user_id = row.id, seed_user["user"].id
            _archived(auth_client, template)

            # Named, never numbered (ruling R-CC98, developer 2026-09-23).
            with pytest.raises(ValidationError, match=(
                "Groceries was archived: a purchase cannot be recorded under it"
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
        self, app, auth_client, seed_user, seed_periods_today,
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
            assert len(events_of(row)) == 1


class TestADeletedRowIsNotFound:
    """R-CC89 layer 2: every page and button treats a deleted row as not found.

    Each answers 404 and writes nothing.  What the body SAYS at Mark Paid, the popover's Save
    and add purchase is :class:`TestAStaleTabIsToldTheRowIsGone`'s; these grade the status and
    the state.
    """

    def test_a_stale_popovers_actual_correction_is_not_found(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Review 3's P1: the Paid Hotel is deleted, then a second tab saves Actual $125.00.

        Before: the second tab's ``GET .../full-edit`` answered 200 with a
        fresh form, and its PATCH answered 200 and wrote a dated $125.00
        payment record under the hidden row -- its period locked
        ``HOLDS_MOVEMENT`` and Reset was refused for good.  The form is the
        popover's own, read while the row was live.  Both answer 404.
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
            payload["settled_amount"] = "125.00"

            opened = auth_client.get(f"/transactions/{row_id}/full-edit")
            saved = auth_client.patch(f"/transactions/{row_id}", data=payload)

            assert (opened.status_code, saved.status_code) == (404, 404)
            _is_gone_and_locks_nothing(row_id, period, user_id)

    def test_the_live_rows_correction_still_saves(
        self, app, auth_client, seed_user, seed_periods_today,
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
            assert [one.amount for one in events_of(row)] == [Decimal("125.00")]

    def test_a_stale_mark_credit_is_not_found(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Review 3's P4: a stale Mark Credit on a deleted $80.00 occurrence.

        Before: 200, the hidden row turned Credit and a LIVE $80.00 card
        payback appeared in the next period, an expense the owner would see
        and could never trace to its source.  Since task#2929 the press puts
        the row's money on the card, so what a stale press would write is
        that movement: refused, nothing is written.
        """
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Phone", amount="80.00",
                is_envelope=False,
            )
            row_id = row.id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            response = auth_client.post(f"/transactions/{row_id}/mark-credit")

            assert response.status_code == 404
            _is_gone_and_locks_nothing(row_id, period, seed_user["user"].id)

    def test_the_live_rows_mark_credit_puts_it_on_the_card(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The control: the same press on the live $80.00 row puts it on the card.

        It created one payback until task#2929; the $80.00 moves on the card
        instead (ruling#2887 / ruling#2888).
        """
        with app.app_context():
            card = add_card(seed_user)
            _template, row = _occurrence(
                seed_user, seed_periods_today[3], name="Phone",
                amount="80.00", is_envelope=False,
            )

            response = auth_client.post(f"/transactions/{row.id}/mark-credit")

            assert response.status_code == 200
            payment = payment_of(row)
            assert (payment.side.account_id, payment.amount) == (card.id, Decimal("80.00"))


class TestTheSeamRefusesAHiddenRow:
    """R-CC89 layer 3: the status seam refuses a payment record on a hidden row, in words."""

    def test_the_status_seam_refuses_before_writing(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """A route never reaches it with a row its item's archive hides; a service caller does.

        The seam refuses ahead of any mutation: the row stays unpaid and holds nothing.
        """
        with app.app_context():
            period = seed_periods_today[3]
            template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            row_id, user_id = row.id, seed_user["user"].id
            _archived(auth_client, template)
            hidden = db.session.get(Transaction, row_id)
            projected = hidden.status_id

            # Named, never numbered (ruling R-CC98, developer 2026-09-23).
            with pytest.raises(ValidationError, match=(
                "Hotel was archived: a payment cannot be recorded under it"
            )):
                transaction_service.apply_requested_status(
                    hidden, ref_cache.status_id(StatusEnum.DONE),
                    stated=transaction_service.StatedRecord(figure=typed(Decimal("125.00"))),
                )
            db.session.rollback()
            assert db.session.get(Transaction, row_id).status_id == projected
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

            assert [one.amount for one in events_of(row)] == [Decimal("125.00")]


class TestTheDialogPromisesWhatTheDeleteDoes:
    """R-CC86's point, that the dialog and the un-archive agree: neither brings it back."""

    @pytest.mark.parametrize("paid", (False, True), ids=("unpaid", "paid"))
    def test_it_stays_deleted_and_an_unarchive_leaves_it_so(
        self, app, db, auth_client, seed_user, seed_periods_today, paid,
    ):
        """The $120.00 Hotel, deleted, its item archived and brought back: still no row for it."""
        with app.app_context():
            period = seed_periods_today[3]
            template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            if paid:
                _settle(row, period.start_date)

            question = _delete_question(auth_client, row.id)

            assert (
                f"Only the one due {row.due_date:%b %-d, %Y} is deleted. The others stay. "
                "To bring it back, open Hotel from the Recurring page."
            ) in question
            assert "un-archiving" not in question
            assert auth_client.delete(f"/transactions/{row.id}").status_code == 200
            _archived(auth_client, template)
            assert auth_client.post(f"/templates/{template.id}/unarchive").status_code == 302
            db.session.expire_all()
            assert template.is_active
            assert not db.session.query(Transaction).filter_by(
                template_id=template.id, pay_period_id=period.id,
            ).all()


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
            assert [one.kind for one in events_of(row)] == [Kind.PAYMENT]

            question = _delete_question(auth_client, row.id)

            assert "purchase" not in question
            assert "Your books record $120.00 as having left your account" in (
                question
            )


class TestAnEnvelopeAStatementMadeCountsAsLeaving:
    """R-CC84's reachable case: a statement-minted envelope given a cadence, then deleted."""

    def test_no_created_row_is_reported_kept(self, app, db, seed_user):
        """The act minted the envelope; the owner made it recur; its month is deleted.

        The dialog and the receipt agree that no created row stays, and the act and both
        creation records go.
        """
        with app.app_context():
            line, created = a_purchase_in_a_minted_envelope(seed_user)
            db.session.commit()
            envelope = db.session.get(Transaction, created.transaction_id)
            assert [made.what for made in made_by(line.id)].count(Plan(envelope.id)) == 1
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

            assert preview.is_remembered is True
            assert preview.withdrawn == outcome.withdrawn
            assert outcome.withdrawn.kept_rows == 0
            assert db.session.get(Transaction, created.transaction_id) is None
            assert not matches()
            assert not all_made()
