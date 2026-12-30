"""What SHAPE a transaction row is, and what that shape FORBIDS.

**Split out of :mod:`._settle` at plan step X-au-j**, whose CC-payback refusal
pushed that module past ``max-module-lines``.  The cut is by what each function
DECIDES rather than by size, which is this package's own rule (see the package
docstring), and it is the same seam :mod:`app.services.status_seam._refusals`
was cut on at plan step X-au-c3 -- *"they are gathered here because they are
one subject"*.  Nothing here settles anything, resolves an amount or writes
(two arms read; see below).  Each answers
one question about a row that constrains what a door may then do with it.

**Shaving prose to stay under the cap was the alternative and this package has
already ruled against it**: *"three lines of headroom is not a design, and the
structural answer is a package with one private leaf per verb"*.  A first
attempt at this step trimmed docstrings to 999 lines before taking that
sentence at its word.

TWO of the three are consumed by ROUTES, which is why they are published on
the package: a screen decides whether to render an Actual box from
:func:`settles_from_entries` and whether to render a delete control from
:func:`deletion_refusal`, and the door behind each re-asks the same question
anyway.  The third, :func:`reject_unsettleable`, is the settle doors' shared
guard -- the one refusal here that RAISES rather than returning its sentence,
because no screen asks it.  It and :func:`settles_from_entries` are asked of a
PARENT, a row or a transfer, since **ruling#1983**'s settle fold: what a
settle books is one question about a parent
(:func:`~._settle.settle_amounts_by_key`), so its branch predicate and its
guard are too.  Two more were the CC payback's -- whether a row is one, so
its Estimated box was withdrawn and a typed figure refused, and which repair
that box named -- until step#1034's task#5693 deleted them with the
paybacks (ruling#5552).

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, a bool or a
raise out; no Flask import, no writes.  **Two arms READ.**  Since plan step
``balance:X-bi-7b``, :func:`deletion_refusal`'s merchant-rule refusal asks two
small reads (is this a one-off's last row -- indexed; does a standing rule
name its definition -- a scan of the owner's few merchant rules, which carry
no index on ``template_id``), issued only for a rule-less definition's row.
Since plan step ``credit_card:CC-5-4a-4``, :func:`reject_unsettleable`'s
deleted-row refusal asks one by primary key -- whether the row's recurring
item is archived, for its sentence (ruling **R-CC107**) -- issued only for a
row it is refusing, and flushing nothing.
"""

from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services.definition_delete import is_last_row_of_its_definition
from app.services.status_seam import deleted_row_payment_refusal
from app.services.transfer_legs import PlanParent
from app.utils.archive_helpers import template_has_standing_rule
from app.utils.hidden_row import HiddenRow


def settles_from_entries(parent: PlanParent) -> bool:
    """Return whether a settle DERIVES this row's amount from its entries.

    **The verb's own branch predicate, published** -- because three things ask
    it and NONE of them is this module (they were two of three until plan step
    X-au-j moved this function out of :mod:`._settle`).
    :func:`~._settle.settle_transaction` picks its branch on it;
    :func:`~._settle.settle_amounts_by_key` values the row on it; and the
    reconcile panel decides whether to render an editable amount on it, which
    is ruling **R-FF**: a tick is correctable exactly when the verb takes its
    MANUAL branch.

    Writing the predicate at each of those three sites is the shape this arc
    exists to remove, and the failure it produces here is specific: a panel
    that offers a box the verb ignores takes a user's typed figure and drops
    it, silently, on the screen whose whole job is entering the true one.

    **A row holding purchases derives its figure from them, whatever its
    definition's flag says** (plan step ``balance:X-bi-4a``, ruling
    **R-BAL78**: the purchases ARE the figure, and a figure stated over them
    is refused at the seam).  Through ``X-bi-3e`` this read
    ``tracks_purchases AND purchases``, and the first half admitted the state
    the ruling makes unrepresentable: *Track individual purchases* unticked
    on a row that already held purchases sent it down the MANUAL branch, a
    stated figure beside real purchases, which a fold reading movements
    alone would count twice.  The flag's remaining job here -- production's
    ``Kayla's Spending Money``, envelope-tracked, `$100.00` budgeted, ZERO
    entries, must not derive its amount from entries that do not exist --
    is what the ``purchases`` half already answers, so the flag's half is
    gone from this predicate; the flag itself stays on the definition as the
    plan item's KIND (ruling **R-BAL85**), read where no purchase exists yet.

    **The row's own payment record is not a purchase** (plan step **X-bi-3a**,
    ruling **R-BAL39**).  ``Kayla's Spending Money`` closed EMPTY at the door
    settles on the MANUAL branch, and the status seam then mirrors that
    settlement as one covering movement -- an entry.  Counting it here would
    flip the row onto the entries branch while it stands settled: the popover
    would hide the correction box the case above exists to keep, the PATCH
    door would refuse a typed figure as one the verb ignores, and a re-settle
    would sum the mirror instead of re-pricing the plan.  So the entries this
    predicate counts are the row's PURCHASES -- its entries less the seam's
    covering movements
    (:attr:`~app.models.transaction.Transaction.purchases`, ruling
    **R-BAL68**: the one reading, shared with every other purchase-meaning
    reader rather than hand-rolled here).  ``tracks_purchases`` is the ONE
    accessor for a ROW's kind (rulings **R-JQ**, **R-BAL85**).

    **The money set aside for one-time expenses derives it too, holding a
    purchase or none** (step#6129).  What came out of it is on those expenses,
    each a row of its own, so closing it with nothing bought under it records
    nothing: `$350.00` booked there would be money that never moved.

    **Asked of a parent, a row or a transfer** (**ruling#1983**): what a
    settle books is one question about a parent
    (:func:`~._settle.settle_amounts_by_key`), and a transfer answers it as a
    row does, through its ``purchases``, which
    are none (``Transfer.purchases``: a side's movement is a record, never a
    purchase).  So a transfer never takes this branch, and no caller tells the
    two tables apart to ask it.

    Args:
        parent: The row or transfer.  A row reads its ``entries``
            relationship through ``purchases``, and its definition where it
            holds none; a transfer reads nothing.

    Returns:
        True when a settle takes the ``sum(purchases)`` branch.
    """
    return bool(parent.purchases) or parent.takes_one_time_expenses


