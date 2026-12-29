"""Template route tests: archiving a definition and its projected rows, bringing it back, and
deleting it for good, which a definition holding a settled row or named by a merchant rule is
archived instead, and moving one a merchant rule names, whose answer goes on naming it.
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.account import Account
from app.models.merchant import Merchant
from app.models.merchant_rule import MerchantRule
from app.models.ref import Status
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.utils.archive_helpers import HeldMovements
from app.utils.db_errors import sqlstate_of
from app.services import recurrence_engine, transaction_service
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.planned_and_spent import planned_and_spent
from app.services.row_valuation import settled_figure
from app.services.statement_match import file_new_swipes
from app.utils.dates import display_today
from tests._events import paid, purchases_of
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import (
    all_periods,
    create_account_of_type,
    generate_row_of,
    last_covered_day,
    make_income_template,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_routes._priced_items import priced_template

from ._helpers import _create_other_user_with_template


#: Whose statement the answer is given on: Checking's own, or a card's, whose
#: spending is budgeted in Checking's envelopes (task#5051).
_EITHER_STATEMENT = pytest.mark.parametrize("on_a_card", [False, True])


def _statement_account_id(seed_user, on_a_card):
    """Return the account whose merchant answers with the definition."""
    if not on_a_card:
        return seed_user["account"].id
    return create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("0.00"),
    ).id


# ── Archive Tests ────────────────────────────────────────────────────


class TestTemplateArchive:
    """Tests for POST /templates/<id>/archive."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_archive_and_soft_deletes(self, app, auth_client, seed_user):
        """POST /templates/<id>/archive archives template and soft-deletes projected txns."""
        with app.app_context():
            template = priced_template(seed_user, cadence=EVERY_PERIOD)

            # Generate projected transactions.
            scenario = seed_user["scenario"]
            periods = all_periods(seed_user["user"].id)
            recurrence_engine.generate_for_template(template, GenerationSchedule.for_period_ids(
                BalanceContext.build(template.user_id), {p.id for p in periods},
            ), scenario.id)
            db.session.commit()

            txn_count = db.session.query(Transaction).filter_by(
                template_id=template.id, is_deleted=False,
            ).count()
            # every_period pattern generates 1 transaction per period; 10 seeded periods.
            assert txn_count == 10

            resp = auth_client.post(
                f"/templates/{template.id}/archive",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"archived" in resp.data

            db.session.refresh(template)
            assert template.is_active is False

            # All projected transactions should be soft-deleted.
            remaining = db.session.query(Transaction).filter_by(
                template_id=template.id, is_deleted=False,
            ).count()
            assert remaining == 0

    def test_archive_template_idor(self, app, auth_client):
        """POST /templates/<id>/archive for another user's template returns 404 (security)."""
        with app.app_context():
            other = _create_other_user_with_template()

            resp = auth_client.post(
                f"/templates/{other['template'].id}/archive",
                follow_redirects=True,
            )
            assert resp.status_code == 404

            # Verify template still active.
            db.session.refresh(other["template"])
            assert other["template"].is_active is True

    def test_archive_nonexistent_template(self, app, auth_client):
        """POST /templates/999999/archive for missing template returns 404 (security)."""
        with app.app_context():
            resp = auth_client.post(
                "/templates/999999/archive",
                follow_redirects=True,
            )
            assert resp.status_code == 404


# ── Unarchive Tests ──────────────────────────────────────────────────


class TestTemplateUnarchive:
    """Tests for POST /templates/<id>/unarchive."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_unarchive_restores_transactions(self, app, auth_client, seed_user):
        """POST /templates/<id>/unarchive restores soft-deleted txns."""
        with app.app_context():
            template = priced_template(seed_user, cadence=EVERY_PERIOD)

            # Generate and then delete.
            scenario = seed_user["scenario"]
            periods = all_periods(seed_user["user"].id)
            recurrence_engine.generate_for_template(template, GenerationSchedule.for_period_ids(
                BalanceContext.build(template.user_id), {p.id for p in periods},
            ), scenario.id)
            db.session.commit()

            # Archive via the archive route.
            auth_client.post(f"/templates/{template.id}/archive")

            db.session.refresh(template)
            assert template.is_active is False

            # Now unarchive.
            resp = auth_client.post(
                f"/templates/{template.id}/unarchive",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"unarchived" in resp.data

            db.session.refresh(template)
            assert template.is_active is True

            # Transactions should be restored: every_period generates 1 per period,
            # seed_periods_today creates 10 biweekly periods
            active_txns = db.session.query(Transaction).filter_by(
                template_id=template.id, is_deleted=False,
            ).count()
            assert active_txns == 10

    def test_unarchive_template_idor(self, app, auth_client):
        """POST /templates/<id>/unarchive for another user's template returns 404 (security)."""
        with app.app_context():
            other = _create_other_user_with_template()

            resp = auth_client.post(
                f"/templates/{other['template'].id}/unarchive",
                follow_redirects=True,
            )
            assert resp.status_code == 404


# ── Hard Delete Tests (5A.5-2) ─────────────────────────────────────


class TestTemplateHardDelete:
    """Tests for POST /templates/<id>/hard-delete (permanent deletion)."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_hard_delete_template_no_history(self, app, auth_client, seed_user):
        """C-5A.5-11: Template with only Projected txns is permanently deleted."""
        with app.app_context():
            template = priced_template(seed_user, cadence=EVERY_PERIOD)

            # Generate projected transactions.
            scenario = seed_user["scenario"]
            periods = all_periods(seed_user["user"].id)
            recurrence_engine.generate_for_template(template, GenerationSchedule.for_period_ids(
                BalanceContext.build(template.user_id), {p.id for p in periods},
            ), scenario.id)
            db.session.commit()

            template_id = template.id
            txn_count = db.session.query(Transaction).filter_by(
                template_id=template_id,
            ).count()
            assert txn_count == 10

            resp = auth_client.post(
                f"/templates/{template_id}/hard-delete",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"permanently deleted" in resp.data

            # Template is gone.
            assert db.session.get(TransactionTemplate, template_id) is None

            # All linked transactions are gone.
            remaining = db.session.query(Transaction).filter_by(
                template_id=template_id,
            ).count()
            assert remaining == 0

    def test_hard_delete_template_no_transactions(self, app, auth_client, seed_user):
        """C-5A.5-11b: Template with zero transactions is permanently deleted."""
        with app.app_context():
            template = priced_template(seed_user)
            template_id = template.id

            resp = auth_client.post(
                f"/templates/{template_id}/hard-delete",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"permanently deleted" in resp.data
            assert db.session.get(TransactionTemplate, template_id) is None

    @pytest.mark.usefixtures("seed_periods_today")
    @_EITHER_STATEMENT
    def test_an_envelope_a_merchants_answer_names_moves_and_the_answer_follows(
        self, app, auth_client, seed_user, on_a_card,
    ):
        """The move is taken, and the next import files into the envelope where it now is.

        step#5116, a recorded Decision of 2026-12-29.  This door refused the
        move from plan step ``bank_import:X-gd-2`` until then, because an
        answer reached envelopes on Checking and its cards alone, so a move to
        a second account switched the answer off with nothing said.  An answer
        reaches an envelope on any active account now.

        $180.00 of the $500.00 planned is spent, leaving $320.00.
        """
        with app.app_context():
            (paycheck,) = [
                period for period in all_periods(seed_user["user"].id)
                if period.start_date <= display_today() <= last_covered_day(period)
            ]
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00", is_envelope=True,
                period=paycheck,
            )
            elsewhere = create_account_of_type(
                seed_user, db.session, "Checking", "Second Checking",
                anchor_balance=Decimal("900.00"),
            )
            statement_account = db.session.get(
                Account, _statement_account_id(seed_user, on_a_card),
            )
            a_rule(
                seed_user, "Food Lion", template_id=envelope.template_id,
                account=statement_account,
            )
            db.session.commit()

            resp = auth_client.post(
                f"/templates/{envelope.template_id}",
                data={"account_id": str(elsewhere.id)},
                follow_redirects=True,
            )

            assert resp.status_code == 200
            assert b"cannot be moved" not in resp.data
            db.session.expire_all()
            assert envelope.template.newest_account_id == elsewhere.id
            assert envelope.account_id == elsewhere.id

            statement = an_import(seed_user, statement_account)
            a_bank_line(
                seed_user, statement, amount="-180.00", posted_on=display_today(),
                merchant="Food Lion",
            )
            db.session.commit()
            filing = file_new_swipes(a_scope(seed_user, statement_account), statement.id)
            db.session.commit()

            assert filing.filed_count == 1
            (bought,) = purchases_of(envelope)
            assert bought.side.account_id == statement_account.id
            assert planned_and_spent(envelope, Decimal("500.00")).left == Decimal("320.00")

    def test_moving_a_template_no_rule_names_still_works(
        self, app, auth_client, seed_user,
    ):
        """An ordinary edit the form offers: no answer names the template, and it moves."""
        with app.app_context():
            template = priced_template(seed_user)
            template_id = template.id
            elsewhere = Account(
                user_id=seed_user["user"].id,
                name="Second Checking",
                account_type_id=seed_user["account"].account_type_id,
            )
            db.session.add(elsewhere)
            db.session.commit()
            target = elsewhere.id

            resp = auth_client.post(
                f"/templates/{template_id}",
                data={"account_id": str(target)},
                follow_redirects=True,
            )

            assert resp.status_code == 200
            db.session.expire_all()
            assert db.session.get(
                TransactionTemplate, template_id,
            ).newest_account_id == target

    @_EITHER_STATEMENT
    def test_hard_delete_template_a_merchant_rule_names_is_archived(
        self, app, auth_client, seed_user, on_a_card,
    ):
        """A stated answer is not collateral of deleting the row it names.

        Plan step ``bank_import:X-gd-2``.  ``fk_merchant_rules_template_owner``
        is ON DELETE CASCADE, and this door gated only on settled TRANSACTIONS
        -- so permanently deleting a template destroyed every standing merchant
        rule filing into it, under a flash that mentioned only the template.
        Ruling **R-GS** is what makes it matter rather than untidy: a rule row
        is never un-stated by its owner, so a silent cascade was the only way
        one could vanish at all.

        Measured on the developer's dev database 2026-08-26: 16 of 29 rules
        name a template, and template 19 (`Clothes`) carried a rule and ZERO
        settled transactions -- so the permanent arm was live on it.  Found by
        three adversarial reviews the same day; the category twin of this door
        was already closed and this one was not.
        """
        with app.app_context():
            template = priced_template(seed_user)
            template_id = template.id
            statement_id = _statement_account_id(seed_user, on_a_card)
            merchant = Merchant(account_id=statement_id, name="Food Lion")
            db.session.add(merchant)
            db.session.flush()
            rule = MerchantRule(
                user_id=seed_user["user"].id,
                account_id=statement_id,
                merchant_id=merchant.id,
                template_id=template_id,
                never_a_purchase=False,
            )
            db.session.add(rule)
            db.session.commit()
            rule_id = rule.id

            resp = auth_client.post(
                f"/templates/{template_id}/hard-delete",
                follow_redirects=True,
            )

            assert resp.status_code == 200
            # The sentence names the REASON.  Saying "has payment history" for
            # a template whose only usage is a rule is the screens-stating-what-
            # is-false defect this arc keeps closing.
            assert b"where a merchant" in resp.data
            assert b"payment history" not in resp.data
            surviving = db.session.get(TransactionTemplate, template_id)
            assert surviving is not None
            assert surviving.is_active is False
            assert db.session.get(MerchantRule, rule_id) is not None

    @pytest.mark.usefixtures("seed_periods_today")
    def test_hard_delete_template_with_history(self, app, auth_client, seed_user):
        """C-5A.5-12: Template with Paid txn is blocked and archived instead."""
        with app.app_context():
            template = priced_template(seed_user, cadence=EVERY_PERIOD)

            scenario = seed_user["scenario"]
            periods_list = all_periods(seed_user["user"].id)
            recurrence_engine.generate_for_template(template, GenerationSchedule.for_period_ids(
                BalanceContext.build(template.user_id), {p.id for p in periods_list},
            ), scenario.id)
            db.session.commit()

            # Mark one transaction as Paid.
            txn = db.session.query(Transaction).filter_by(
                template_id=template.id,
            ).first()
            paid(txn)
            db.session.commit()

            resp = auth_client.post(
                f"/templates/{template.id}/hard-delete",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"has payment history" in resp.data
            assert b"archived instead" in resp.data

            # Template still exists but is archived.
            db.session.refresh(template)
            assert template.is_active is False

            # The Paid transaction is untouched.
            paid_status = db.session.query(Status).filter_by(name="Paid").one()
            db.session.refresh(txn)
            assert txn.status_id == paid_status.id
            assert txn.is_deleted is False

            # Projected transactions are soft-deleted.
            projected_status = db.session.query(Status).filter_by(name="Projected").one()
            projected_remaining = db.session.query(Transaction).filter(
                Transaction.template_id == template.id,
                Transaction.status_id == projected_status.id,
                Transaction.is_deleted.is_(False),
            ).count()
            assert projected_remaining == 0

    @pytest.mark.usefixtures("seed_periods_today")
    def test_hard_delete_template_with_history_already_archived(self, app, auth_client, seed_user):
        """C-5A.5-12b: Already-archived template with Paid history stays archived without
        re-archiving.
        """
        with app.app_context():
            template = priced_template(seed_user, cadence=EVERY_PERIOD)

            scenario = seed_user["scenario"]
            periods_list = all_periods(seed_user["user"].id)
            recurrence_engine.generate_for_template(template, GenerationSchedule.for_period_ids(
                BalanceContext.build(template.user_id), {p.id for p in periods_list},
            ), scenario.id)
            db.session.commit()

            # Mark one transaction as Paid.
            txn = db.session.query(Transaction).filter_by(
                template_id=template.id,
            ).first()
            paid(txn)

            # Pre-archive the template.
            template.archive(display_today())
            db.session.commit()

            resp = auth_client.post(
                f"/templates/{template.id}/hard-delete",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"has payment history" in resp.data

            # Template still exists, still archived.
            db.session.refresh(template)
            assert template.is_active is False

    @pytest.mark.usefixtures("seed_periods_today")
    def test_hard_delete_template_already_archived(self, app, auth_client, seed_user):
        """C-5A.5-13: Pre-archived template with no history is permanently deleted."""
        with app.app_context():
            template = priced_template(seed_user, cadence=EVERY_PERIOD)

            scenario = seed_user["scenario"]
            periods_list = all_periods(seed_user["user"].id)
            recurrence_engine.generate_for_template(template, GenerationSchedule.for_period_ids(
                BalanceContext.build(template.user_id), {p.id for p in periods_list},
            ), scenario.id)
            db.session.commit()

            # Pre-archive via route (soft-deletes projected txns).
            auth_client.post(f"/templates/{template.id}/archive")
            db.session.refresh(template)
            assert template.is_active is False

            template_id = template.id

            resp = auth_client.post(
                f"/templates/{template_id}/hard-delete",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"permanently deleted" in resp.data

            # Template and all transactions are gone.
            assert db.session.get(TransactionTemplate, template_id) is None
            remaining = db.session.query(Transaction).filter_by(
                template_id=template_id,
            ).count()
            assert remaining == 0

    def test_hard_delete_template_idor(self, app, auth_client):
        """C-5A.5-14: Hard-deleting another user's template returns 404 (security)."""
        with app.app_context():
            other = _create_other_user_with_template()
            other_id = other["template"].id

            resp = auth_client.post(
                f"/templates/{other_id}/hard-delete",
                follow_redirects=True,
            )
            assert resp.status_code == 404

            # Other user's template still exists.
            assert db.session.get(TransactionTemplate, other_id) is not None

    def test_hard_delete_template_received_income_blocked(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """C21-1: An income template with a RECEIVED paycheck is archived, not deleted.

        End-to-end proof of the CRIT-05 fix.  Pre-fix:
        ``template_has_paid_history`` enumerated ``[DONE, SETTLED]``
        by ID and silently omitted ``RECEIVED`` -- the status every
        income paycheck is given on mark-done
        (``transactions.py:534-535``: ``if txn.is_income: status_id =
        ref_cache.status_id(StatusEnum.RECEIVED)``).  The guard fell
        through and the route at ``templates.py:615-618`` then
        permanently destroyed the paycheck while flashing "permanently
        deleted."  Post-fix the predicate filters on
        ``Status.is_settled`` (RECEIVED carries
        ``is_settled=True``), the guard fires correctly, and the
        archive-fallback runs.  Assertions cover all three observable
        post-conditions: template archived (not deleted), RECEIVED
        paycheck still present and untouched, and the flash text
        accurately says "archived instead" rather than the misleading
        "permanently deleted."
        """
        with app.app_context():
            received_status = db.session.query(Status).filter_by(name="Received").one()

            # The definition's own row, settled the way Mark Paid settles an
            # income row -- RECEIVED, its record at the plan (plan step
            # balance:X-cf-4).
            template = make_income_template(
                db.session, seed_user, amount="2000.00",
                name="Biweekly Paycheck", category_key="Salary",
            )
            paycheck = generate_row_of(template, seed_periods_today[0])
            transaction_service.settle_transaction(paycheck)
            db.session.commit()

            template_id = template.id
            paycheck_id = paycheck.id

            resp = auth_client.post(
                f"/templates/{template_id}/hard-delete",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"archived instead" in resp.data
            # C21-8: the success "permanently deleted" flash must NOT
            # have fired.  The archive-fallback's own message
            # legitimately contains the substring "permanently deleted"
            # ("cannot be permanently deleted"), so check the literal
            # success-flash format instead.  Pre-fix the route would
            # have rendered exactly this success string while destroying
            # the paycheck.
            assert (
                b"Recurring transaction 'Biweekly Paycheck' permanently deleted"
                not in resp.data
            )

            # Template archived, not deleted.
            db.session.refresh(template)
            assert template.is_active is False
            assert db.session.get(TransactionTemplate, template_id) is not None

            # RECEIVED paycheck preserved with original amount and status.
            refreshed = db.session.get(Transaction, paycheck_id)
            assert refreshed is not None
            assert refreshed.status_id == received_status.id
            assert refreshed.is_deleted is False
            # Hand-verified: original actual_amount of $2000.00 is intact
            # (Decimal from string per coding standards).
            assert settled_figure(refreshed) == Decimal("2000.00")

    def test_hard_delete_template_bulk_delete_cannot_take_a_settled_row(
        self, app, auth_client, seed_user, seed_periods_today, monkeypatch,
    ):
        """C21-5: Even if the predicate is bypassed, a settled row is not destroyed.

        Defense in depth (CRIT-05 / E-22): the predicate fix above
        catches every settled status, but the destructive route is
        constrained additionally to ``Status.is_settled = False`` rows
        so a future regression of the predicate, a race window between
        the guard and the delete, or a different caller that bypasses
        the guard cannot physically destroy settled financial history.
        This test forces the bypass scenario by monkey-patching
        ``template_has_paid_history`` to return False even when a
        RECEIVED row exists, then asserts the post-condition.

        **The post-condition is the DATABASE's since the one-definition
        cutover** (plan step ``balance:X-bi-7d-2``, ruling **R-BAL20**).
        ``Transaction.template_id`` was ``ON DELETE SET NULL``, so the
        surviving RECEIVED row lost its link and stood as a zero-link row
        with its money intact; ``template_id`` is NOT NULL (step#1034's
        ``b7bf7238c785``, in place of ``ck_transactions_one_pricing_link``)
        and the key is ``RESTRICT`` now, so the definition cannot go while a
        row names it: the ORM nulls the survivor's link ahead of the parent
        delete, the NOT NULL refuses that statement, and the WHOLE act
        rolls back -- the settled row keeps its definition, the Projected
        row the bulk statement had deleted comes back, and the definition
        stands.  A raw ``IntegrityError`` rather than a designed refusal,
        because the guard this test bypasses is the designed one (the
        ``hard_delete_template`` docstring).
        """
        with app.app_context():
            # Mix: one RECEIVED + one Projected row of the same income
            # definition -- the engine's rows in two paychecks, the first
            # settled the way Mark Paid settles it (plan step balance:X-cf-4).
            received_status = db.session.query(Status).filter_by(name="Received").one()

            template = make_income_template(
                db.session, seed_user, amount="1500.00",
                name="Paycheck Bypass Scenario", category_key="Salary",
            )
            received_paycheck = generate_row_of(template, seed_periods_today[0])
            transaction_service.settle_transaction(received_paycheck)
            projected_paycheck = generate_row_of(template, seed_periods_today[1])
            db.session.commit()

            template_id = template.id
            received_id = received_paycheck.id
            projected_id = projected_paycheck.id

            # Force the bypass: predicate lies and says "no history."
            monkeypatch.setattr(
                "app.routes.templates.crud.archive_helpers.template_has_paid_history",
                lambda _template_id: False,
            )
            # ...and so does plan step credit_card:CC-5-4a-4's held-movements
            # check, which the RECEIVED row's own payment would otherwise
            # answer first (archiving before the database is reached).  Both
            # switched off, so the database's refusal is still what this
            # grades -- rule-5 re-expression, developer-confirmed 2026-09-23.
            monkeypatch.setattr(
                "app.routes.templates.crud.archive_helpers.template_holding_movements",
                lambda _template_id: HeldMovements(
                    purchase=False, live_rows=0,
                ),
            )

            with pytest.raises(IntegrityError) as exc:
                auth_client.post(
                    f"/templates/{template_id}/hard-delete",
                    follow_redirects=True,
                )
            # A NOT NULL names no constraint in its error: SQLSTATE and column.
            assert sqlstate_of(exc.value) == "23502", sqlstate_of(exc.value)
            assert 'null value in column "template_id"' in str(exc.value)
            db.session.rollback()
            db.session.expire_all()

            # Settled row SURVIVES, its definition and its money intact.
            surviving = db.session.get(Transaction, received_id)
            assert surviving is not None
            assert surviving.template_id == template_id
            assert surviving.status_id == received_status.id
            assert surviving.is_deleted is False
            assert settled_figure(surviving) == Decimal("1500.00")

            # The act rolled back WHOLE: the Projected row and the
            # definition stand too.
            assert db.session.get(Transaction, projected_id) is not None
            assert db.session.get(TransactionTemplate, template_id) is not None

    def test_list_separates_active_and_archived(self, app, auth_client, seed_user):
        """C-5A.5-15: List page shows active and archived in separate sections."""
        with app.app_context():
            priced_template(
                seed_user, name="Active One", amount="100.00", cadence=EVERY_PERIOD,
            )
            priced_template(
                seed_user, name="Active Two", amount="200.00", cadence=EVERY_PERIOD,
            )
            archived = priced_template(
                seed_user, name="Archived One", amount="300.00", cadence=EVERY_PERIOD,
            )
            archived.archive(display_today())
            db.session.commit()

            resp = auth_client.get("/templates")
            assert resp.status_code == 200
            html = resp.data.decode()

            # Active templates appear in the main table.
            assert "Active One" in html
            assert "Active Two" in html

            # Archived section exists with count indicator.
            assert "Archived (1)" in html
            assert "Archived One" in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_archive_label_in_flash(self, app, auth_client, seed_user):
        """C-5A.5-16: Archive flash message says 'archived' not 'deactivated'."""
        with app.app_context():
            template = priced_template(seed_user, cadence=EVERY_PERIOD)

            scenario = seed_user["scenario"]
            periods_list = all_periods(seed_user["user"].id)
            recurrence_engine.generate_for_template(template, GenerationSchedule.for_period_ids(
                BalanceContext.build(template.user_id), {p.id for p in periods_list},
            ), scenario.id)
            db.session.commit()

            resp = auth_client.post(
                f"/templates/{template.id}/archive",
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"archived" in resp.data
            # Must NOT contain the old terminology.
            assert b"deactivated" not in resp.data
