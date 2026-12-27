"""a purchase ticked on a card's list says a balance is how its day is known

Revision ID: e4a9c1f7b360
Revises: c8f2a6d1e457
Create Date: 2026-12-26

Step#6891::

    budget.transaction_entries   each purchase on a credit card that names the balance it
                                 was ticked in, its day ``entered``   -> ``asserted``

**Why.**  A tick on a card's list stores the day the purchase was made and, until now, called
it ``entered``, which is also what a posting day the owner types is stored as.  The two mean
different things: the first says nothing of when the card took the money, and the second says
exactly that.  From this revision a tick says ``asserted``, as it does on every other account,
and ``entered`` on a purchase means the owner typed it.

**Every row written is a tick's own day, and none is a guess.**  Until the release that carries
this revision, any other day typed for a ticked purchase took its tick away
(``money_writer._bank_day``), so one that still names its balance holds the day its tick
recorded.

**No day, balance link or figure moves.**  Production held no such purchase when this was
written (2026-12-26); one ticked before the release is what it is for.

The downgrade says ``entered`` again.  First it takes the balance link off each purchase on a
card whose day the owner typed, which only the code of this release leaves standing: the older
code would read that day as the tick's own, and takes the link off itself when a day is typed.
A purchase taken down and up again therefore comes back without that link.
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "e4a9c1f7b360"
down_revision = "c8f2a6d1e457"
branch_labels = None
depends_on = None

#: The purchases on a credit card that name the balance they were ticked in: ``e``.
_TICKED_ON_A_CARD = """
      FROM budget.accounts AS a
      JOIN ref.account_types AS t ON t.id = a.account_type_id
     WHERE e.account_id = a.id
       AND t.has_revolving_credit
       AND NOT e.covers_settlement
       AND e.reconciled_by_id IS NOT NULL
"""


def _known(basis: str) -> str:
    """Return the id of one way a day is known, as SQL.

    Args:
        basis: Its name in ``ref.settled_day_bases``.

    Returns:
        The scalar subquery.
    """
    return f"(SELECT id FROM ref.settled_day_bases WHERE name = '{basis}')"


def upgrade():
    """Say of each purchase ticked on a card that a balance is how its day is known."""
    op.execute(
        "UPDATE budget.transaction_entries AS e "
        f"SET settled_day_basis_id = {_known('asserted')} {_TICKED_ON_A_CARD} "
        f"AND e.settled_day_basis_id = {_known('entered')}"
    )


def downgrade():
    """Take the link off each such purchase whose day was typed, then say ``entered`` again."""
    op.execute(
        "UPDATE budget.transaction_entries AS e "
        f"SET reconciled_by_id = NULL {_TICKED_ON_A_CARD} "
        f"AND e.settled_day_basis_id = {_known('entered')}"
    )
    op.execute(
        "UPDATE budget.transaction_entries AS e "
        f"SET settled_day_basis_id = {_known('entered')} {_TICKED_ON_A_CARD} "
        f"AND e.settled_day_basis_id = {_known('asserted')}"
    )