def deletion_refusal(
    txn: Transaction, *, last_row_of_definition: "bool | None" = None,
) -> "str | None":
    """Return why *txn* may not be deleted, or ``None``.

    **A REFUSAL that returns its own sentence**, the shape
    ``entry_service.closed_purchases_refusal`` has one table over and for the
    same reason: two readers ask it and one of them is a SCREEN.  The full-edit
    card renders the delete control exactly when this is ``None`` and prints
    this sentence when it is not, and the route re-asks it as the
    crafted-request and stale-form backstop -- so what the card withholds and
    what the door refuses are one rule rather than two spellings that can
    drift.  Its sibling :func:`reject_unsettleable` raises instead, because no
    screen asks that one.

    **A row that was half of something else was refused here twice over, and
    neither is left.**  A transfer's twin row, sent to
    ``transfer_service.delete_transfer``, until plan step
    ``balance:X-bi-6-4d-2`` deleted the twins (its arm went with the
    ``transfer_id`` column at plan step ``balance:X-bi-6-5``); and a CC
    PAYBACK, whose delete alone would have left its source's card spend
    unrepaid, until step#1034's task#5693 (no payback is left after the
    cutover's migration, and no door writes one, ruling#5552).

    **One row may not be deleted, and it is refused for what its delete
    would take with it** (plan step ``balance:X-bi-7b``, ruling **R-BAL23**).
    A one-off is a rule-less definition plus its placed row, and the
    definition goes with its LAST row (**R-BAL27**: with no row it defines
    nothing) -- but ``fk_merchant_rules_template_owner`` is ``ON DELETE
    CASCADE``, so where a standing merchant rule files a merchant's bank
    spending into that definition, the bare delete would take an owner's
    stated answer with it under a dialog that named only the row.  The same
    refusal ``routes/templates/crud.hard_delete_template`` makes for the
    definition's own door, on this door.  Restating the rule (*ask me every
    time*, another destination) is what frees the row; a rule is never
    un-stated (**R-GS**), so the door cannot offer to.  A row of a definition
    that holds OTHER rows is not refused: nothing is disposed of.

    Args:
        txn: The row a door or a screen is asking about.  Only a
            rule-less definition's row costs a read (whether it is that
            definition's last), and its last row a second (whether a
            standing rule names the definition), so a card render pays
            nothing for asking of any other row.
        last_row_of_definition: Whether deleting *txn* would leave a
            rule-less definition with no row
            (:func:`~app.services.definition_delete.is_last_row_of_its_definition`),
            when the caller has already asked -- the delete verb needs the
            same answer for its own step 5, and one request asks a producer
            once.  ``None`` (the card render) asks here.

    Returns:
        The sentence to show the owner, or ``None`` when the row may go.
    """
    if last_row_of_definition is None:
        last_row_of_definition = is_last_row_of_its_definition(txn)
    if last_row_of_definition and template_has_standing_rule(txn.template_id):
        return (
            "This is the last row of an item where a merchant's bank spending "
            "goes, so deleting it would delete that answer with it. Answer for "
            "that merchant again on the statement screen first; then this row "
            "can go."
        )
    return None


