"""The cache itself and the statuses it resolves: status IDs, the app factory's eager-init gate,
the Status model's boolean columns and what they decide (a row's effective amount, the grid's
Paid label), and the package's re-exported surface.
"""

from decimal import Decimal

import pytest
import sqlalchemy.exc

from app.extensions import db
from app import create_app, ref_cache, ref_loader
from app.ref_cache import _accessors, _recurrence
from app.enums import (
    AcctCategoryEnum,
    AcctTypeEnum,
    LeftoverAnswerEnum,
    LoanAnchorSourceEnum,
    RecurrenceUnitEnum,
    StatusEnum,
    TxnTypeEnum,
)
from app.models.ref import Status, TransactionType
from app.services.cash_ledger import contributions_by_key
from app.services.row_valuation import settled_contribution
from tests._empty import EMPTY_LIST
from tests._events import paid
from tests._test_helpers import (
    amount_basis_for,
    one_off_row_of,
    priced_alone,
)


class TestRefCacheStatuses:
    """Tests for ref_cache status ID resolution."""

    def test_ref_cache_loads_all_statuses(self, app):
        """ref_cache.status_id() returns an integer for every StatusEnum member."""
        with app.app_context():
            for member in StatusEnum:
                result = ref_cache.status_id(member)
                assert isinstance(result, int), (
                    f"status_id({member.name}) returned {type(result)}, expected int"
                )

    def test_ref_cache_loads_all_txn_types(self, app):
        """ref_cache.txn_type_id() returns an integer for every TxnTypeEnum member."""
        with app.app_context():
            for member in TxnTypeEnum:
                result = ref_cache.txn_type_id(member)
                assert isinstance(result, int), (
                    f"txn_type_id({member.name}) returned {type(result)}, expected int"
                )

    def test_ref_cache_fails_on_missing_status(self, app):
        """ref_loader.load() raises RuntimeError when a status row is missing."""
        with app.app_context():
            # Delete one status row to trigger the failure.
            projected = (
                db.session.query(Status)
                .filter_by(name="Projected")
                .one()
            )
            db.session.delete(projected)
            db.session.flush()

            with pytest.raises(RuntimeError, match="Projected"):
                ref_loader.load(db.session)

            # Roll back so other tests aren't affected.
            db.session.rollback()

            # Re-init cache with all rows present.
            ref_loader.load(db.session)

    def test_a_refused_load_leaves_the_cache_as_it_was(self, app):
        """A load that raises changes nothing: every id is still the one held before it.

        The missing row is of the LAST table read, so every other table had been read when
        the load refused.  Each kind of answer is asked: an id, its member, and what a row
        says besides its name.
        """
        def answers():
            """Return what the cache answers now, one reader of each kind."""
            checking = ref_cache.acct_type_id(AcctTypeEnum.CHECKING)
            carries_over = ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER)
            return (
                {member: ref_cache.status_id(member) for member in StatusEnum},
                ref_cache.acct_category_member(
                    ref_cache.acct_category_id(AcctCategoryEnum.ASSET),
                ),
                ref_cache.acct_type_icon(checking),
                ref_cache.recurrence_unit_months(RecurrenceUnitEnum.YEAR),
                ref_cache.recurrence_unit_has_day_of_month(RecurrenceUnitEnum.MONTH),
                carries_over,
                ref_cache.leftover_answer_is_pooled(carries_over),
            )

        with app.app_context():
            before = answers()
            db.session.execute(sqlalchemy.text(
                "UPDATE ref.leftover_answers SET name = 'Renamed' WHERE name = 'Carries over'"
            ))

            with pytest.raises(RuntimeError, match="LeftoverAnswer.CARRIES_OVER"):
                ref_loader.load(db.session)

            assert answers() == before
            assert before[1:4] == (AcctCategoryEnum.ASSET, "bi-wallet2", 12)
            assert before[4] is True and before[6] is True

    def test_a_read_leaves_the_cache_as_it_was(self, app):
        """``ref_loader.read`` answers what the tables say now and changes no held id.

        The suite rests on it: each worker reads once, and every test starts on those rows.
        """
        with app.app_context():
            db.session.execute(sqlalchemy.text(
                "UPDATE ref.recurrence_units SET months_per_unit = 24 WHERE name = 'year'"
            ))

            rows, unavailable = ref_loader.read(db.session)

            assert unavailable == EMPTY_LIST
            assert rows.recurrence_unit_months[RecurrenceUnitEnum.YEAR] == 24
            assert ref_cache.recurrence_unit_months(RecurrenceUnitEnum.YEAR) == 12

    def test_init_records_unavailable_table_and_keeps_others_usable(self, app, monkeypatch):
        """A missing ref table is reported, skipped, and never fatal.

        Simulates the pre-migration bootstrap window by making the
        ``loan_anchor_sources`` read meet a REAL missing-table refusal
        (SQLSTATE 42P01): since plan step balance:X-dj the tolerance reads
        that code, so a forged error without it would be -- correctly --
        re-raised (ruling R-BAL211).  ``load()`` must: record that one table
        in its returned ``unavailable`` list, still load every other table,
        and leave the unavailable table's accessor raising ``KeyError`` (an
        empty map) rather than returning a wrong value.  ``create_app`` relies
        on a non-empty return here to skip Jinja-globals registration
        (``app/__init__.py``).
        """
        with app.app_context():
            # Patched on the proxy's CLASS (finding BAL-569): monkeypatch on
            # the process-lived ``db.session`` INSTANCE restores by writing
            # the bound method onto it, shadowing any later class-level
            # patch (``test_commit_helpers._spy_rollback`` says how).
            real_query = type(db.session).query

            def fake_query(session, model):
                if model.__name__ == "LoanAnchorSource":
                    session.execute(
                        sqlalchemy.text("SELECT 1 FROM ref.no_such_table_x_dj"),
                    )
                return real_query(session, model)

            monkeypatch.setattr(type(db.session), "query", fake_query)
            unavailable = ref_loader.load(db.session)

            # Only the failed table is reported unavailable.
            assert unavailable == ["loan_anchor_sources"]
            # Every other table still loaded and resolves normally.
            assert isinstance(ref_cache.status_id(StatusEnum.PROJECTED), int)
            # The unavailable table's accessor raises KeyError, not a wrong ID.
            with pytest.raises(KeyError):
                ref_cache.loan_anchor_source_id(LoanAnchorSourceEnum.ORIGINATION)

            # Restore a fully-populated cache so later tests are unaffected.
            monkeypatch.undo()
            ref_loader.load(db.session)


