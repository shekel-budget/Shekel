"""The PATCH /transactions/<id> endpoint probed for status transitions it does not constrain, each
row's worth read at whatever status the walk leaves it in.
"""

from decimal import Decimal

from app.enums import MovementFigureSourceEnum
from tests._test_helpers import resolved_amount

from app.extensions import db
from app.models.ref import Status
from app.models.transaction import Transaction
from app.services import status_seam
from app.services.cash_ledger import contributions_by_key
from app.services.row_valuation import settled_contribution, settled_figure
from tests._test_helpers import amount_basis_for, priced_alone

from ._helpers import _make_transaction


def _worth(txn):
    """What *txn* contributes at whatever status it is in right now.

    The state-machine cases below walk ONE row through Projected, Cancelled,
    Credit and the settled band, so they need the valuation that is total over
    status: :func:`~app.services.cash_ledger._amounts._contribution_of`, which answers a
    settled row from its record and an unsettled one from the amount model.

    They asked ``row_valuation.owned_contribution`` until plan step X-bx, which
    deleted its fall-through onto the plan column -- so it answers only for a
    row that has SETTLED now (finding **BAL-465**) and cannot grade a walk that
    passes through Projected.  Every figure these cases assert is unchanged.

    It is asked of the set door, ``contributions_by_key``, with the row a set
    of one since plan step plan#4093 (ruling plan#4123: callers price a set).
    """
    return priced_alone(contributions_by_key, txn, amount_basis_for(txn))


# ══════════════════════════════════════════════════════════════════════
# 1. State Machine Violations
# ══════════════════════════════════════════════════════════════════════


