"""
Shekel Budget App -- Transaction Service: the TYPE rule

Which settled status a row of a given TYPE takes -- income is Received, an
expense is Paid -- and what follows from it: the refusal when a door asks for
the other one.

**A refusal speaks as the screen does.**  A row put on the card is stored Paid
and drawn as on the card (``grid_view_service.drawn_status``), which is a label
and no status (ruling#5810): what a door is asked for is the state machine's own
id, and the sentence refusing one names no status the screen does not draw
(:func:`verify_requested_status`).

**It is a display convention with an enforced consequence**, which is why it is
a leaf of its own rather than a line inside the settle.  Every reader of the
settled band consumes ``settled_status_ids()`` as a SET and cannot tell Paid
from Received; the state machine is keyed on the STATUS and never sees
``transaction_type_id``, so it admits both from Projected.  This module is the
only place that holds the row's type and the status rule together.

Flask-isolated: plain data and ORM rows in, values out, no ``request`` /
``session`` imports, no flush, no commit.
"""

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.models.transaction import Transaction
from app.services.state_machine import verify_transition
from app.services.status_seam import undo_act, undo_refusal


def settled_status_member(txn: Transaction) -> StatusEnum:
    """Return the settled STATUS a row of this TYPE takes, as the enum member.

    The type rule, stated ONCE.  :func:`settled_status_id` resolves it to a
    ``ref.statuses.id`` for the writers and
    :func:`reject_mismatched_settled_status` reads its ``value`` for the human
    message -- which used to be a third spelling, ``"Received" if txn.is_income
    else "Paid"``, sitting two lines below the resolution it was restating.  A
    message derived from a second copy of a rule tells the user something the
    code may have stopped doing.

    Args:
        txn: The transaction about to settle.  Read for ``is_income`` only.

    Returns:
        ``StatusEnum.RECEIVED`` for income, ``StatusEnum.DONE`` otherwise.  The
        member's ``value`` is the DISPLAY name ("Received" / "Paid"), which is
        what makes one expression answer both needs.
    """
    return StatusEnum.RECEIVED if txn.is_income else StatusEnum.DONE


def settled_status_id(txn: Transaction) -> int:
    """Return the settled status a row of this TYPE takes.

    Income is Received and everything else is Paid.  It is a display
    convention rather than a balance one -- every reader of the settled band
    consumes ``settled_status_ids()`` as a SET and cannot tell the members
    apart -- but it is a convention with TWO former spellings, which is one
    too many for a rule that decides a stored column.

    **Both spellings were live and they agreed by reading.**
    ``app/routes/transactions/mutations.py:mark_done`` picked the id and
    handed it down, and :func:`._envelope_close.settle_from_entries` re-derived the same id
    from the same predicate, its own comment naming the route as the thing it
    "mirrors" -- Section 8's "two spellings that agree by reading are two
    answers until one is deleted", on a money-adjacent rule.  Ruling **R-FA**
    forced the question by giving the reconcile tick the same settle as the
    grid's Mark Paid: a third door would have made it three.

    A transfer SHADOW never reaches here.  Its settle goes through
    ``transfer_service.update_transfer``, which sets Paid on both legs
    because the income/expense split is meaningless for a pair whose whole
    point is that one leg is each.

    Args:
        txn: The transaction about to settle.  Read for ``is_income`` only.

    Returns:
        The ``ref.statuses.id`` for Received or Paid.
    """
    return ref_cache.status_id(settled_status_member(txn))