class TestCreateAppRefCacheGate:
    """``create_app``'s ``init_ref_cache`` flag gates the eager ref_cache init.

    Locks the deploy-ordering fix: the migration host
    (``scripts/init_database.py``) builds the app with ``init_ref_cache=False``
    so the strict ref_cache row-check does NOT fire on a pre-migration
    database.  ``ref_loader.load`` is fatal on a missing row in an existing ref
    table (a genuine seed/data drift), and a migration that ADDS rows to an
    existing ref table -- like Build-Order Step 3's ``income`` / ``expense``
    posting kinds and ``transaction`` source -- leaves those rows absent until
    the migration the host is about to run actually applies them.  Eager-initing
    there raised and aborted the deploy (rolled back by ``shekel-deploy``);
    skipping it lets the host run the seeding migrations.  Gunicorn, the dev
    server, and the test app keep the eager default (True).
    """

    def test_init_ref_cache_false_skips_ref_cache_init(self, monkeypatch):
        """``create_app(init_ref_cache=False)`` never calls ``ref_loader.load``.

        The migration host must build the app without the eager row-check so it
        can run the very migrations that seed the missing rows.  A spy on
        ``ref_loader.load`` must record zero calls.
        """
        calls = []
        monkeypatch.setattr(
            ref_loader, "load", lambda session: calls.append(session) or [],
        )
        create_app("testing", init_ref_cache=False)
        assert not calls

    def test_init_ref_cache_default_runs_ref_cache_init(self, monkeypatch):
        """``create_app()`` (the runtime default) eagerly calls ``ref_loader.load``.

        Gunicorn and the dev/test server rely on the eager init so the cache and
        the ref-id Jinja globals are ready before the first request.
        """
        calls = []
        monkeypatch.setattr(
            ref_loader, "load", lambda session: calls.append(session) or [],
        )
        create_app("testing")
        assert len(calls) == 1