class TestStateMachineViolations:
    """Probe the PATCH /transactions/<id> endpoint for unconstrained
    status_id and the mark_done endpoint for missing guards."""

    def test_update_status_to_nonexistent_id(self, app, auth_client, seed_user, seed_periods):
        """PATCH with status_id=9999 returns 400 (FK constraint caught).

        The DB FK to ref.statuses catches invalid references and the
        IntegrityError handler returns a clean 400 response.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods)
            db.session.commit()

            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"status_id": "9999"},
            )
            assert resp.status_code == 400

    def test_update_done_back_to_projected(self, app, auth_client, seed_user, seed_periods):
        """Mark done then PATCH back to projected -- no transition guard.

        Bug: There is no domain logic preventing backward status transitions.
        A 'done' transaction can be freely reverted to 'projected'.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods, status_name="Paid")
            db.session.commit()

            projected = db.session.query(Status).filter_by(name="Projected").one()
            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"status_id": str(projected.id)},
            )
            # Current behavior: allowed -- no transition guard.
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.status.name == "Projected"

    def test_mark_done_negative_actual_amount(self, app, auth_client, seed_user, seed_periods):
        """POST mark_done with settled_amount=-500 is rejected at the schema.

        The form field validates non-negative (``_NON_NEGATIVE_MONETARY``), and
        ``status_seam.Settlement`` refuses a negative figure at construction
        (the storage-tier CHECK on the row's own column said the same through
        plan step X-bi-4b-1; L-01).
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods)
            db.session.commit()

            resp = auth_client.post(
                f"/transactions/{txn.id}/mark-done",
                data={"settled_amount": "-500.00"},
            )
            assert resp.status_code == 422

    def test_mark_done_already_done_transaction(self, app, auth_client, seed_user, seed_periods):
        """POST mark_done on an already-done transaction.

        Bug: No idempotency check -- re-setting status is harmless but
        the actual_amount could be overwritten if a new value is posted.
        """
        with app.app_context():
            txn = _make_transaction(
                seed_user, seed_periods, status_name="Paid",
                settled_amount=Decimal("75.00"),
            )
            db.session.commit()

            # Call mark_done again without an actual_amount -- should keep the old one.
            resp = auth_client.post(f"/transactions/{txn.id}/mark-done")
            assert resp.status_code == 200

            db.session.refresh(txn)
            # Current behavior: status is re-set, actual_amount preserved
            # because the form didn't send one.
            assert settled_figure(txn) == Decimal("75.00")

    def test_projected_to_cancelled_to_projected_double_reversal(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Projected → cancelled → projected double reversal.

        Cancel a projected transaction, then PATCH it back to projected.
        The audit flagged this round-trip as missing test coverage.
        Verifies effective_amount correctness at each stage.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods)
            db.session.commit()
            # Through the resolver: a one-off's row stores no figure, its
            # definition prices it (ruling R-BAL60).
            original_amount = resolved_amount(txn)
            assert original_amount == Decimal("100.00")

            # Verify initial effective_amount.
            assert _worth(txn) == original_amount

            # Step 1: Cancel the transaction.
            resp = auth_client.post(f"/transactions/{txn.id}/cancel")
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.status.name == "Cancelled"
            assert _worth(txn) == Decimal("0")

            # Step 2: PATCH back to projected.
            projected = db.session.query(Status).filter_by(name="Projected").one()
            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"status_id": str(projected.id)},
            )
            # Current behavior: no transition guard, reversion is allowed.
            # Ideal: cancelled → projected should require explicit confirmation
            # to prevent accidental re-projection of cancelled items.
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.status.name == "Projected"
            assert _worth(txn) == original_amount

    def test_done_to_cancelled_transition(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Done -> cancelled transition is now rejected (C-21 follow-up).

        After the C-21 follow-up the cancel endpoint runs every
        status change through ``verify_transition``.  Done -> Cancelled
        is illegal -- the user must revert to Projected first so the
        audit trail records both the revert and the subsequent
        cancellation.  The actual_amount stays untouched on the
        rejected request.
        """
        with app.app_context():
            txn = _make_transaction(
                seed_user, seed_periods, status_name="Paid",
                settled_amount=Decimal("85.00"),
            )
            db.session.commit()

            # Verify initial effective_amount uses actual_amount.
            assert settled_contribution(txn) == Decimal("85.00")

            # Cancel the transaction -- now refused.
            resp = auth_client.post(f"/transactions/{txn.id}/cancel")
            assert resp.status_code == 400

            db.session.refresh(txn)
            # Row stays Paid; actual_amount preserved.
            assert txn.status.name == "Paid"
            assert settled_figure(txn) == Decimal("85.00")
            assert settled_contribution(txn) == Decimal("85.00")

    def test_received_to_projected_reversion(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Received -> projected reversion on an income transaction.

        Income that RECORDED ``$2,800.00`` is reverted to projected via PATCH.

        **The revert releases the ASSERTION and KEEPS what moved** (plan step
        X-au-c3, developer 2026-08-17).  ``settled_on`` and the clearing link
        say "this money moved on this day and that statement showed it", and a
        revert withdraws exactly that; the covering movement says what the
        bank took and who said so, which the revert does not un-know.  The row is worth its PLAN again because the STATUS decides
        which figure governs (``row_valuation.settled_figure``), not because the
        record was destroyed.

        That is still the danger this adversarial case names, and it is
        unchanged in dollars: the reverted row re-projects at ``$3,000.00``,
        ``$200.00`` above what was really received.  What changed is that
        settling it again RESTORES the ``$2,800.00`` instead of re-deriving over
        it, so the round trip the full-edit popover instructs ("set Status to
        Projected to edit the amounts") no longer destroys a figure the user read
        off their statement.  A draft of this step released all three columns
        together under a CHECK pairing the day with the basis; that welded two
        facts with different lifetimes into one, which is finding **N-241**'s
        shape rebuilt one level up.
        """
        with app.app_context():
            txn = _make_transaction(
                seed_user, seed_periods, txn_type_name="Income",
                name="Paycheck", category_key="Salary", amount="3000.00",
                status_name="Received",
                settled_amount=Decimal("2800.00"),
            )
            db.session.commit()

            # The row is worth what it RECORDED while it is settled.
            assert _worth(txn) == Decimal("2800.00")

            # PATCH back to projected.
            projected = db.session.query(Status).filter_by(name="Projected").one()
            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"status_id": str(projected.id)},
            )
            # Current behavior: no transition guard, reversion is allowed.
            # Ideal: received → projected should be rejected to prevent
            # balance corruption from re-projecting settled income.
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.status.name == "Projected"
            # The ASSERTION went with the revert: no day, no clearing link.
            assert txn.settled_on is None
            assert txn.reconciled_by_id is None
            # WHAT MOVED stayed, and it is still flagged as the human's figure.
            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(
                Decimal("2800.00"), MovementFigureSourceEnum.TYPED,
            )
            # The row is nonetheless worth its PLAN again -- $200.00 above what
            # was really received, which is the danger this case names. The
            # STATUS is what decides that, not the absence of the record.
            assert settled_figure(txn) is None
            assert _worth(txn) == Decimal("3000.00")

    def test_credit_to_projected_reversion_deletes_payback(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Credit -> projected reversion via PATCH deletes the payback.

        A transaction marked as credit (auto-generates payback) is
        reverted to projected via PATCH.  The PATCH path shares
        ``credit_workflow.delete_payback_on_credit_revert`` with
        ``unmark_credit``, so the auto-generated payback is deleted
        with the reversion -- the orphaned payback this test
        previously pinned (which inflated the next period's projected
        expenses) can no longer be created.  Behavior change ratified
        2026-06-11 (deep-quality-hunt orphaned-payback candidate).
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods, period_index=0)
            db.session.commit()

            # Mark as credit -- creates payback in next period.
            resp = auth_client.post(f"/transactions/{txn.id}/mark-credit")
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.status.name == "Credit"
            assert _worth(txn) == Decimal("0")

            # Find the payback transaction.
            payback = db.session.query(Transaction).filter_by(
                credit_payback_for_id=txn.id,
            ).one()
            payback_id = payback.id

            # PATCH the original back to projected.
            projected = db.session.query(Status).filter_by(name="Projected").one()
            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"status_id": str(projected.id)},
            )
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.status.name == "Projected"
            assert _worth(txn) == Decimal("100.00")

            # The payback is hard-deleted with the reversion, exactly
            # like unmark_credit.
            orphan = db.session.get(Transaction, payback_id)
            assert orphan is None, \
                "Payback must be deleted on credit->projected reversion"

    def test_credit_identity_resubmit_keeps_payback(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """An idempotent Credit -> Credit PATCH keeps the payback.

        The PATCH path's payback cleanup fires only when the row
        actually LEAVES Credit status.  An identity re-submit (the
        state machine admits Credit -> Credit for idempotent saves,
        e.g. a notes edit from the popover that posts the unchanged
        status) must not delete the auto-generated payback out from
        under a still-credited transaction.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods, period_index=0)
            db.session.commit()

            resp = auth_client.post(f"/transactions/{txn.id}/mark-credit")
            assert resp.status_code == 200

            payback = db.session.query(Transaction).filter_by(
                credit_payback_for_id=txn.id,
            ).one()
            payback_id = payback.id

            # Re-submit the same Credit status (identity transition).
            credit = db.session.query(Status).filter_by(name="Credit").one()
            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"status_id": str(credit.id)},
            )
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.status.name == "Credit"
            # The payback survives the identity re-submit.
            assert db.session.get(Transaction, payback_id) is not None

    def test_cancelled_to_done_direct(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Cancelled -> done via direct PATCH is rejected (C-21).

        After commit C-21 the PATCH endpoint runs every status change
        through ``app.services.state_machine.verify_transition``.
        ``Cancelled`` may only revert to ``Projected``; a direct jump
        to ``Paid`` skips the projected step the audit log relies on
        and is refused with a 400.  The user is expected to revert to
        Projected first and then mark the row as Paid via the
        mark-done endpoint -- which writes the settle day and (on
        envelope rows) settles entries -- preserving the workflow
        guarantees the dashboard depends on.

        Was: documented as "current behavior allows it; ideal would
        reject."  Commit C-21 is the implementation of that ideal,
        addressing audit finding F-161.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods, status_name="Cancelled")
            db.session.commit()
            cancelled_status_id = txn.status_id

            done_status = db.session.query(Status).filter_by(name="Paid").one()
            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"status_id": str(done_status.id)},
            )
            # State machine refuses cancelled -> done.  The body names
            # both endpoints so the user understands why.
            assert resp.status_code == 400
            body = resp.data.decode()
            assert "transaction" in body
            assert str(cancelled_status_id) in body
            assert str(done_status.id) in body

            # The row stays Cancelled -- no partial mutation.
            db.session.refresh(txn)
            assert txn.status.name == "Cancelled"
            assert settled_contribution(txn) == Decimal("0")

    def test_cancel_already_cancelled_transaction(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Cancel → cancel idempotency check.

        Cancelling an already-cancelled transaction should be harmless.
        Verifies the status remains cancelled with no side effects.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods, status_name="Cancelled")
            db.session.commit()

            resp = auth_client.post(f"/transactions/{txn.id}/cancel")
            # Current behavior: cancel sets status unconditionally. Idempotent.
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.status.name == "Cancelled"
            assert settled_contribution(txn) == Decimal("0")

    def test_mark_done_on_cancelled_transaction(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """POST mark_done on a cancelled transaction is now rejected (C-21 follow-up).

        After the C-21 follow-up the mark_done endpoint runs every
        status change through ``verify_transition``.  Cancelled may
        only revert to Projected; a direct jump to Paid would
        resurrect a cancelled row and corrupt balance projections
        (the original concern this test documented).  The row stays
        Cancelled and no actual_amount is recorded.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods, status_name="Cancelled")
            db.session.commit()

            resp = auth_client.post(
                f"/transactions/{txn.id}/mark-done",
                data={"settled_amount": "95.00"},
            )
            assert resp.status_code == 400

            db.session.refresh(txn)
            assert txn.status.name == "Cancelled"
            # No actual_amount recorded -- the rejected request did
            # not commit any partial state.
            assert status_seam.recorded_settlement(txn) is None
            assert settled_contribution(txn) == Decimal("0")

    def test_mark_credit_on_done_transaction(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """POST mark-credit on a done transaction -- rejected by service.

        credit_workflow.mark_as_credit only allows projected transactions.
        Attempting to mark a done transaction as credit returns 400.
        """
        with app.app_context():
            txn = _make_transaction(
                seed_user, seed_periods, status_name="Paid",
                settled_amount=Decimal("100.00"),
            )
            db.session.commit()

            resp = auth_client.post(f"/transactions/{txn.id}/mark-credit")
            # credit_workflow raises ValidationError for non-projected transactions.
            # Route catches it and returns 400.
            assert resp.status_code == 400
            assert b"Only projected" in resp.data

            db.session.refresh(txn)
            assert txn.status.name == "Paid"
            assert settled_contribution(txn) == Decimal("100.00")
