"""Two writers at once leave one write and no payback, and the Credit route answers an
IntegrityError with the designed 400.

The writers are a Credit press, a CC-ticked purchase and a CC tick on an edit, each of which puts
money on the card rather than writing a payback since task#2929, task#2930 and task#3142.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services.entry_credit_workflow import sync_entry_payback
from app.utils.dates import display_today
from tests._cards import add_card
from tests._test_helpers import (
    generate_row_of,
    make_expense_template,
    open_books_before_the_first_assertion,
)

from ._helpers import (
    _make_projected_expense,
    _create_concurrent_user,
    _run_concurrent,
    _make_auth_client,
)


# ---------------------------------------------------------------------------
# Layer 2: the owner lock's serialisation of mark_as_credit
# ---------------------------------------------------------------------------


class TestMarkAsCreditTOCTOUPrevention:
    """Two Credit presses on one row put it on the card once.

    Since task#2929 the press writes no payback (ruling#2887,
    ruling#2888): it settles the row on the card, so what a race could double is
    the covering movement, and the owner lock is what keeps it single.  This
    class graded the payback until then; its sequential double press and its
    re-mark after a soft-deleted payback went with the payback, the double
    press re-graded in ``tests/test_services/test_credit_puts_the_row_on_the_card.py``.
    """

    def test_concurrent_mark_credit_yields_one_payment_on_the_card(self, app, db):
        """Two simultaneous /mark-credit POSTs end with ONE movement on the card.

        The request's owner write lock serialises the threads at the
        database level: the losing request's transaction waits for it
        before reading the row, then reads the winner's committed row, on
        the card, and the press changes nothing.  *Until task#2929
        the loser returned the winner's payback; until plan step
        ``balance:X-bn`` a ``FOR NO KEY UPDATE`` inside ``mark_as_credit``
        did the serialising.*
        """
        data = _create_concurrent_user(db.session)
        owner = {
            "scenario": data["scenario"],
            "account": data["account"],
            "categories": data["categories"],
            "user": data["user"],
        }
        card = add_card(owner)
        # Checking's books too open before any day the row could carry: the
        # seam grades the row's own day against them as well as the card's
        # (the user above opens checking today, after the row's date).
        open_books_before_the_first_assertion(db.session, data["account"])
        source = _make_projected_expense(
            seed_user=owner, seed_periods=data["periods"],
        )
        db.session.commit()
        card_id = card.id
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

        # Final-state invariant: one movement, on the card, and no payback.
        db.session.expire_all()
        movements = (
            db.session.query(TransactionEntry)
            .filter_by(transaction_id=source_id)
            .all()
        )
        assert [m.account_id for m in movements] == [card_id], (
            f"Expected one movement on the card, found {movements!r}"
        )
        assert db.session.query(Transaction).filter_by(
            credit_payback_for_id=source_id,
        ).count() == 0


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

    def test_concurrent_ticked_adds_both_go_on_the_card(self, app, db):
        """Two concurrent CC-ticked purchase POSTs both land on the card, and no payback is made.

        **The race this graded left the add route at task#2930.**
        It was two credit-flagged purchase POSTs whose ``sync_entry_payback``
        calls, unserialised, would each find no payback and insert one.  A
        ticked purchase goes ON the owner's card now (ruling#2888) and the
        add door syncs no payback, so the same two POSTs are graded for what
        they do now: both 200, both purchases on the card at their figures,
        and no payback.  The payback sync's race is reached only by an edit of
        an old flagged line until step#1034's re-plan converts them (the edit
        tick moves a purchase since task#3142), and the unique index
        above is still its backstop.  Two locks serialise the
        pair -- the request's owner lock (plan step ``balance:X-bn``) and the
        parent row's ``FOR NO KEY UPDATE`` the arrival trigger takes on every
        purchase INSERT (:mod:`app.deleted_row_infrastructure`, ruling
        **R-CC96**).
        """
        data = _create_concurrent_user(db.session)
        card = add_card({
            "scenario": data["scenario"],
            "account": data["account"],
            "categories": data["categories"],
            "user": data["user"],
        })
        # The threaded owner's envelope definition and its engine-generated
        # parent row; the owner dict has the shape the shared builder reads.
        template = make_expense_template(
            db.session, data, amount="400.00", name="Concurrent Tracked",
            category_key="Groceries", is_envelope=True,
        )
        txn = generate_row_of(template, data["periods"][0])
        db.session.commit()
        txn_id = txn.id
        card_id = card.id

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
        assert resp_a.status_code == 200, (
            f"Thread A status {resp_a.status_code}: {resp_a.data[:200]!r}"
        )
        assert resp_b.status_code == 200, (
            f"Thread B status {resp_b.status_code}: {resp_b.data[:200]!r}"
        )

        db.session.expire_all()
        assert db.session.query(Transaction).filter_by(
            credit_payback_for_id=txn_id,
        ).count() == 0
        entries = (
            db.session.query(TransactionEntry)
            .filter_by(transaction_id=txn_id)
            .all()
        )
        assert sorted(
            (entry.account_id, entry.amount, entry.is_credit) for entry in entries
        ) == [
            (card_id, Decimal("50.00"), False),
            (card_id, Decimal("75.00"), False),
        ]


    def test_concurrent_edit_ticks_move_both_onto_the_card(self, app, db):
        """Two tabs ticking CC on two purchases of one envelope move both onto the card, with no payback.

        The payback sync's race from task#2930 (the task's review,
        M2) was graded here while the edit door's tick flipped the old CC flag,
        so two PATCHes each ran the sync's create arm.  Since
        task#3142 the tick MOVES the purchase (ruling#2888), so neither
        moves the card total and the sync makes nothing.  The arrival
        trigger's parent-row lock fires on an INSERT or a re-parent, not on
        this UPDATE, so the request's owner lock (plan step ``balance:X-bn``)
        alone serialises the pair.  Graded as the OUTCOME: both purchases on
        the card, unflagged, and no payback.
        """
        data = _create_concurrent_user(db.session)
        card = add_card({
            "scenario": data["scenario"],
            "account": data["account"],
            "categories": data["categories"],
            "user": data["user"],
        })
        card_id = card.id
        template = make_expense_template(
            db.session, data, amount="400.00", name="Concurrent Tracked",
            category_key="Groceries", is_envelope=True,
        )
        txn = generate_row_of(template, data["periods"][0])
        db.session.commit()
        txn_id = txn.id
        client = _make_auth_client(
            app, "c19-concurrent@shekel.local", "c19concurrent",
        )
        today_iso = display_today().isoformat()
        for amount in ("50.00", "75.00"):
            assert client.post(
                f"/transactions/{txn_id}/entries",
                data={
                    "amount": amount, "description": "Concurrent purchase",
                    "purchased_on": today_iso,
                },
            ).status_code == 200
        first, second = sorted(
            entry.id for entry in db.session.query(TransactionEntry).filter_by(
                transaction_id=txn_id,
            )
        )

        def _tick(entry_id):
            return client.patch(
                f"/transactions/{txn_id}/entries/{entry_id}",
                data={"is_credit": "true", "tick_drawn": "true"},
            )

        resp_a, resp_b, err_a, err_b = _run_concurrent(
            app, lambda: _tick(first), lambda: _tick(second),
        )

        assert err_a is None, f"Thread A errored: {err_a!r}"
        assert err_b is None, f"Thread B errored: {err_b!r}"
        assert (resp_a.status_code, resp_b.status_code) == (200, 200)
        db.session.expire_all()
        assert db.session.query(Transaction).filter_by(
            credit_payback_for_id=txn_id,
        ).count() == 0
        assert sorted(
            (entry.account_id, entry.amount, entry.is_credit)
            for entry in db.session.query(TransactionEntry)
            .filter_by(transaction_id=txn_id)
        ) == [
            (card_id, Decimal("50.00"), False),
            (card_id, Decimal("75.00"), False),
        ]


# ---------------------------------------------------------------------------
# Layer 3: Route-level IntegrityError catch
# ---------------------------------------------------------------------------


class TestMarkCreditRouteIntegrityErrorCatch:
    """The mark_credit route answers an IntegrityError with the designed 400.

    It converted the partial-unique-index violation into an idempotent 200
    until task#2929, when the press stopped writing a payback and
    the arm had nothing left to catch; that test went with the arm.
    """

    def test_other_integrity_errors_still_return_400(
        self, app, db, auth_client, seed_user, seed_periods,
    ):
        """Non-credit-payback IntegrityErrors do not silently 200.

        Patches ``transaction_service.mark_as_credit`` to raise an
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
            "app.routes.transactions.credit.transaction_service.mark_as_credit",
            _raise_other_integrity_error,
        ):
            resp = auth_client.post(f"/transactions/{source_id}/mark-credit")
        assert resp.status_code == 400, (
            f"Non-credit-payback IntegrityError must surface as 400, "
            f"got {resp.status_code}: {resp.data[:200]!r}"
        )