class TestStatusBooleanColumns:
    """Tests for the boolean columns on the Status model."""

    def test_status_boolean_columns_correct(self, app):
        """All 4 statuses have the correct boolean column values.

        Expected:
          Projected:  settled=F, immutable=F, excludes=F
          Paid:       settled=T, immutable=T, excludes=F
          Received:   settled=T, immutable=T, excludes=F
          Cancelled:  settled=F, immutable=T, excludes=T

        **The matrix is TOTAL over the table, and it was not before.**  This
        looked each expected name up by ``filter_by(name=...).one()`` and never
        asked what ELSE the table held, so a status the seed no longer names --
        exactly what plan step **balance:X-am** does to ``Settled``, and
        step#1034 to ``Credit`` -- would
        have left it green while the row survived in every database.  A test
        for a DELETION that cannot see the deleted thing measures nothing
        (``lessons.md``).  The set comparison below is what grades the
        migration; the per-row loop grades the flags.
        """
        with app.app_context():
            expected = {
                "Projected": (False, False, False),
                "Paid": (True, True, False),
                "Received": (True, True, False),
                "Cancelled": (False, True, True),
            }
            seeded = {row.name for row in db.session.query(Status).all()}
            assert seeded == set(expected), (
                "ref.statuses does not hold exactly the expected rows: "
                f"unexpected {sorted(seeded - set(expected))}, "
                f"missing {sorted(set(expected) - seeded)}"
            )
            assert {member.value for member in StatusEnum} == set(expected), (
                "StatusEnum and ref.statuses name different sets -- "
                "ref_loader.load raises for a member with no row, and a row "
                "with no member is dead vocabulary nothing can reach"
            )
            for name, (settled, immutable, excludes) in expected.items():
                status = (
                    db.session.query(Status).filter_by(name=name).one()
                )
                assert status.is_settled == settled, (
                    f"{name}: is_settled={status.is_settled}, expected {settled}"
                )
                assert status.is_immutable == immutable, (
                    f"{name}: is_immutable={status.is_immutable}, expected {immutable}"
                )
                assert status.excludes_from_balance == excludes, (
                    f"{name}: excludes_from_balance={status.excludes_from_balance}, "
                    f"expected {excludes}"
                )


class TestEffectiveAmount:
    """Tests for Transaction.effective_amount with boolean status columns."""

    def test_effective_amount_returns_zero_for_excluded_status(self, app, seed_user, seed_periods):
        """effective_amount returns Decimal('0') for Cancelled status
        (excludes_from_balance=True).

        Asked of a Credit row until step#1034 took that status away
        (ruling#5810); Cancelled is the one carrying the flag.
        """
        with app.app_context():
            cancelled_id = ref_cache.status_id(StatusEnum.CANCELLED)
            expense_type = (
                db.session.query(TransactionType)
                .filter_by(name="Expense").one()
            )

            txn = one_off_row_of(
                seed_periods[0],
                name="Cancelled Expense",
                amount=Decimal("250.00"),
                user_id=seed_periods[0].user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=expense_type.id,
                category_id=seed_user["categories"]["Groceries"].id,
            )
            txn.status_id = cancelled_id
            db.session.flush()

            assert settled_contribution(txn) == Decimal("0")

    def test_effective_amount_uses_actual_for_settled_status(self, app, seed_user, seed_periods):
        """effective_amount returns actual_amount for Paid status
        (is_settled=True) when actual_amount is set.
        """
        with app.app_context():
            expense_type = (
                db.session.query(TransactionType)
                .filter_by(name="Expense").one()
            )

            txn = one_off_row_of(
                seed_periods[0],
                name="Paid Expense",
                amount=Decimal("500.00"),
                user_id=seed_periods[0].user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=expense_type.id,
                category_id=seed_user["categories"]["Rent"].id,
            )
            paid(txn, on=seed_periods[0].start_date, amount=Decimal("487.00"))

            assert settled_contribution(txn) == Decimal("487.00")

    def test_effective_amount_uses_the_plan_figure_for_projected(
        self, app, seed_user, seed_periods,
    ):
        """effective_amount returns the PLAN figure for Projected status.

        The row is a one-off since plan step balance:X-bi-7c, so its
        ``estimated_amount`` column is ``None`` and the figure is its
        definition's, resolved by amount rule 3 -- which is what the reader
        below asks and a raw column read would not.

        Asked of the AMOUNT MODEL since plan step X-bx: a Projected row has not
        settled, so what it contributes is
        :func:`~app.services.cash_ledger._amount_source._contribution_of` and never the
        settled-only accessor its two siblings above use.  Same figure, same
        rule; the accessor simply no longer answers for this row (**BAL-465**).
        It is asked of the set door, ``contributions_by_key``, with the row a
        set of one since step#4093 (ruling#4123).
        """
        with app.app_context():
            expense_type = (
                db.session.query(TransactionType)
                .filter_by(name="Expense").one()
            )

            txn = one_off_row_of(
                seed_periods[0],
                name="Projected Expense",
                amount=Decimal("500.00"),
                user_id=seed_periods[0].user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=expense_type.id,
                category_id=seed_user["categories"]["Rent"].id,
            )
            db.session.flush()

            assert priced_alone(
                contributions_by_key, txn, amount_basis_for(txn),
            ) == Decimal("500.00")


