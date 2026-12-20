"""
Shekel Budget App -- Letting go of a carry before its row leaves the table

Carry Forward Unpaid links a settled envelope to the next paycheck's row
(``Transaction.rolled_into``, plan step ``balance:X-ax``, ruling
**plan#3973**).  A row that leaves the TABLE lets go of every envelope linked
into it first (ruling **plan#3979**: deleting an envelope holding carried money
is allowed, and the money goes with it), so the key that refuses to strand a
link (``fk_transactions_rolled_into``, ``ON DELETE RESTRICT``) is never what
answers the owner.  The envelope stays paid at what it spent.

**Three doors take rows out of the table while an envelope may still name
them**, and each calls the one function here in the same transaction, before
its delete: the grid's delete of a row nothing regenerates
(``transaction_service._delete``), a pay period's removal
(``pay_period_write``), whose cascade takes the rows filed in it, and an
account's permanent delete (``routes/accounts/crud``), which takes the hidden
rows left on it.  The others never reach a linked-into row: the recurrence
maintain pass keeps one (``recurrence_engine._maintain``), a definition's
permanent delete is refused while any of its rows has settled, as a carry's
source has (``archive_helpers.template_has_paid_history``), and a credit
payback names no definition, so no link can name it
(``ck_transactions_carry_names_a_definition``).

A row that is only HIDDEN keeps its incoming links.  It contributes nothing
while it is hidden, and un-archiving its definition brings the carried money
back with it.

Boundary discipline (``CLAUDE.md`` Architecture): no Flask import.  It MUTATES
and does NOT commit -- the caller owns the unit of work.
"""

from sqlalchemy import select
from sqlalchemy.sql.expression import ColumnElement

from app.extensions import db
from app.models.transaction import Transaction


def release_carries_into(*leaving: ColumnElement) -> None:
    """Clear the link of every envelope carried into a row matching *leaving*.

    Written through the RELATIONSHIP, as the status seam writes it
    (``status_seam._seam``), so a target already loaded drops the envelope from
    its ``carried_from`` at once; and flushed, because two of the three callers
    delete with a bulk statement next.

    Args:
        *leaving: Clauses over ``Transaction`` selecting the rows about to be
            deleted, hidden ones included.
    """
    sources = db.session.query(Transaction).filter(
        Transaction.rolled_into_id.in_(select(Transaction.id).where(*leaving)),
    ).all()
    for source in sources:
        source.rolled_into = None
    db.session.flush()
