"""
Shekel Budget App -- Transfer Service: WHICH TWO ACCOUNTS a transfer is on

:class:`_Endpoints`, its resolver and its applier -- the leaf that answers
"which account does this transfer's money leave, and which does it arrive at",
and that MOVES a transfer between two pairs of them.

**It exists because a recurring definition states two accounts the write door
could not** (plan step R10-b).  A generated transfer derives six columns from
its template; :func:`app.services.transfer_service.update_transfer` could write
four, so the recurrence engine applied a template's account change by DELETING
every row the definition had generated and re-creating it -- taking each row's
id and its ``notes`` along with it.  Measured on a production clone, one edit of one live template:
51 transfers and 102 shadow rows destroyed and rebuilt to write values identical
to the ones already there, with 51 income legs re-pointed purely as a side
effect.  The same gap made a NON-repeating transfer refuse an account change
outright, so one edit meant two different things depending on whether the
transfer repeated.

Split out of :mod:`._update` at the same step, on the ground every earlier split
from this package used.  Written inline, that module measured 1,018 lines
against pylint's 1,000 cap (it was 805 before this step) -- and finding
**N-152** records that shaving prose is not the answer to that: a package, one
private leaf per responsibility, is.  The seam is the one the responsibility already
draws: :mod:`._update` owns applying an arbitrary field bag and reconciling the
ledger afterwards (until task#3075 deleted the reconcile); which two
accounts the pair sits on, and what a move between them is refused for, is one
question and it is this module's.

**A PAID transfer does not move** (step#6235's Decision, departing from
ruling#927, ruling#1730, ruling#577 and ruling#831 until a page offers the
move): :func:`_resolve_endpoints` refuses it.  Its two payment records are held
to its accounts by a key that carries an account change to them by itself, so
unrefused its money would change accounts with nothing said.  No page asks for
it: the popup states no account, and a definition's edit reaches unpaid
transfers alone.

Flask-isolated like the rest of the package: plain data and ORM rows in,
mutations applied in place, no ``request`` / ``session`` imports, no flush or
commit of its own -- the caller owns the session boundary.  Every GATE in the
update runs before this module writes; the settle's and the status writer's
refusals can fire after it, so a refused update leaves a partial write for the
caller's rollback to discard.
"""

from typing import NamedTuple

from app.exceptions import ValidationError
from app.models.account import Account
from app.models.transfer import Transfer
from app.services.transfer_service._ownership import _get_owned_account
from app.services.transfer_service._validation import reject_unmodeled_source
from app.utils.balance_predicates import settled_status_ids


class _Endpoints(NamedTuple):
    """The two accounts an update LEAVES a transfer on, and whether it moves it.

    **A transfer's endpoints move together or not at all**, because
    ``ck_transfers_different_accounts`` is a rule about the PAIR and because
    each leg's label is composed from BOTH accounts
    (:func:`app.services.transfer_legs.leg_label`).  Passing them as one value
    is what stops a call site pairing a resolved source with an unresolved
    destination.

    Attributes:
        from_account: The account the transfer's money leaves once this update
            lands -- the EXPENSE leg's account.  The transfer's current source
            when the update names none.
        to_account: The account it arrives at -- the INCOME leg's account.
        moves: Whether this update moves the transfer off either account it
            is on -- ``False`` for every update that names no account, or
            names the ones it is already on.  It named the accounts vacated
            (``vacated_source_id``, ``vacated_destination_id``) until
            task#3075: the update's posting reconcile re-derived a
            vacated DESTINATION loan's stored ledger, and that went with the
            stored ledger's transfer doors, leaving one reader,
            :func:`_apply_endpoint_move`, which asks only whether anything
            moves.
    """

    from_account: Account
    to_account: Account
    moves: bool


