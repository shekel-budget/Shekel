"""Migration ``b7bf7238c785``: the old Credit shape's columns go.

And every row names a definition and a due date.  step#1034's third migration
(task#5587, ruling#5811).  Its upgrade drops
``transaction_entries.is_credit`` and ``credit_payback_id`` and
``transactions.credit_payback_for_id`` with every check, key and index naming
them, makes ``template_id`` and ``due_date`` NOT NULL in place of the three
CHECKs that said so, and deletes each "Credit Card: Payback" category nothing
uses.  The cases read head's catalog, drive the downgrade and the upgrade
against the catalog ``078c307c3932`` left (read off a production-derived copy
at that revision, 2026-12-22), fire each refusal on the state it names, and
grade the category's keep-rule once per table whose key would lose a row or a
link if it were missed.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from tests._legacy_credit import PAYBACK_GROUP, PAYBACK_ITEM, plant_old_credit
from tests._test_helpers import (
    add_txn,
    create_savings_account,
    generate_transfer_of,
    load_migration_module,
    make_expense_template,
    make_transfer_template,
    run_migration_callable,
)

M = load_migration_module("b7bf7238c785_every_row_names_a_definition_and_a_due_date.py")

_COLUMNS = {
    "transactions": ("credit_payback_for_id", "template_id", "due_date"),
    "transaction_entries": ("is_credit", "credit_payback_id"),
}

_CONSTRAINTS = (
    "ck_transaction_entries_card_purchase_clears_nowhere",
    "transaction_entries_credit_payback_id_fkey",
    "fk_transactions_credit_payback_for",
    "ck_transactions_one_pricing_link",
    "ck_transactions_template_row_needs_due_date",
    "ck_transactions_carry_names_a_definition",
)

_INDEXES = (
    "idx_transaction_entries_txn_credit",
    "uq_transactions_credit_payback_unique",
    "idx_transactions_credit_payback",
)

#: What ``078c307c3932`` left: each column (nullable, default), check, key
#: and index as PostgreSQL renders it.
_BELOW = {
    "columns": {
        "transaction_entries.credit_payback_id": ("YES", None),
        "transaction_entries.is_credit": ("NO", "false"),
        "transactions.credit_payback_for_id": ("YES", None),
        "transactions.due_date": ("YES", None),
        "transactions.template_id": ("YES", None),
    },
    "constraints": {
        "ck_transaction_entries_card_purchase_clears_nowhere": (
            "CHECK (((reconciled_by_id IS NULL) OR (is_credit IS FALSE)))"
        ),
        "ck_transactions_carry_names_a_definition": (
            "CHECK (((rolled_into_id IS NULL) OR (template_id IS NOT NULL)))"
        ),
        "ck_transactions_one_pricing_link": (
            "CHECK (((((template_id IS NOT NULL))::integer + "
            "((credit_payback_for_id IS NOT NULL))::integer) = 1))"
        ),
        "ck_transactions_template_row_needs_due_date": (
            "CHECK (((template_id IS NULL) OR (due_date IS NOT NULL)))"
        ),
        "fk_transactions_credit_payback_for": (
            "FOREIGN KEY (credit_payback_for_id) REFERENCES "
            "budget.transactions(id) ON DELETE RESTRICT"
        ),
        "transaction_entries_credit_payback_id_fkey": (
            "FOREIGN KEY (credit_payback_id) REFERENCES "
            "budget.transactions(id) ON DELETE SET NULL"
        ),
    },
    "indexes": {
        "idx_transaction_entries_txn_credit": (
            "CREATE INDEX idx_transaction_entries_txn_credit ON "
            "budget.transaction_entries USING btree (transaction_id, is_credit)"
        ),
        "idx_transactions_credit_payback": (
            "CREATE INDEX idx_transactions_credit_payback ON "
            "budget.transactions USING btree (credit_payback_for_id)"
        ),
        "uq_transactions_credit_payback_unique": (
            "CREATE UNIQUE INDEX uq_transactions_credit_payback_unique ON "
            "budget.transactions USING btree (credit_payback_for_id) WHERE "
            "((credit_payback_for_id IS NOT NULL) AND (is_deleted = false))"
        ),
    },
}

#: What the revision leaves: the two kept columns NOT NULL, nothing else.
_ABOVE = {
    "columns": {
        "transactions.due_date": ("NO", None),
        "transactions.template_id": ("NO", None),
    },
    "constraints": {},
    "indexes": {},
}

#: What head holds: the same, but that ``e5a91c7d3f28`` lets a due date be empty
#: (step#6536, ruling#6883).
_HEAD = {
    **_ABOVE,
    "columns": {**_ABOVE["columns"], "transactions.due_date": ("YES", None)},
}


def _catalog():
    """Return the columns, checks, keys and indexes the revision changes, as one value."""
    columns = {
        f"{table}.{column}": (nullable, default)
        for table, column, nullable, default in db.session.execute(text(
            "SELECT table_name, column_name, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'budget' "
            "AND ((table_name = 'transactions' AND column_name = ANY(:txn)) "
            "  OR (table_name = 'transaction_entries' AND column_name = ANY(:entry)))"
        ), {
            "txn": list(_COLUMNS["transactions"]),
            "entry": list(_COLUMNS["transaction_entries"]),
        })
    }
    constraints = dict(db.session.execute(text(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE connamespace = 'budget'::regnamespace AND conname = ANY(:names)"
    ), {"names": list(_CONSTRAINTS)}).all())
    indexes = dict(db.session.execute(text(
        "SELECT indexname, indexdef FROM pg_indexes "
        "WHERE schemaname = 'budget' AND indexname = ANY(:names)"
    ), {"names": list(_INDEXES)}).all())
    return {"columns": columns, "constraints": constraints, "indexes": indexes}


def _upgrade():
    """Run the shipped ``upgrade`` over the test's own database."""
    run_migration_callable(M.upgrade, db.session)


