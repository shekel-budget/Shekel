"""a plan no schedule wrote keeps its own amount

Revision ID: 8c3f5a7e19d4
Revises: d27c9e41b6f0
Create Date: 2027-01-01

step#6532, task#8007 (ruling#7985, ruling#8045)::

    transactions.series_number                   NOT NULL DROPPED
    ck_transactions_priced_row_names_its_series  NEW
    ck_transactions_added_row_owns_its_amount    NEW

Review: Josh, 2027-01-01 -- APPROVED (ruling#8045, "1A"): each one-time purchase holds
its own planned amount, the price entry its item held goes, and the rule that every
planned row names a price list becomes one for the rows their item prices.  Approved to
be run on a copy of production first, and to stop if any balance, paycheck total or
amount left moves.

**Why.**  Two purchases of one name are to share one item (ruling#7985), and each was
priced by that item, so an amount typed on one would have changed the other.  A plan no
schedule wrote (``first_due_on`` empty) now owns its amount, and an item states a price
only once a schedule writes from it.  The number of a price list on a plan that owns its
amount says nothing, and a plan a later schedule takes in has to be told from one that
schedule prices, so it is empty there.

What it does
------------

1. Writes onto each plan no schedule wrote the amount its item states for it, 144 on the
   2027-01-01 production copy, and empties its price list's number, 150 there.  **It
   stops where an item of such a plan states more than one price, or none**: a one-time
   item has held exactly one since it was made.
2. Takes off the mark "changed by hand" from a one-time item's plan, 1 there.  An amount
   typed over is all that put it there, and the amount is now the plan's own.
3. Deletes the price of each item with no schedule and no plan a schedule wrote, 107
   there.
4. Lets the number be empty, and adds the two CHECKs.

**No figure moves.**  Each plan is worth after it what it was worth before.

**The downgrade** gives each item that states no price the amount of its newest plan,
has the plans of that amount read it, and marks any other as changed by hand, which is
how the older code held one.  A plan marked before the upgrade whose amount was another
than its item's may so become its item's price: no amount shown differs.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "8c3f5a7e19d4"
down_revision = "d27c9e41b6f0"
branch_labels = None
depends_on = None

_PRICED = "ck_transactions_priced_row_names_its_series"
_OWNS = "ck_transactions_added_row_owns_its_amount"

_REPEATS = (
    "EXISTS (SELECT 1 FROM budget.recurrence_rules rule "
    "WHERE rule.transaction_template_id = {item})"
)

# The plans no schedule wrote that their item prices, where it states other than one price.
_NOT_ONE_PRICE = (
    "SELECT plan.template_id, count(DISTINCT price.id) "
    "FROM budget.transactions plan "
    "LEFT JOIN budget.template_amount_versions price "
    "ON price.transaction_template_id = plan.template_id "
    "WHERE plan.first_due_on IS NULL AND plan.amount_source_id IS NOT NULL "
    "GROUP BY plan.template_id HAVING count(DISTINCT price.id) <> 1 "
    "ORDER BY plan.template_id"
)

_TAKE_THE_ITEMS_PRICE = (
    "UPDATE budget.transactions plan "
    "SET estimated_amount = price.amount, amount_source_id = NULL "
    "FROM budget.template_amount_versions price "
    "WHERE price.transaction_template_id = plan.template_id "
    "AND plan.first_due_on IS NULL AND plan.amount_source_id IS NOT NULL"
)

_UNMARK = (
    "UPDATE budget.transactions plan SET is_override = FALSE "
    "WHERE plan.first_due_on IS NULL AND plan.is_override "
    f"AND NOT {_REPEATS.format(item='plan.template_id')}"
)

_DELETE_THE_PRICES = (
    "DELETE FROM budget.template_amount_versions price "
    "WHERE price.transaction_template_id IS NOT NULL "
    f"AND NOT {_REPEATS.format(item='price.transaction_template_id')} "
    "AND NOT EXISTS (SELECT 1 FROM budget.transactions plan "
    "WHERE plan.template_id = price.transaction_template_id "
    "AND plan.first_due_on IS NOT NULL)"
)

# An item that repeats and states no price is priced elsewhere (a salary profile, a tax
# return), so the older code gave it none.
_STATE_THE_NEWEST = (
    "INSERT INTO budget.template_amount_versions "
    "(transaction_template_id, series_number, amount, created_at) "
    "SELECT item.id, 1, COALESCE((SELECT plan.estimated_amount "
    "FROM budget.transactions plan WHERE plan.template_id = item.id "
    "ORDER BY plan.id DESC LIMIT 1), 0), item.created_at "
    "FROM budget.transaction_templates item "
    f"WHERE NOT {_REPEATS.format(item='item.id')} "
    "AND item.tax_return_kind_id IS NULL "
    "AND NOT EXISTS (SELECT 1 FROM budget.template_amount_versions price "
    "WHERE price.transaction_template_id = item.id)"
)

# Every plan with no list's number owns its amount, which the older code says by the mark.
_MARK_WHAT_OWNS_ITS_AMOUNT = (
    "UPDATE budget.transactions SET is_override = TRUE WHERE series_number IS NULL"
)

_READ_THE_ITEMS_PRICE = (
    "UPDATE budget.transactions plan "
    "SET estimated_amount = NULL, amount_source_id = source.id, is_override = FALSE, "
    "series_number = price.series_number "
    "FROM budget.template_amount_versions price, ref.amount_sources source "
    "WHERE price.transaction_template_id = plan.template_id "
    "AND price.effective_date IS NULL AND price.amount = plan.estimated_amount "
    "AND source.name = 'template' AND plan.first_due_on IS NULL "
    f"AND NOT {_REPEATS.format(item='plan.template_id')}"
)

_NAME_A_LIST = (
    "UPDATE budget.transactions plan SET series_number = COALESCE("
    "(SELECT max(price.series_number) FROM budget.template_amount_versions price "
    "WHERE price.transaction_template_id = plan.template_id), 1) "
    "WHERE plan.series_number IS NULL"
)


def upgrade():
    """Put each added plan's amount on the plan, and take its item's price away."""
    connection = op.get_bind()
    unpriced = connection.execute(sa.text(_NOT_ONE_PRICE)).all()
    if unpriced:
        raise RuntimeError(
            f"{len(unpriced)} items price a plan no schedule wrote and state other than "
            f"one price, the first {tuple(unpriced[0])}: {_NOT_ONE_PRICE}"
        )
    connection.execute(sa.text(_TAKE_THE_ITEMS_PRICE))
    connection.execute(sa.text(_UNMARK))
    connection.execute(sa.text(_DELETE_THE_PRICES))
    op.alter_column(
        "transactions", "series_number", existing_type=sa.Integer(), nullable=True,
        schema="budget",
    )
    connection.execute(sa.text(
        "UPDATE budget.transactions SET series_number = NULL WHERE first_due_on IS NULL"
    ))
    op.create_check_constraint(
        _PRICED, "transactions",
        "amount_source_id IS NULL OR series_number IS NOT NULL", schema="budget",
    )
    op.create_check_constraint(
        _OWNS, "transactions",
        "first_due_on IS NOT NULL "
        "OR (amount_source_id IS NULL AND series_number IS NULL)",
        schema="budget",
    )


def downgrade():
    """Give each one-time item a price again, and have its plans read it."""
    connection = op.get_bind()
    op.drop_constraint(_OWNS, "transactions", schema="budget", type_="check")
    op.drop_constraint(_PRICED, "transactions", schema="budget", type_="check")
    for statement in (
        _STATE_THE_NEWEST, _MARK_WHAT_OWNS_ITS_AMOUNT, _READ_THE_ITEMS_PRICE,
        _NAME_A_LIST,
    ):
        connection.execute(sa.text(statement))
    op.alter_column(
        "transactions", "series_number", existing_type=sa.Integer(), nullable=False,
        schema="budget",
    )
