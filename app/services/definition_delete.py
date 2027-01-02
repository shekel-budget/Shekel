"""
Shekel Budget App -- Permanently deleting a transaction DEFINITION

**The ONE act that removes a ``budget.transaction_templates`` row and the
rows it still names**, shared by the two doors that perform it: the
definition's own hard-delete (``routes/templates/crud.hard_delete_template``)
and the account hard-delete, which disposes of the rule-less definitions its
guards let through (``routes/accounts/lifecycle.hard_delete_account``, plan step
``balance:X-bi-7a``).  The second door was written against the first's body
rather than calling it, and an adversarial review of that step reproduced
the state ruling **R-JE** (finding **N-440**) exists to refuse: a settled,
soft-deleted, TEMPLATE-priced row left with ``template_id NULL`` -- priced by
nothing, unrestorable by the cutover's downgrade -- which ``transactions.
template_id``'s ``ON DELETE SET NULL`` manufactured until the family's cutover
(plan step ``balance:X-bi-7d-2``) made the key ``RESTRICT``: a definition
with a surviving row is now undeletable by the database, so the order below
(rows first, then the definition) is what a successful delete requires.  One
body, so the two doors cannot part again.

**What the act is, in order.**  Every NON-SETTLED row the definition names is
deleted first, then the definition goes through the session, so
``amount_versions``' delete-orphan and the rule's cascade run.  **None of
those rows holds a payment or a purchase** (plan step
``credit_card:CC-5-4a-4``, rulings **R-CC54**, **R-CC64**): a row holding one
is history, which the definition door asks
(:func:`~app.utils.archive_helpers.template_holding_movements`) and archives
on, the account door's history arm archives on for its rule-less
definitions' live rows (the database refusing a hidden one holding one,
rulings **R-CC89**, **R-CC92**), and the row door removes through
:func:`app.services.money_writer.remove` before it gets here -- and the database
refuses the delete otherwise (``fk_financial_event_shares_plan``, NO
ACTION).  Until that step the movements CASCADED with their rows, and this act
reversed each purchase's postings first so their legs would not strand; a row
holds a posting only through a dated purchase, so with no movement in scope
there is no posting to reverse, and the loop is deleted rather than kept as a
guard for a state the key refuses.  The delete is restricted to non-settled rows via
``Status.is_settled`` (CRIT-05 / E-22) so a race-window mark-done cannot
destroy Paid / Received history; **the two definition doors have already
asked :func:`~app.utils.archive_helpers.template_has_paid_history`** --
soft-deleted settled rows included -- and refused, which is what makes the
restriction a backstop rather than a filter that leaves a survivor.  The
ROW door (below) does not ask it, and correctly: it reaches here only for a
definition whose LAST row is the one being deleted, so the only settled row
that could be its history is the one the owner is deliberately removing,
already deleted through that door's own reversal of its postings.

**A ONE-OFF's definition goes with its LAST row** (plan step
``balance:X-bi-7b``, ruling **R-BAL23**; the row's delete door is the third
caller): a rule-less definition with no row defines nothing (**R-BAL27**), so
``transaction_service.delete_transaction`` asks
:func:`is_last_row_of_its_definition` and disposes of the definition through
the same act.  A definition holding OTHER rows -- a bank-born envelope's
paycheck rows (**R-BAL24**), a cleared cadence's survivors, one hidden while it is
archived (still the definition's, 10.8) -- keeps them and stays.

**An item whose every row is in another ends by :func:`end_in_another`**
(step#6532), which keeps what it became: where two rows are joined
(:mod:`app.services.item_join`), and where the only purchase of one takes a name
in use (:mod:`app.services.purchase_row`).

Boundary discipline (``CLAUDE.md`` Architecture): an ORM row in, no Flask
import.  It MUTATES and does NOT commit -- the caller owns the unit of work.
"""

from app.extensions import db
from app.models.joined_item import JoinedItem
from app.models.ref import Status
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate


def is_last_row_of_its_definition(txn) -> bool:
    """Return whether deleting *txn* would leave a RULE-LESS definition with no row.

    The predicate the row's delete door and its dialog share (plan step
    ``balance:X-bi-7b``): TRUE for a one-off's only row, FALSE for any row of an
    item that repeats, which plans more, and for a row of a rule-less
    definition that holds any
    OTHER row.  **Hidden rows
    count as rows**: one hidden while its one-off is archived is still its
    definition's (10.8), and disposing of the definition under it would leave a
    TEMPLATE-priced row with ``template_id NULL`` -- ruling **R-JE**'s state, one
    door over.

    One indexed read (``idx_transactions_template``; the partial undated
    index cannot serve a predicate that must see soft-deleted and dated
    rows), issued only for a rule-less definition's row.

    Args:
        txn: The :class:`~app.models.transaction.Transaction` being deleted.

    Returns:
        Whether *txn*'s definition has no row but *txn*.
    """
    if txn.template.recurs:
        return False
    another = (
        db.session.query(Transaction.id)
        .filter(
            Transaction.template_id == txn.template_id,
            Transaction.id != txn.id,
        )
        .first()
    )
    return another is None


def permanently_delete_definition(template) -> None:
    """Delete *template* and every non-settled row it names, in that order.

    The module docstring carries the order and why each step is where it is.
    The caller has refused on :func:`~app.utils.archive_helpers.template_has_paid_history`
    and on a row holding a movement (and, at the definition's own door, on a
    standing merchant rule) BEFORE reaching here; the settled-row restriction
    below is the backstop for a caller that has not, and the movement keys
    are the database's own.

    Args:
        template: The :class:`~app.models.transaction_template.TransactionTemplate`
            to remove.  Its rows are selected by id, so it need not be loaded
            with them.
    """
    settled_status_ids = db.session.query(Status.id).filter(
        Status.is_settled.is_(True)
    ).scalar_subquery()
    db.session.query(Transaction).filter(
        Transaction.template_id == template.id,
        Transaction.status_id.notin_(settled_status_ids),
    ).delete(synchronize_session="fetch")
    db.session.delete(template)


def end_in_another(
    goes: TransactionTemplate, stays: TransactionTemplate,
) -> None:
    """Delete *goes*, every row of which is in *stays* now, and keep that it is.

    What names it by a key names *stays* already.  A forecast written down names it by its
    number alone, and reads it as *stays* by this record (:mod:`app.models.joined_item`); so
    does one that names an item joined into *goes* before.

    Args:
        goes: The item left with no row.
        stays: The item its rows are in, of the same owner.
    """
    db.session.query(JoinedItem).filter(
        JoinedItem.transaction_template_id == goes.id,
    ).update({JoinedItem.transaction_template_id: stays.id}, synchronize_session="fetch")
    db.session.add(JoinedItem(gone_item_id=goes.id, transaction_template_id=stays.id))
    permanently_delete_definition(goes)