def _downgrade():
    """Run the shipped ``downgrade`` over the test's own database."""
    run_migration_callable(M.downgrade, db.session)


def _payback_category_id(seed_user):
    """The id of *seed_user*'s "Credit Card: Payback" category, or ``None``, by SQL."""
    return db.session.execute(text(
        "SELECT id FROM budget.categories "
        "WHERE user_id = :owner AND group_name = :group AND item_name = :item"
    ), {
        "owner": seed_user["user"].id, "group": PAYBACK_GROUP, "item": PAYBACK_ITEM,
    }).scalar_one_or_none()


def _category_count(seed_user):
    """How many categories *seed_user* holds, by SQL."""
    return db.session.execute(text(
        "SELECT count(*) FROM budget.categories WHERE user_id = :owner"
    ), {"owner": seed_user["user"].id}).scalar_one()


class TestTheRevision:
    """Where the revision sits in the chain."""

    def test_revision_and_down_revision(self):
        """It follows ``078c307c3932``, step#1034's second migration."""
        assert (M.revision, M.down_revision) == ("b7bf7238c785", "078c307c3932")


@pytest.mark.usefixtures("db")
class TestTheSchemaEachWay:
    """Head holds none of the old shape; the downgrade restores each piece; the upgrade drops it.

    ``db`` is requested for the test's own database, which the catalog is read
    from and the migration runs on.
    """

    def test_head_holds_none_of_the_old_shape(self, app):
        """The template is built at head: the definition NOT NULL, no flag, no link, no check."""
        with app.app_context():
            assert _catalog() == _HEAD

    def test_the_downgrade_restores_each_piece_and_the_upgrade_drops_it(self, app):
        """Down is ``078c307c3932``'s catalog, by name and definition; up drops it again."""
        with app.app_context():
            _downgrade()
            assert _catalog() == _BELOW
            _upgrade()
            assert _catalog() == _ABOVE


