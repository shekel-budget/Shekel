"""the old Credit shape's columns go, and every row names a definition and a due date

Revision ID: b7bf7238c785
Revises: 078c307c3932
Create Date: 2026-12-22
Review: Josh, 2026-12-22 (ruling#5811: the old Credit shape's flag and payback
links go with their checks, keys and indexes, "a row has a definition or a
payback link, exactly one" becomes "every row has a definition", the due date
becomes required and the two checks it leaves binding nothing go, and the
"Credit Card: Payback" category goes where nothing uses it; destructive: three
columns, two foreign keys, three indexes and four CHECKs dropped, and category
rows deleted)

**step#1034's third migration** (its task#5587).  The two before it wrote the
old Credit shape's rows in the new one: ``3dc073ccf390`` put each row stored in
Credit and each purchase carrying the CC flag on the card and deleted every CC
Payback row, and ``078c307c3932`` recorded the card's real payments.  This one
deletes what held the old shape, so it cannot be stored again::

    budget.transaction_entries  - is_credit, with
                                  ck_transaction_entries_card_purchase_clears_nowhere
                                  and idx_transaction_entries_txn_credit
                                - credit_payback_id, with its key
    budget.transactions         - credit_payback_for_id, with
                                  fk_transactions_credit_payback_for,
                                  uq_transactions_credit_payback_unique and
                                  idx_transactions_credit_payback
                                - ck_transactions_one_pricing_link
                                  -> template_id NOT NULL
                                - ck_transactions_template_row_needs_due_date
                                  -> due_date NOT NULL
                                - ck_transactions_carry_names_a_definition
    budget.categories           - each "Credit Card: Payback" nothing uses

**Every row names a definition** (ruling **R-BAL20**, ruling#489: every plan
item has exactly one definition).  ``ck_transactions_one_pricing_link`` held it
as ``(template_id IS NOT NULL)::int + (credit_payback_for_id IS NOT NULL)::int
= 1``: a row named its definition, or it was a CC Payback naming its source.
No payback is left, so the rule is the column's own NOT NULL.  **The CHECK is
dropped by name before the column**, because PostgreSQL's ``DROP COLUMN`` drops
every CHECK naming the column, a multi-column one included (``c956c1d83108``'s
docstring): left to the drop, the rule would go with nothing in its place.

**And so every row carries a due date** (plan step X-bv-2, rulings **R-BAL6**
and **R-BAL17**): a row of a definition is priced from its definition's series
as of its own due date, so ``ck_transactions_template_row_needs_due_date`` held
``template_id IS NULL OR due_date IS NOT NULL``.  With ``template_id`` NOT NULL
that is the column's own NOT NULL, and the CHECK binds nothing.
``ck_transactions_carry_names_a_definition`` (``rolled_into_id IS NULL OR
template_id IS NOT NULL``) existed because ``MATCH SIMPLE`` skips the carry's
composite key, ``fk_transactions_rolled_into``, when ``template_id`` is NULL;
it never is now, so the key binds on every link and the CHECK binds nothing.
Both go: a rule that cannot be violated needs no second statement of it.

**The category goes where nothing uses it.**  The deleted payback writers filed
every CC Payback under the owner's "Credit Card: Payback" category, and sign-up
gave every new owner one.  A category any row, definition or merchant rule
names stays (their keys would null a row's category, cascade a rule away, or
refuse); the upgrade prints how many it deleted and how many it kept.

**Refused, writing nothing, while a row still holds the old shape.**  Two
states are read, and each is named with the query that finds it: a row naming a
payback, and a purchase carrying the CC flag.  The two NOT NULLs need no read of
their own: ``ck_transactions_one_pricing_link`` stores a row naming no
definition only as a payback, while
``ck_transactions_template_row_needs_due_date`` stores an undated row only where
it names no definition, so they can meet a NULL only on a payback, which the
first state names.  **A purchase's ``credit_payback_id`` is not read**: its key
admits any ``budget.transactions`` row, not only a payback, so a link written by
hand to another row would go with the column, unnamed.  Every database reaching
here passed ``3dc073ccf390``'s proof that none of the three is left, so on every
database this ships against the refusal reads nothing; it is there so a
hand-written row is named in words rather than lost to a ``DROP``.

**No money moves.**  Every column dropped is empty, every row keeps its
figures and its date, and nothing reads a deleted category.  The models, the
sign-up categories (``registration_service.DEFAULT_CATEGORIES``) and every test
reading the old columns at head change in the same commit.

**Measured** on 2026-12-22 on a copy of production's dump of 2026-12-21, the
card added and its file imported as ruling#5572 states, migrated through
``078c307c3932``: the refusal read no row; every transaction and purchase hashed
the same before and after but for the dropped columns, as did the transfers,
statement matches and definitions; checking's and the card's balances read the
same on every day sampled; and the one payback category, which nothing used,
was deleted.
The downgrade's ``pg_dump --schema-only`` matched the one taken before the
upgrade line for line, but for where the three re-added columns sit (``ADD
COLUMN`` appends), and the upgrade run again matched the first.  The figures
are in the lane's record, not here: this repository is public.

**The downgrade puts the schema back, empty**: the three columns (the flag
false on every purchase, both links NULL), their keys, indexes and CHECKs, and
both columns nullable again.  It does not put the category back: no reader at
``078c307c3932`` reads it.  The CC Paybacks below ``3dc073ccf390`` are filed
under it, so that revision's HAND_REVERT_SQL puts back each one they name, from
``system.audit_log``'s record of its deletion here.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "b7bf7238c785"
down_revision = "078c307c3932"
branch_labels = None
depends_on = None


#: The rows holding what this upgrade drops, each with what it is: the two
#: states the module docstring names.  Read before any write.
_UNKEPT_SQL = (
    "SELECT 'a row naming a payback (budget.transactions)', id "
    "  FROM budget.transactions WHERE credit_payback_for_id IS NOT NULL "
    "UNION ALL "
    "SELECT 'a purchase flagged CC (budget.transaction_entries)', id "
    "  FROM budget.transaction_entries WHERE is_credit "
    "ORDER BY 1, 2"
)


def refuse_what_would_be_lost(bind: sa.Connection) -> None:
    """Refuse, writing nothing, while a row holds what the upgrade drops.

    **Module-level so a test can drive it** (``3dc073ccf390``'s pattern).

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: Naming each row, what it is, and the query that finds
            them.
    """
    left = bind.execute(sa.text(_UNKEPT_SQL)).all()
    if left:
        raise RuntimeError(
            f"{len(left)} row(s) hold what b7bf7238c785 drops, so nothing was "
            f"written: {'; '.join(f'{what} {row_id}' for what, row_id in left)}.  "
            "Each is the old Credit shape, which 3dc073ccf390 converts: run it, "
            "or repair the row by hand.  "
            f"Diagnose with: {_UNKEPT_SQL}"
        )


#: The tables whose keys name ``budget.categories``, each with its columns.
#: A category any of them names is in use, deleted or not: a soft-deleted row
#: still holds its key, which ``SET NULL`` would rewrite.
_CATEGORY_USERS = (
    ("budget.transactions", ("category_id",)),
    ("budget.transaction_templates", ("category_id",)),
    ("budget.transfers", ("category_id",)),
    ("budget.transfer_templates", ("category_id",)),
    ("budget.merchant_rules", ("category_id", "income_category_id")),
)

#: Every owner's "Credit Card: Payback" category, by the names the deleted
#: payback writers and sign-up filed it under.
_PAYBACK_CATEGORY = (
    "c.group_name = 'Credit Card' AND c.item_name = 'Payback'"
)

_IN_USE = " OR ".join(
    f"EXISTS (SELECT 1 FROM {table} u WHERE u.{column} = c.id)"
    for table, columns in _CATEGORY_USERS
    for column in columns
)

_DELETE_UNUSED_PAYBACK_CATEGORIES_SQL = (
    f"DELETE FROM budget.categories c WHERE {_PAYBACK_CATEGORY} "
    f"AND NOT ({_IN_USE})"
)

_PAYBACK_CATEGORIES_KEPT_SQL = (
    f"SELECT count(*) FROM budget.categories c WHERE {_PAYBACK_CATEGORY}"
)


def upgrade():
    """Refuse what would be lost, drop the old shape, require the definition and the date."""
    bind = op.get_bind()
    refuse_what_would_be_lost(bind)

    op.drop_constraint(
        "ck_transaction_entries_card_purchase_clears_nowhere",
        "transaction_entries", schema="budget", type_="check",
    )
    op.drop_index(
        "idx_transaction_entries_txn_credit",
        table_name="transaction_entries", schema="budget",
    )
    op.drop_column("transaction_entries", "is_credit", schema="budget")
    # The drop takes its key, ``transaction_entries_credit_payback_id_fkey``:
    # unnamed in the model, so PostgreSQL's default name on a migrated and on a
    # ``create_all`` database alike.
    op.drop_column("transaction_entries", "credit_payback_id", schema="budget")

    op.drop_constraint(
        "ck_transactions_one_pricing_link", "transactions",
        schema="budget", type_="check",
    )
    op.drop_index(
        "uq_transactions_credit_payback_unique",
        table_name="transactions", schema="budget",
    )
    op.drop_index(
        "idx_transactions_credit_payback",
        table_name="transactions", schema="budget",
    )
    op.drop_constraint(
        "fk_transactions_credit_payback_for", "transactions",
        schema="budget", type_="foreignkey",
    )
    op.drop_column("transactions", "credit_payback_for_id", schema="budget")
    op.alter_column(
        "transactions", "template_id", nullable=False, schema="budget",
    )

    op.drop_constraint(
        "ck_transactions_template_row_needs_due_date", "transactions",
        schema="budget", type_="check",
    )
    op.drop_constraint(
        "ck_transactions_carry_names_a_definition", "transactions",
        schema="budget", type_="check",
    )
    op.alter_column(
        "transactions", "due_date", nullable=False, schema="budget",
    )

    deleted = bind.execute(sa.text(_DELETE_UNUSED_PAYBACK_CATEGORIES_SQL)).rowcount
    kept = bind.execute(sa.text(_PAYBACK_CATEGORIES_KEPT_SQL)).scalar_one()
    print(
        f"step#1034: dropped the old Credit shape's columns; deleted {deleted} "
        f"unused \"Credit Card: Payback\" category row(s), kept {kept} in use."
    )


def downgrade():
    """Put the old Credit shape's columns, keys, indexes and CHECKs back, empty.

    The category stays gone (the module docstring says why).
    """
    op.alter_column(
        "transactions", "due_date", nullable=True, schema="budget",
    )
    op.create_check_constraint(
        "ck_transactions_carry_names_a_definition", "transactions",
        "rolled_into_id IS NULL OR template_id IS NOT NULL", schema="budget",
    )
    op.create_check_constraint(
        "ck_transactions_template_row_needs_due_date", "transactions",
        "template_id IS NULL OR due_date IS NOT NULL", schema="budget",
    )
    op.alter_column(
        "transactions", "template_id", nullable=True, schema="budget",
    )

    op.add_column(
        "transactions",
        sa.Column("credit_payback_for_id", sa.Integer(), nullable=True),
        schema="budget",
    )
    op.create_foreign_key(
        "fk_transactions_credit_payback_for", "transactions", "transactions",
        ["credit_payback_for_id"], ["id"],
        source_schema="budget", referent_schema="budget", ondelete="RESTRICT",
    )
    op.create_index(
        "idx_transactions_credit_payback", "transactions",
        ["credit_payback_for_id"], schema="budget",
    )
    op.create_index(
        "uq_transactions_credit_payback_unique", "transactions",
        ["credit_payback_for_id"], unique=True, schema="budget",
        postgresql_where=sa.text(
            "credit_payback_for_id IS NOT NULL AND is_deleted = FALSE"
        ),
    )
    op.create_check_constraint(
        "ck_transactions_one_pricing_link", "transactions",
        "(template_id IS NOT NULL)::int "
        "+ (credit_payback_for_id IS NOT NULL)::int = 1",
        schema="budget",
    )

    op.add_column(
        "transaction_entries",
        sa.Column(
            "credit_payback_id", sa.Integer(),
            sa.ForeignKey(
                "budget.transactions.id",
                name="transaction_entries_credit_payback_id_fkey",
                ondelete="SET NULL",
            ),
            nullable=True,
        ),
        schema="budget",
    )
    op.add_column(
        "transaction_entries",
        sa.Column(
            "is_credit", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        schema="budget",
    )
    op.create_index(
        "idx_transaction_entries_txn_credit", "transaction_entries",
        ["transaction_id", "is_credit"], schema="budget",
    )
    op.create_check_constraint(
        "ck_transaction_entries_card_purchase_clears_nowhere",
        "transaction_entries",
        "reconciled_by_id IS NULL OR is_credit IS FALSE",
        schema="budget",
    )