def _mismatched_settled_status_ids(txn: Transaction) -> frozenset[int]:
    """Return the TYPE-specific settled statuses *txn* does NOT take.

    **It is the TYPE PAIR minus this row's, NOT the settled band minus this
    row's**, though the two are equal today.  The question is which settled
    statuses belong to a type OTHER than this row's; "is settled" is another
    predicate that happens to select the same two.  Until plan step X-am the band
    held a third, ``Settled``, the archive, which no type owned: read off the
    band, it was refused to every row.  A set that must not widen with the band
    cannot be derived from the band.

    A SET rather than an equality: an inline equality against a resolved status id
    is the D6-09 shape the project's own census test refuses outside
    ``balance_predicates``.

    Args:
        txn: The row, read for ``is_income``.

    Returns:
        The ``ref.statuses.id`` values this row's TYPE forbids it settling
        into -- exactly one member, for either type.
    """
    type_specific = frozenset({
        ref_cache.status_id(StatusEnum.DONE),
        ref_cache.status_id(StatusEnum.RECEIVED),
    })
    return type_specific - {settled_status_id(txn)}


def reject_mismatched_settled_status(
    txn: Transaction, new_status_id: int,
) -> None:
    """Refuse a settled status that contradicts the row's TYPE.

    :func:`settled_status_id` is the rule -- income settles as Received, an
    expense as Paid -- and it is the verb's to apply, so a door that asks for
    the OTHER one is asking for something the domain does not have.  The
    alternative to refusing is silent substitution: the row lands in a status
    the user did not pick, with nothing said about it.

    **The state machine cannot make this judgement**, and that is why the rule
    is here.  Its transaction map admits Projected -> Paid AND Projected ->
    Received because it is keyed on the STATUS, not on the row: it never sees
    ``transaction_type_id``.  So the two facts have to meet somewhere, and this
    is the only place that holds both.

    **It refuses nothing that exists.**  Measured on production: 17 rows carry
    an income type in the Paid status and all 17 are transfer SHADOWS, whose
    settle goes through ``transfer_service`` and never reaches here (a transfer
    sets Paid on both legs deliberately -- the income/expense split is
    meaningless for a pair whose whole point is that one leg is each).  Every
    one of the 143 non-shadow settled rows agrees with its own type.

    No screen offers the other one, so reaching this refusal takes a crafted
    request: a designed 400 rather than a programming error.

    Args:
        txn: The row being settled, read for ``is_income``.
        new_status_id: The settled status the door asked for.

    Raises:
        ValidationError: When *new_status_id* is a settled status other than
            the one this row's type takes.
    """
    if new_status_id not in _mismatched_settled_status_ids(txn):
        return
    kind = "Income" if txn.is_income else "An expense"
    takes = settled_status_member(txn).value
    raise ValidationError(
        f"{kind} settles as {takes}.  Transaction {txn.id} was asked to "
        f"settle as status {new_status_id} instead."
    )


def verify_requested_status(txn: Transaction, requested: int) -> None:
    """Refuse a move the window asks for that the row cannot make, in plain words.

    The state machine grades the move on the STORED status
    (``state_machine.verify_transition``), and its sentence names that status,
    so on a row put on the card it said "from Paid" in a cell labelled Credit
    (review L4 of task#3054).  A paid row has one move, taking its payment
    back, so another asked of it is told that (step#6229), or why it may not
    be taken back (``status_seam.undo_refusal``); every other row keeps the
    state machine's sentence.  (A posted Credit had a sentence of its own
    until ruling#5810 took Credit out of ``ref.statuses``: no option posts
    one.)

    The PATCH door's early check, for error precedence (``routes/transactions/
    _gates``); the status seam re-runs the state machine's own.

    Args:
        txn: The row the window was drawn for, before any field is written.
        requested: The ``ref.statuses.id`` its button posted.

    Raises:
        ValidationError: When the state machine refuses the move.  A 400 at
            the route.
        AmountUnresolvable: From ``status_seam.undo_refusal``.
        UnsupportedStateError: From ``status_seam.undo_refusal``.
    """
    try:
        verify_transition(txn, requested)
    except ValidationError as refusal:
        if txn.status is None or not txn.status.is_settled:
            raise
        way = undo_refusal(txn) or (
            f"To give it another status, {undo_act(txn)} first."
        )
        raise ValidationError(
            f"{txn.name} is {txn.status.name.lower()}. {way}"
        ) from refusal