@pytest.mark.usefixtures("below_the_old_credit_drop")
class TestTheUpgradeRefuses:
    """Each state holding what the drops would lose refuses the upgrade, which writes nothing."""

    @staticmethod
    def _refused(match):
        """Drive the upgrade, assert *match* in its refusal, then that the schema is unchanged."""
        with pytest.raises(RuntimeError, match=match):
            _upgrade()
        db.session.rollback()
        assert _catalog() == _BELOW

    def test_a_row_naming_a_payback(self, app, seed_user, seed_periods):
        """A Credit row's payback, as the deleted writers stored it, is named by id."""
        with app.app_context():
            source = add_txn(
                db.session, seed_user, seed_periods[0], "Groceries", "800.00",
                due_date=seed_periods[0].start_date,
            )
            payback = plant_old_credit(source)
            db.session.commit()
            self._refused(
                r"^1 row\(s\) hold what b7bf7238c785 drops, so nothing was written: "
                rf"a row naming a payback \(budget\.transactions\) {payback.id}\.  "
            )

    def test_a_purchase_flagged_cc(self, app, seed_user, seed_periods):
        """A purchase carrying the flag alone, its payback gone, is named by id."""
        with app.app_context():
            envelope = add_txn(
                db.session, seed_user, seed_periods[0], "Groceries", "100.00",
                due_date=seed_periods[0].start_date,
            )
            db.session.commit()
            entry_id = db.session.execute(text(
                "INSERT INTO budget.transaction_entries "
                "  (transaction_id, account_id, user_id, owner_id, amount, "
                "   figure_source_id, description, purchased_on, is_credit) "
                "SELECT t.id, t.account_id, t.user_id, t.user_id, 12.34, "
                "  (SELECT id FROM ref.movement_figure_sources WHERE name = 'typed'), "
                "  'Kroger', p.start_date, true "
                "FROM budget.transactions t "
                "JOIN budget.pay_periods p ON p.id = t.pay_period_id "
                "WHERE t.id = :id RETURNING id"
            ), {"id": envelope.id}).scalar_one()
            db.session.commit()
            self._refused(
                r"^1 row\(s\) hold what b7bf7238c785 drops, so nothing was written: "
                rf"a purchase flagged CC \(budget\.transaction_entries\) {entry_id}\.  "
            )

    def test_with_neither_the_upgrade_runs(self, app, seed_user, seed_periods):
        """THE CONTROL: the same rows unflagged and unlinked, and the drops run."""
        with app.app_context():
            add_txn(
                db.session, seed_user, seed_periods[0], "Groceries", "800.00",
                due_date=seed_periods[0].start_date,
            )
            db.session.commit()
            _upgrade()
            assert _catalog() == _ABOVE


def _stage_transaction(seed_user, seed_periods, category_id):
    """A soft-deleted row naming *category_id*.

    Deleted, it still holds the key, which ``SET NULL`` would rewrite.
    """
    row = add_txn(
        db.session, seed_user, seed_periods[0], "Old payback", "45.00",
        due_date=seed_periods[0].start_date,
    )
    db.session.commit()
    db.session.execute(text(
        "UPDATE budget.transactions SET category_id = :cat, is_deleted = true "
        "WHERE id = :id"
    ), {"cat": category_id, "id": row.id})
    return "budget.transactions", "category_id", row.id


def _stage_template(seed_user, _seed_periods, category_id):
    """A definition naming *category_id* (its key is ``RESTRICT``)."""
    template = make_expense_template(db.session, seed_user)
    db.session.commit()
    db.session.execute(text(
        "UPDATE budget.transaction_templates SET category_id = :cat WHERE id = :id"
    ), {"cat": category_id, "id": template.id})
    return "budget.transaction_templates", "category_id", template.id


