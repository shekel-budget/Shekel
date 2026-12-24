"""A click on a row deleted minutes ago shows the sentence, not nothing (R-CC101 to R-CC105), and
the doors those rulings do not name keep R-CC89's bare answer.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.one_off import OneOffToPlace, place_one_off
from app.utils.error_fragments import ROW_NO_LONGER_EXISTS_MSG
from tests._test_helpers import (
    derived_span,
    generate_row_of,
    make_expense_template,
    leftover_answer_for,
)

from ._helpers import (
    _occurrence,
    _settle,
    _popover_form,
    _holds_nothing_and_locks_nothing,
    _is_the_deleted_cell,
    _is_the_banner_card,
    _is_the_banner_list,
    _card_mark_paid,
    _a_purchase_form,
)


#: Mark Paid's refusal of a deleted Hotel (the status seam's sentence).
_PAYMENT_REFUSED = (
    "Hotel was deleted: a payment cannot be recorded under it.  "
    "Reload the page."
)


#: The Save door's refusal of a deleted Hotel (ruling R-CC105).
_SAVE_REFUSED = (
    "Hotel was deleted: this change cannot be saved.  Reload the page."
)


#: The purchase door's refusal of a deleted Groceries envelope.
_PURCHASE_REFUSED = (
    "Groceries was deleted: a purchase cannot be recorded under it.  "
    "Reload the page."
)


def _placed_one_off(seed_user, period, *, name, amount, is_envelope):
    """A one-off -- a rule-less definition and its placed row -- committed.

    Its delete removes the row from the table (and the definition with its
    last row, ruling R-BAL27), which is the HARD arm a recurring occurrence's
    soft delete never reaches.
    """
    row = place_one_off(
        OneOffToPlace(
            user_id=seed_user["user"].id,
            account_id=seed_user["account"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            name=name,
            amount=Decimal(amount),
            category_id=seed_user["categories"]["Groceries"].id,
            leftover_answer_id=leftover_answer_for(is_envelope=is_envelope),
        ),
        derived_span(period),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    assert row.recurs is False
    return row


class TestAStaleTabIsToldTheRowWasDeleted:
    """R-CC104: a click on a row deleted minutes ago shows the sentence, not nothing."""

    def test_mark_paid_on_the_cell_shows_deleted(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The $120.00 Hotel is deleted, then a stale grid presses its checkmark.

        Before: ``404 Not found`` with no designed header, which htmx drops, so
        the click did nothing visible.
        """
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            response = auth_client.post(f"/transactions/{row_id}/mark-done")

            _is_the_deleted_cell(response, _PAYMENT_REFUSED)
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_mark_paid_on_the_card_shows_the_banner(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The same press from the phone card: the banner-only card, keyed to the card."""
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            response = _card_mark_paid(auth_client, row_id)

            _is_the_banner_card(response, row_id, _PAYMENT_REFUSED)
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_a_save_with_an_actual_says_the_change_cannot_be_saved(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Review 3's P1 case, the popover's own form, now answered in words (R-CC105)."""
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

            response = auth_client.patch(f"/transactions/{row_id}", data=payload)

            _is_the_deleted_cell(response, _SAVE_REFUSED)
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_a_save_on_an_unpaid_row_says_the_same(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """An unpaid Hotel's estimate typed from $120.00 to $130.00: one Save sentence."""
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            row_id = row.id
            payload = _popover_form(auth_client, row_id)
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200
            db.session.expire_all()
            version_after_delete = db.session.get(Transaction, row_id).version_id
            payload["estimated_amount"] = "130.00"

            response = auth_client.patch(f"/transactions/{row_id}", data=payload)

            _is_the_deleted_cell(response, _SAVE_REFUSED)
            db.session.expire_all()
            assert db.session.get(Transaction, row_id).version_id == (
                version_after_delete
            )

    @pytest.mark.parametrize("host", ["", "tp"])
    def test_a_purchase_shows_the_banner_alone(
        self, app, db, auth_client, seed_user, seed_periods_today, host,
    ):
        """A $12.34 purchase on the deleted Groceries envelope, popover and phone list."""
        with app.app_context():
            period = seed_periods_today[3]
            _template, row = _occurrence(
                seed_user, period, name="Groceries", amount="300.00",
                is_envelope=True,
            )
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            response = auth_client.post(
                f"/transactions/{row_id}/entries?host={host}",
                data=_a_purchase_form(),
            )

            root = f"entry-list-{host}-{row_id}" if host else f"entry-list-{row_id}"
            _is_the_banner_list(response, root, _PURCHASE_REFUSED)
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_an_erased_one_off_is_not_named(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """A one-off's delete takes its name with it: the nameless sentence, at both doors."""
        with app.app_context():
            period = seed_periods_today[3]
            bill = _placed_one_off(
                seed_user, period, name="Hotel", amount="45.00",
                is_envelope=False,
            )
            envelope = _placed_one_off(
                seed_user, period, name="Groceries", amount="300.00",
                is_envelope=True,
            )
            bill_id, envelope_id = bill.id, envelope.id
            for row_id in (bill_id, envelope_id):
                assert auth_client.delete(
                    f"/transactions/{row_id}",
                ).status_code == 200
            db.session.expire_all()
            assert db.session.get(Transaction, bill_id) is None

            paid = auth_client.post(f"/transactions/{bill_id}/mark-done")
            bought = auth_client.post(
                f"/transactions/{envelope_id}/entries", data=_a_purchase_form(),
            )

            _is_the_deleted_cell(paid, ROW_NO_LONGER_EXISTS_MSG)
            _is_the_banner_list(
                bought, f"entry-list-{envelope_id}", ROW_NO_LONGER_EXISTS_MSG,
            )

    def test_another_users_row_reads_the_same_words(
        self, app, db, auth_client, seed_user, seed_second_user,
        seed_periods_today,
    ):
        """Another user's row, an id that never existed, an erased one-off: one body.

        R-CC104's "Another user's row gets the same words, so nothing leaks":
        the three answers are byte-identical, so the body says nothing about
        which one the id was.
        """
        with app.app_context():
            theirs_template = make_expense_template(
                db.session, seed_second_user, amount="80.00", name="Phone",
                category_key="Groceries",
            )
            theirs = generate_row_of(
                theirs_template, seed_second_user["bootstrap_period"],
            )
            db.session.commit()
            erased = _placed_one_off(
                seed_user, seed_periods_today[3], name="Hotel",
                amount="45.00", is_envelope=False,
            )
            theirs_id, erased_id = theirs.id, erased.id
            assert auth_client.delete(
                f"/transactions/{erased_id}",
            ).status_code == 200
            never = max(theirs_id, erased_id) + 1000

            bodies = {
                name: auth_client.post(f"/transactions/{row_id}/mark-done")
                for name, row_id in (
                    ("theirs", theirs_id), ("never", never),
                    ("erased", erased_id),
                )
            }

            for response in bodies.values():
                _is_the_deleted_cell(response, ROW_NO_LONGER_EXISTS_MSG)
            assert len({r.get_data() for r in bodies.values()}) == 1
            assert "Phone" not in bodies["theirs"].get_data(as_text=True)
            db.session.expire_all()
            assert db.session.get(Transaction, theirs_id).status_id == (
                ref_cache.status_id(StatusEnum.PROJECTED)
            )


class TestTheOtherDoorsStillSayNotFound:
    """R-CC104 names three doors; every other door keeps R-CC89's bare answer."""

    def test_a_live_row_the_door_refuses_is_never_called_deleted(
        self, app, db, companion_client, seed_user, seed_periods_today,
    ):
        """A companion's malformed Mark Paid asking for the owner-only desktop cell.

        The refusal's re-fetch goes through the owner-only door, which answers
        a companion ``None`` for a row that is live and undeleted.  That is
        the door refusing the SURFACE, not the row going: the answer stays the
        bare "Not found" it was, and never "Hotel was deleted".
        """
        with app.app_context():
            template = make_expense_template(
                db.session, seed_user, amount="120.00", name="Hotel",
                category_key="Groceries", companion_visible=True,
            )
            row = generate_row_of(template, seed_periods_today[3])
            db.session.commit()

            response = companion_client.post(
                f"/transactions/{row.id}/mark-done",
                data={"settled_amount": "not-a-number"},
            )

            assert (response.status_code, response.get_data()) == (
                404, b"Not found",
            )

    def test_a_stale_cancel_is_not_found(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Cancel on a deleted row: the ownership door's bare "Not found", unchanged.

        A PIN, not a grader (review 6, L6): Cancel's own door
        (``_get_owned_transaction``) answers the deleted row before any code
        this step's gone-row answers touched runs, so it passed before them
        too.  It holds Cancel to R-CC89's bare answer against a later change
        that would name the row at a door ruling R-CC104 does not.
        """
        with app.app_context():
            _template, row = _occurrence(
                seed_user, seed_periods_today[3], name="Phone",
                amount="80.00", is_envelope=False,
            )
            row_id = row.id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            response = auth_client.post(f"/transactions/{row_id}/cancel")

            assert (response.status_code, response.get_data()) == (
                404, b"Not found",
            )