def reject_unsettleable(parent: PlanParent) -> None:
    """Refuse a row or transfer NO settle door may touch -- the rule stated once.

    **It was two refusals in one statement, because they were the same kind of
    rule and they had drifted apart** (finding **N-233**).  Every public settle surface
    asks it, and since plan step X-au-j they all live NEXT DOOR in
    :mod:`._settle` rather than beside it: :func:`~._settle.settle_transaction`,
    which would otherwise have settled one of a transfer's twin rows silently
    while transfers had them;
    :func:`~._settle.settle_amounts_by_key`, which would otherwise price one
    off the loan-payment seam and hand a caller a figure that module refuses
    to book; and :func:`~._envelope_close.settle_from_entries`, which asked BOTH
    questions in its own words and so gave the transfer rule a
    second, shorter spelling.  A verb owns its own preconditions; three verbs
    owning the same two own them once.

    **ONE rule is left of the two.**  The other refused a row naming a
    transfer, one of a transfer's twin rows, which settled through
    ``transfer_service.update_transfer`` with their transfer.  Plan step
    ``balance:X-bi-6-4d-2`` deleted the twins (ruling **R-BAL166**) and plan
    step ``balance:X-bi-6-5`` the ``transfer_id`` column that named one, so
    no row can be one and the arm went with the column.

    **A soft-deleted row** must not be resurrected by a status change.  It
    values at ``Decimal("0")`` through the valuation gate, so settling one
    books nothing while stamping the row Paid and dated: a row that reads
    settled and is worth nothing.  The envelope branch refused this from the
    beginning and the MANUAL branch never did, and the gap was REACHABLE --
    ``get_accessible_transaction`` did not filter ``is_deleted``, so
    ``POST /transactions/<id>/mark-done`` on a soft-deleted non-envelope row
    flipped it into the settled band.  Measured on production: 102 soft-deleted
    rows, every one of them Projected, so the ledger cost is ``$0.00`` and the
    cost is to the data.  (The ownership doors answer a deleted row "not
    found" since plan step ``credit_card:CC-5-4a-4``, ruling **R-CC89**, and
    since plan step ``balance:X-bn`` no Delete can commit between the door's
    read and this one -- both follow the request's owner lock -- so a route
    that passed the door never reaches this arm; a service caller that skips
    the door still can.  The words
    are the seam's own for the same refusal, one sentence naming the row,
    ruling **R-CC98**, and saying "was archived" where its recurring item is,
    ruling **R-CC107**.)

    The test is a column read, so it does not trigger the relationship
    lazy-load :func:`settles_from_entries`' cheap-first precondition ordering
    avoids; the deleted row's sentence adds one read, on the refusal alone
    (:meth:`~app.utils.hidden_row.HiddenRow.of`).  **None of it flushes**:
    the column is read under ``no_autoflush`` -- a row the caller's commit
    expired refreshes it by a statement, which would otherwise write the
    caller's staged state first (review 8 of plan step
    ``credit_card:CC-5-4a-4``, measured 2026-09-24) -- and the sentence's
    read is guarded the same way, so a call refused here writes none of a
    caller's staged state.

    **A TRANSFER is refused by the same rule and in the same words**
    (**ruling#1983**): a deleted parent takes no money, whichever table it is
    in.  ``transfer_service._settle`` held a twin, ``_reject_unsettleable``,
    until that ruling's settle fold, which named the transfer by its id --
    the one thing ruling **R-CC98** says a user is never shown.  The seam's
    sentence already names a transfer (:meth:`~app.utils.hidden_row
    .HiddenRow.of`, by its from-side's label), the words its Transfer arm
    refuses a deleted transfer's record with
    (``status_seam.reject_settlement_on_a_deleted_row``).  The transfer
    door answers a deleted transfer "not found" first
    (``transfer_service._validation._get_transfer_or_raise``), so only a
    service caller that skipped it reaches this, as for a row.

    Args:
        parent: The row or transfer to check.  Reads ``is_deleted``.

    Raises:
        ValidationError: When *parent* is soft-deleted.
    """
    with db.session.no_autoflush:
        is_deleted = parent.is_deleted
    if is_deleted:
        raise ValidationError(deleted_row_payment_refusal(HiddenRow.of(parent)))