def _stage_transfer_template(seed_user, _seed_periods, category_id):
    """A transfer definition naming *category_id* (its key is ``SET NULL``)."""
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    template = make_transfer_template(db.session, seed_user, savings)
    db.session.commit()
    db.session.execute(text(
        "UPDATE budget.transfer_templates SET category_id = :cat WHERE id = :id"
    ), {"cat": category_id, "id": template.id})
    return "budget.transfer_templates", "category_id", template.id


def _stage_transfer(seed_user, seed_periods, category_id):
    """A transfer naming *category_id* (its key is ``SET NULL``)."""
    savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
    template = make_transfer_template(db.session, seed_user, savings)
    db.session.commit()
    xfer = generate_transfer_of(template, seed_periods[0])
    db.session.commit()
    db.session.execute(text(
        "UPDATE budget.transfers SET category_id = :cat WHERE id = :id"
    ), {"cat": category_id, "id": xfer.id})
    return "budget.transfers", "category_id", xfer.id


def _merchant_rule(seed_user, columns, values):
    """A merchant rule on checking for a new merchant, *columns* set to *values*.

    Its keys into the categories are ``CASCADE``.
    """
    account_id = seed_user["account"].id
    merchant_id = db.session.execute(text(
        "INSERT INTO budget.merchants (name, account_id) "
        "VALUES ('CARD PAYMENT', :account) RETURNING id"
    ), {"account": account_id}).scalar_one()
    return db.session.execute(text(
        f"INSERT INTO budget.merchant_rules "
        f"(account_id, user_id, merchant_id, never_a_purchase, {columns}) "
        f"VALUES (:account, :owner, :merchant, false, {values}) RETURNING id"
    ), {
        "account": account_id, "owner": seed_user["user"].id,
        "merchant": merchant_id,
    })


def _stage_merchant_rule(seed_user, _seed_periods, category_id):
    """A merchant rule filing into an envelope under *category_id*."""
    rule_id = _merchant_rule(
        seed_user, "envelope_name, category_id", f"'Card', {int(category_id)}",
    ).scalar_one()
    return "budget.merchant_rules", "category_id", rule_id


def _stage_merchant_income_rule(seed_user, _seed_periods, category_id):
    """A merchant rule filing income under *category_id*."""
    rule_id = _merchant_rule(
        seed_user, "income_category_id", str(int(category_id)),
    ).scalar_one()
    return "budget.merchant_rules", "income_category_id", rule_id


@pytest.mark.usefixtures("below_the_old_credit_drop")
class TestThePaybackCategory:
    """Each owner's "Credit Card: Payback" goes where nothing names it, and stays elsewhere."""

    def test_an_unused_one_is_deleted_and_no_other(self, app, seed_user):
        """``seed_user`` holds one, named by nothing: it goes, and only it."""
        with app.app_context():
            assert _payback_category_id(seed_user) is not None
            before = _category_count(seed_user)
            _upgrade()
            assert _payback_category_id(seed_user) is None
            assert _category_count(seed_user) == before - 1

    @pytest.mark.parametrize("stage", [
        _stage_transaction,
        _stage_template,
        _stage_transfer_template,
        _stage_transfer,
        _stage_merchant_rule,
        _stage_merchant_income_rule,
    ])
    def test_one_named_by_anything_stays(self, app, seed_user, seed_periods, stage):
        """Named by a row of any table whose key reaches a category, it stays, and the row's link.

        Missed, a ``SET NULL`` key would blank the row's category, a
        ``CASCADE`` one delete the merchant rule, and a ``RESTRICT`` one
        refuse the deploy.
        """
        with app.app_context():
            category_id = _payback_category_id(seed_user)
            table, column, row_id = stage(seed_user, seed_periods, category_id)
            db.session.commit()
            _upgrade()
            assert _payback_category_id(seed_user) == category_id
            assert db.session.execute(text(
                f"SELECT {column} FROM {table} WHERE id = :id"
            ), {"id": row_id}).scalar_one() == category_id
