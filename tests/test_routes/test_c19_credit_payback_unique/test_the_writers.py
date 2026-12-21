"""The writers of a payback: two at once leave exactly one, and the route answers the index's
refusal as a success.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.ref import Status
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import credit_workflow
from app.services.entry_credit_workflow import sync_entry_payback
from app.utils.dates import display_today
from tests._test_helpers import generate_row_of, make_expense_template

from ._helpers import (
    _make_projected_expense,
    _insert_payback_directly,
    _create_concurrent_user,
    _run_concurrent,
    _make_auth_client,
)


# ---------------------------------------------------------------------------
# Layer 2: the owner lock's serialisation of mark_as_credit
# ---------------------------------------------------------------------------


class TestMarkAsCreditTOCTOUPrevention:
    """``credit_workflow.mark_as_credit`` is safe under concurrent calls."""

    def test_double_call_is_idempotent(self, app, db, seed_user, seed_periods):
        """Sequential second call returns the existing payback (no duplicate)."""
        with app.app_context():
            source = _make_projected_expense(seed_user, seed_periods)
            first = credit_workflow.mark_as_credit(
                source.id, seed_user["user"].id,
            )
            db.session.commit()
            first_id = first.id
            second = credit_workflow.mark_as_credit(
                source.id, seed_user["user"].id,
            )
            db.session.commit()
            assert second.id == first_id, (
                "Second mark_as_credit must return the existing payback, "
                "not create a duplicate."
            )
            count = (
                db.session.query(Transaction)
                .filter_by(credit_payback_for_id=source.id)
                .count()
            )
            assert count == 1

    def test_mark_after_softdelete_creates_new_payback(
        self, app, db, seed_user, seed_periods,
    ):
        """A re-mark after the prior payback was soft-deleted succeeds.

        The partial unique index leaves room for a new active payback
        once the previous one carries ``is_deleted = TRUE``; the
        service-level idempotency check sees no live payback and the
        normal create path runs.  Asserts the regression that the
        partial predicate is the right shape end-to-end.
        """
        with app.app_context():
            source = _make_projected_expense(seed_user, seed_periods)
            first = credit_workflow.mark_as_credit(
                source.id, seed_user["user"].id,
            )
            db.session.commit()
            first.is_deleted = True
            # Reset source back to projected so mark_as_credit's status
            # guard permits a re-mark.
            projected_id = (
                db.session.query(Status).filter_by(name="Projected").one().id
            )
            source.status_id = projected_id
            db.session.expire(source, ["status"])
            db.session.commit()

            second = credit_workflow.mark_as_credit(
                source.id, seed_user["user"].id,
            )
            db.session.commit()
            assert second.id != first.id, (
                "Re-mark after soft-delete must create a fresh payback."
            )
            # Both rows persist, but only one is active; the partial
            # unique index permits this.
            active_count = (
                db.session.query(Transaction)
                .filter_by(
                    credit_payback_for_id=source.id, is_deleted=False,
                )
                .count()
            )
            assert active_count == 1

    def test_concurrent_mark_credit_yields_one_payback(self, app, db):
        """Two simultaneous /mark-credit POSTs end with exactly one payback.

        The request's owner write lock serialises the threads at the
        database level: the losing request's transaction waits for it
        before reading the row, then reads the winner's committed CREDIT
        status and short-circuits to "return existing payback" without
        inserting a duplicate.  *Until plan step ``balance:X-bn`` a
        ``FOR NO KEY UPDATE`` inside ``mark_as_credit`` did this, and
        ``populate_existing()`` refreshed the row.*
        """
        data = _create_concurrent_user(db.session)
        source = _make_projected_expense(
            seed_user={
                "scenario": data["scenario"],
                "account": data["account"],
                "categories": data["categories"],
                "user": data["user"],
            },
            seed_periods=data["periods"],
        )
        db.session.commit()
        source_id = source.id

        # Single shared client with two concurrent requests -- see
        # ``_make_auth_client`` docstring for why two distinct clients
        # do not work against the same user account.
        client = _make_auth_client(
            app, "c19-concurrent@shekel.local", "c19concurrent",
        )

        resp_a, resp_b, err_a, err_b = _run_concurrent(
            app,
            lambda: client.post(f"/transactions/{source_id}/mark-credit"),
            lambda: client.post(f"/transactions/{source_id}/mark-credit"),
        )

        assert err_a is None, f"Thread A errored: {err_a!r}"
        assert err_b is None, f"Thread B errored: {err_b!r}"
        assert resp_a.status_code != 500, (
            f"Thread A 500'd: {resp_a.data[:200]!r}"
        )
        assert resp_b.status_code != 500, (
            f"Thread B 500'd: {resp_b.data[:200]!r}"
        )
        # Both threads must observe a successful 200 -- the loser
        # gets idempotent success from the idempotency check it reaches
        # after waiting on the owner's lock.
        assert resp_a.status_code == 200, (
            f"Thread A status {resp_a.status_code}: {resp_a.data[:200]!r}"
        )
        assert resp_b.status_code == 200, (
            f"Thread B status {resp_b.status_code}: {resp_b.data[:200]!r}"
        )

        # Final-state invariant: exactly one active payback exists.
        db.session.expire_all()
        active_paybacks = (
            db.session.query(Transaction)
            .filter_by(
                credit_payback_for_id=source_id, is_deleted=False,
            )
            .count()
        )
        assert active_paybacks == 1, (
            f"Expected 1 active payback, found {active_paybacks}"
        )


# ---------------------------------------------------------------------------
# Layer 2: the owner lock's serialisation of sync_entry_payback
# ---------------------------------------------------------------------------


class TestSyncEntryPaybackTOCTOUPrevention:
    """``entry_credit_workflow.sync_entry_payback`` is safe under
    concurrent entry mutations on the same parent."""

    def _make_envelope_template_and_txn(self, seed_user, seed_periods):
        """Insert an envelope (entry-tracked) definition + its engine-generated parent row."""
        template = make_expense_template(
            db.session, seed_user, amount="400.00", name="Tracked Groceries",
            category_key="Groceries", is_envelope=True,
        )
        return generate_row_of(template, seed_periods[0])

    def test_double_sync_with_no_credit_entries_is_noop(
        self, app, db, seed_user, seed_periods,
    ):
        """Two ``sync_entry_payback`` calls with no credit entries do
        nothing each time -- no payback created, no error raised."""
        with app.app_context():
            txn = self._make_envelope_template_and_txn(seed_user, seed_periods)
            db.session.commit()

            assert sync_entry_payback(txn.id, seed_user["user"].id) is None
            db.session.commit()
            assert sync_entry_payback(txn.id, seed_user["user"].id) is None
            db.session.commit()

            paybacks = (
                db.session.query(Transaction)
                .filter_by(credit_payback_for_id=txn.id)
                .count()
            )
            assert paybacks == 0

    def test_concurrent_sync_yields_one_payback(self, app, db):
        """Two concurrent credit-flagged entry POSTs leave exactly one payback.

        Each thread inserts a credit entry on the same parent
        envelope transaction.  Unserialised, the two
        ``sync_entry_payback`` calls would both find no existing
        payback and both insert one.  **This grades the OUTCOME, not a
        lock**: two locks each serialise the pair -- the request's owner
        lock (plan step ``balance:X-bn``; C-19's row lock until then) and
        the parent row's ``FOR NO KEY UPDATE`` that the arrival trigger
        takes on every purchase INSERT (:mod:`app.deleted_row_infrastructure`,
        ruling **R-CC96**) -- so it passes with the owner lock removed
        (measured 2026-09-29, 3 of 3 runs, while the Mark Credit race above
        failed 3 of 3).  The owner lock's order on the purchase route is
        graded by ``tests/test_services/test_cc5_4a4_row_lock_races/test_the_database_locks.py``'s
        ``TestTheOwnersLockComesFirst::test_the_purchase_door``.  The
        database ends up with one payback whose amount equals the sum of
        both entries.
        """
        data = _create_concurrent_user(db.session)
        # The threaded owner's envelope definition and its engine-generated
        # parent row; the owner dict has the shape the shared builder reads.
        template = make_expense_template(
            db.session, data, amount="400.00", name="Concurrent Tracked",
            category_key="Groceries", is_envelope=True,
        )
        txn = generate_row_of(template, data["periods"][0])
        db.session.commit()
        txn_id = txn.id

        # Single shared client (see ``_make_auth_client`` docstring).
        client = _make_auth_client(
            app, "c19-concurrent@shekel.local", "c19concurrent",
        )

        # The APP's today.  ``entry_service._reject_future_purchase_date`` refuses
        # an entry dated after ``display_today()`` (ruling R-M), so posting the
        # PROCESS date makes this a 400 while the two calendars disagree:
        # eighteen hours out of every twenty-four in CI
        # (TZ=Pacific/Kiritimati), and four a day when it ran UTC -- which is
        # exactly how it failed there at 23:39 ET on 2026-07-31.
        today_iso = display_today().isoformat()

        def _post_entry(amount):
            return client.post(
                f"/transactions/{txn_id}/entries",
                data={
                    "amount": amount,
                    "description": "Concurrent purchase",
                    "purchased_on": today_iso,
                    "is_credit": "true",
                },
            )

        resp_a, resp_b, err_a, err_b = _run_concurrent(
            app,
            lambda: _post_entry("50.00"),
            lambda: _post_entry("75.00"),
        )

        assert err_a is None, f"Thread A errored: {err_a!r}"
        assert err_b is None, f"Thread B errored: {err_b!r}"
        assert resp_a.status_code != 500, (
            f"Thread A 500'd: {resp_a.data[:200]!r}"
        )
        assert resp_b.status_code != 500, (
            f"Thread B 500'd: {resp_b.data[:200]!r}"
        )
        assert resp_a.status_code == 200, (
            f"Thread A status {resp_a.status_code}: {resp_a.data[:200]!r}"
        )
        assert resp_b.status_code == 200, (
            f"Thread B status {resp_b.status_code}: {resp_b.data[:200]!r}"
        )

        db.session.expire_all()
        # Exactly one active payback should exist after both threads
        # complete.
        active_paybacks = (
            db.session.query(Transaction)
            .filter_by(credit_payback_for_id=txn_id, is_deleted=False)
            .all()
        )
        assert len(active_paybacks) == 1, (
            f"Expected 1 active payback, got {len(active_paybacks)}: "
            f"{[(p.id, p.estimated_amount) for p in active_paybacks]!r}"
        )
        # Both entries are flagged credit; the payback's amount must
        # equal their sum (50 + 75 = 125).
        assert active_paybacks[0].estimated_amount == Decimal("125.00"), (
            f"Payback amount {active_paybacks[0].estimated_amount} does "
            "not match sum of both credit entries (125.00)"
        )
        # And both entries must point at the single payback.
        entries = (
            db.session.query(TransactionEntry)
            .filter_by(transaction_id=txn_id, is_credit=True)
            .all()
        )
        assert len(entries) == 2
        assert all(
            entry.credit_payback_id == active_paybacks[0].id
            for entry in entries
        ), "Both credit entries must link to the surviving payback."


# ---------------------------------------------------------------------------
# Layer 3: Route-level IntegrityError catch
# ---------------------------------------------------------------------------


class TestMarkCreditRouteIntegrityErrorCatch:
    """The mark_credit route converts the partial-unique-index violation
    into an idempotent 200 response."""

    def test_unique_violation_returns_200(
        self, app, db, auth_client, seed_user, seed_periods,
    ):
        """Pre-seed a payback so the route's own INSERT collides.

        Inserts an active payback for the source row outside any
        request, so no owner lock orders it against the route that
        follows.  The route's call to ``mark_as_credit`` then runs the
        normal flow but sees ``status_id == projected`` (we leave the
        source row's status alone), so the idempotency check does
        not short-circuit; the eventual ``db.session.add(payback)``
        flush triggers the unique-index violation and the route's
        ``except IntegrityError`` branch fires.

        Verifies the user-facing contract: 200 OK with an HTMX
        ``gridRefresh`` trigger, identical to a serialised second
        click.
        """
        with app.app_context():
            source = _make_projected_expense(seed_user, seed_periods)
            # Pre-seed a duplicate-blocking payback that the service
            # cannot see via its idempotency check (because source's
            # status is still "Projected", and the idempotency clause
            # only fires when status == "Credit").
            _insert_payback_directly(
                source, seed_periods[1],
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                category_id=seed_user["categories"]["Payback"].id,
            )
            db.session.commit()
            source_id = source.id

        # The pre-seed leaves the system in a state that mark_as_credit
        # naturally cannot reach via its own service path; that's the
        # whole point -- the route's IntegrityError catch is the
        # backstop.
        resp = auth_client.post(f"/transactions/{source_id}/mark-credit")
        assert resp.status_code == 200, (
            f"Expected idempotent 200, got {resp.status_code}: "
            f"{resp.data[:200]!r}"
        )
        assert resp.headers.get("HX-Trigger") == "gridRefresh"

        # Active payback count remains 1 -- the duplicate INSERT was
        # rolled back.
        with app.app_context():
            active = (
                db.session.query(Transaction)
                .filter_by(
                    credit_payback_for_id=source_id, is_deleted=False,
                )
                .count()
            )
            assert active == 1

    def test_other_integrity_errors_still_return_400(
        self, app, db, auth_client, seed_user, seed_periods,
    ):
        """Non-credit-payback IntegrityErrors do not silently 200.

        Patches ``credit_workflow.mark_as_credit`` to raise an
        ``IntegrityError`` whose ``orig.diag.constraint_name`` is a
        different name -- the route's discriminator must reject it
        and surface the standard 400 response so unrelated FK or
        check-constraint failures stay visible.
        """
        with app.app_context():
            source = _make_projected_expense(seed_user, seed_periods)
            db.session.commit()
            source_id = source.id

        # Build an IntegrityError that names a different constraint;
        # the route must NOT treat it as idempotent success.
        class _FakeDiag:  # pylint: disable=too-few-public-methods
            constraint_name = "ck_some_unrelated_constraint"

        class _FakeOrig(Exception):
            diag = _FakeDiag()

        forged = IntegrityError(
            "stmt", {}, _FakeOrig("forged-other-violation"),
        )

        def _raise_other_integrity_error(*_args, **_kwargs):
            raise forged

        with patch(
            "app.routes.transactions.mutations.credit_workflow.mark_as_credit",
            _raise_other_integrity_error,
        ):
            resp = auth_client.post(f"/transactions/{source_id}/mark-credit")
        assert resp.status_code == 400, (
            f"Non-credit-payback IntegrityError must surface as 400, "
            f"got {resp.status_code}: {resp.data[:200]!r}"
        )