def _resolve_endpoints(
    transfer: Transfer, user_id: int, updates: "dict[str, object]",
) -> _Endpoints:
    """Resolve and REFUSE the endpoints this update leaves the transfer with.

    **Plan step R10-b, and it exists because the definition states two accounts
    the write door could not.**  A generated transfer derives six columns from
    its template and :func:`update_transfer` could write four; the recurrence
    engine applied the other two -- a template's source and destination -- by
    DELETING every row the definition had generated and building replacements,
    which took each row's id and its notes with it.  Measured on a production clone: a single
    edit of one live template destroyed 51 transfers and 102 shadows to write
    values identical to the ones already there, and moved 51 income legs from
    one account to another purely as a side effect of the rebuild.

    Everything a MOVE must be refused for is asked here, and this function
    WRITES NOTHING -- so a move refused for its own reason leaves the transfer
    and its sides' records exactly as it found them.  **That is not the same
    as saying the whole update is atomic, and an adversarial review of R10-b
    is why the difference is spelled out**: :func:`._update.update_transfer`
    applies the caller-stated facts (the override flag, the endpoints, the
    amount) and only then dispatches the SETTLE, which can still raise -- on
    an illegal transition, an unresolvable figure, or one of the seam's
    settle-day refusals.  So "no write precedes a refusal" holds for every
    gate, and a raise from the settle still leaves a partially-applied
    transfer in the session for the caller's rollback to discard.  The
    amount's own refusal was hoisted into that gate block at this step for
    exactly this reason; the settle's cannot be, because they are
    answers the settle computes.  Nothing is re-asked when neither
    endpoint moves, which is the same discipline
    :func:`_reject_installment_move_before_loan` states for the installment
    fields: a pre-existing arrangement stays editable in every OTHER respect
    rather than being re-graded by an unrelated edit.

    The PARENT's name is not touched here: a transfer's own ``name`` is the
    caller's, and every template-linked transfer carries its definition's, so
    re-deriving it on a move would overwrite a stated fact with a default.
    **For an AD-HOC transfer created without a name that leaves a stale label**
    -- ``create_transfer`` defaults the parent's name from the endpoints, and
    nothing afterwards distinguishes that default from a name the owner typed.
    It is latent rather than live: an ad-hoc transfer reaches this arm from no
    route, and both callers that do reach it are template-linked and state the
    definition's name alongside the accounts.  A LEG's label is not stored at
    all: it is composed from the endpoints' current names at render time
    (:func:`app.services.transfer_legs.leg_label`), so a move re-labels both
    legs with nothing written.

    Args:
        transfer: The transfer, at its pre-update endpoints.
        user_id: The expected owner -- both resulting accounts are re-checked
            against it, so a caller that skips the route cannot re-point a
            transfer at an account across an ownership line.
        updates: The update kwargs as submitted.

    Returns:
        The :class:`_Endpoints` this update leaves the transfer with.

    Raises:
        ValueError: If the transfer is PAID and the update moves it.  No page
            asks for that, so a caller that does is a programming error; the
            module docstring says why it is refused rather than carried.
        NotFoundError: If a submitted account is not *user_id*'s.  The security
            response rule collapses "not found" and "not yours" to one answer.
        ValidationError: If the move would leave the two endpoints equal, or
            if it MOVES the source onto an account no engine models a transfer
            OUT of (:func:`._validation.reject_unmodeled_source`, the ONE set
            both doors call): an amortizing loan -- a disbursement
            (:func:`._validation._reject_transfer_out_of_loan`) -- or, since
            plan step ``credit_card:CC-10``, a credit card -- a cash advance or
            balance transfer (:func:`._validation._reject_transfer_out_of_revolving`).
            A move that leaves the source where it is does not re-ask, for the
            reason the comment at that call states.
    """
    from_id = updates.get("from_account_id", transfer.from_account_id)
    to_id = updates.get("to_account_id", transfer.to_account_id)
    vacated_source = (
        transfer.from_account_id if from_id != transfer.from_account_id
        else None
    )
    vacated_destination = (
        transfer.to_account_id if to_id != transfer.to_account_id else None
    )
    if vacated_source is None and vacated_destination is None:
        return _Endpoints(transfer.from_account, transfer.to_account, False)
    if transfer.status_id in settled_status_ids():
        raise ValueError(
            f"Transfer {transfer.id} is paid, so its accounts cannot be changed "
            f"({transfer.from_account_id} -> {transfer.to_account_id} to "
            f"{from_id} -> {to_id}).  No page offers this yet: the one that does "
            "must move each payment with its account, and free its bank line only "
            "where the page named it (ruling#927, ruling#1730)."
        )
    if from_id == to_id:
        raise ValidationError(
            "Source and destination accounts must be different."
        )
    from_account = _get_owned_account(from_id, user_id, label="Source account")
    to_account = _get_owned_account(
        to_id, user_id, label="Destination account",
    )
    # **Asked only when the SOURCE moves**, which an adversarial review of
    # plan step R10-b corrected (the loan refusal stood here alone then; the
    # composed set inherits its placement).  Asked on any endpoint move, it
    # re-graded an arrangement the edit does not touch: a legacy transfer
    # whose source is an amortizing loan -- written before ``create_transfer``
    # guarded it -- could not move its DESTINATION either, which is the freezing
    # :func:`._validation._reject_installment_move_before_loan` states the
    # discipline against three paragraphs down its own docstring.  (It also
    # made the vacated-source arm of the vacated-loan re-sync unreachable;
    # task#3075 deleted that re-sync.)
    if vacated_source is not None:
        reject_unmodeled_source(from_account)
    return _Endpoints(from_account, to_account, True)