class TestGridShowsPaidNotDone:
    """Tests that the grid UI shows 'Paid' instead of 'Done'."""

    def test_grid_shows_paid_not_done(self, app, auth_client, seed_user,
                                      seed_periods):
        """The full-edit form for an expense shows 'Paid' button, not 'Done'.

        Verifies the template rename from Commit #1.
        """
        with app.app_context():
            expense_type = (
                db.session.query(TransactionType)
                .filter_by(name="Expense").one()
            )

            txn = one_off_row_of(
                seed_periods[0],
                name="Test Expense",
                amount=Decimal("100.00"),
                user_id=seed_periods[0].user_id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=expense_type.id,
                category_id=seed_user["categories"]["Rent"].id,
            )
            db.session.commit()

            resp = auth_client.get(f"/transactions/{txn.id}/full-edit")
            assert resp.status_code == 200

            html = resp.data.decode()
            # The mark-done button should say "Paid", not "Done".
            assert "Paid" in html
            # "Done" should not appear as a button label (it may appear
            # in other contexts like status dropdown options).
            assert "> Done<" not in html


class TestThePackageReExportsItsWholeSurface:
    """``app.ref_cache`` is a PACKAGE, and ``__all__`` is what callers get.

    Plan step **bank_import:X-f6e-1** split the flat module in two when a
    twenty-sixth reference table took it past pylint's 1,000-line ceiling.
    The split's whole guarantee is that no caller changed, and that rests on
    one hand-written re-export block in ``__init__.py``.

    **Nothing pinned that block, and two of the names it carries have no
    caller anywhere to raise an alarm** -- ``acct_type_icon`` and
    ``acct_type_max_term`` are measurably dead, 0 references in ``app/``,
    ``tests/``, ``scripts/`` or ``tools/``.  Dropping either from the block
    would leave the whole ~5,500-test suite green and ship the hole.  Found by
    an adversarial review of the split, 2026-08-23.
    """

    def test_every_accessor_the_package_defines_is_re_exported(self):
        """Derived from the module, never a hand-kept list.

        A hardcoded roster would catch a DROPPED name and miss an ADDED one --
        a twenty-seventh accessor written and never re-exported is exactly the
        same hole, arriving from the other direction.  Read over both accessor
        modules since the recurrence vocabulary's six moved to ``_recurrence``
        (a pure move at a merge of ``dev`` into plan step credit_card:CC-6).
        """
        defined = {
            name
            for module in (_accessors, _recurrence)
            for name, value in vars(module).items()
            if not name.startswith("_")
            and getattr(value, "__module__", None) == module.__name__
        }

        assert defined, "no accessors found -- the reflection is wrong"
        assert defined | {"AcctTypeMeta", "RefRows", "fill"} == set(ref_cache.__all__)
        for name in defined:
            assert hasattr(ref_cache, name), f"{name} is not re-exported"

    def test_the_two_dead_accessors_are_reachable(self):
        """Named because reflection would not miss them and a human would.

        These are the two the class docstring calls out.  They are asserted
        BY NAME so that the day someone deletes one -- which finding
        **N-341**'s step may well do -- this test says so out loud instead of
        adjusting silently along with the reflection above.
        """
        assert hasattr(ref_cache, "acct_type_icon")
        assert hasattr(ref_cache, "acct_type_max_term")

    def test_the_package_internal_seam_is_not_re_exported(self):
        """``cache`` and ``require_init`` are public to the package only.

        They are public names in a PRIVATE module: that is what lets
        ``_accessors`` read the cache by name without thirty-one
        ``protected-access`` disables, and ``shekel-private-module-import`` is
        what stops the world reaching them.  Exporting either here would undo
        that and hand callers a door onto the cache object itself.
        """
        assert "cache" not in ref_cache.__all__
        assert "require_init" not in ref_cache.__all__
        assert not hasattr(ref_cache, "cache")
        assert not hasattr(ref_cache, "require_init")