def _apply_endpoint_move(transfer: Transfer, endpoints: _Endpoints) -> None:
    """Move an unpaid transfer onto *endpoints*.

    Both legs move with it: each is derived from the transfer's endpoints
    (:mod:`app.services.transfer_legs`), and an unpaid transfer holds no
    payment record.

    **Applied with the caller-stated facts, ahead of the settle dispatch**, for
    the reason the ``is_override`` arm states: everything between those two
    points is a fact the CALLER stated, and the derivation comes after all of
    them.  The settle builds its own
    :class:`~app.services.cash_ledger.AmountBasis` from the database
    (``._settle.settle``), and that basis resolves an auto-derived loan
    payment's destination loan -- so an update that re-points a payment and
    settles it in one call must have stated the destination first.

    **That is the placement's PRINCIPLE, not a measured defect, and the
    difference is stated rather than blurred.**  Moving the apply after the
    dispatch was tried and the suite stayed green: the only reader that would
    answer differently is the loan's price (``cash_ledger.derive_cash``), and
    reaching it needs a TEMPLATE-linked derive-mode loan payment re-pointed
    between two loans while settling in the same call -- which no route sends
    and the recurrence engine's maintain pass never does, because it settles
    nothing.  The order is kept because a caller-stated fact belongs before the
    derivation that reads it, and this paragraph is what stops the next reader
    concluding it was measured.

    **It assigns the RELATIONSHIP, not the foreign key, and the difference is a
    measured defect.**  SQLAlchemy does not refresh ``Transfer.to_account`` when
    only ``to_account_id`` moves -- not even across the flush that follows -- so
    every reader that asks the ACCOUNT rather than its id saw the account the
    transfer had before the move.  Measured: after re-pointing a Mortgage
    payment at savings, ``xfer.to_account.name`` still answered ``Mortgage``.
    ``._settle.settle``'s auto-derived loan freeze asks the account, so a
    combined move-and-settle would price the payment against the wrong loan.
    (The update's loan sync asked it too, and re-derived whichever loan's
    stored ledger ``to_account`` named, until task#3075 deleted it:
    a move ONTO a loan would have left the NEW loan's ledger unreconciled
    while a move OFF one reconciled the old one by accident.)  Assigning the
    relationship writes both halves at once and leaves nothing to remember.

    Args:
        transfer: The transfer, unpaid where *endpoints* moves it
            (:func:`_resolve_endpoints` refuses a paid one).
        endpoints: The resolved :class:`_Endpoints`; a no-op when it
            ``moves`` nothing, which is every update that names no account.
    """
    if not endpoints.moves:
        return
    if transfer.from_account_id != endpoints.from_account.id:
        # The balance the money had yet to leave was the old account's, and so were the
        # goals it was for.
        transfer.paying_after_balance_id = None
        transfer.from_goal_split_id = None
    transfer.from_account = endpoints.from_account
    if transfer.to_account_id != endpoints.to_account.id:
        # The balance the payment came after was the old account's, and so were the goals.
        transfer.after_balance_id = None
        transfer.to_goal_split_id = None
    transfer.to_account = endpoints.to_account
