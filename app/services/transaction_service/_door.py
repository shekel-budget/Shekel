"""
Shekel Budget App -- Transaction Service: what a DOOR's requested status means

The route layer's ONE status entry point.  A door states the status the USER
asked for; :func:`apply_requested_status` decides what applying it means --
dispatching a settle to the verb, and every other change to the status seam.
What a REVERT undoes is the status seam's, in one statement with the status
itself (plan step X-au-c3): leaving the settled band releases the whole
settlement record.

**It exists because a ROUTE was making that decision, and making it wrong**
(finding **N-219**, plan step X-ap): the transaction PATCH handler called the
status seam directly, so marking a row Paid from the full-edit popover flipped
the status without asking what the row was WORTH.

Flask-isolated: plain data and ORM rows in, mutations applied in place, no
``request`` / ``session`` imports, no commit.
"""

from dataclasses import dataclass, replace
from datetime import date

from app.exceptions import ValidationError
from app.extensions import db
from app.services.account_projection import is_revolving
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.match_press import Press
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.movement_account import admitted_payment_account_id
from app.services.row_valuation import settled_figure
from app.services.settle_day import SettleDay
from app.services.stated_figure import StatedFigure
from app.services.status_seam import (
    Settlement,
    apply_status_change,
    correction_record,
    figure_for_status,
    recorded_settlement,
    tender_account_id_of,
    tender_for_status,
)
from app.services.transaction_service._card_day import past_the_opening
from app.services.transaction_service._row_rules import settles_from_entries
from app.services.transaction_service._settle import settle_transaction
from app.services.transaction_service._status_rules import (
    reject_mismatched_settled_status,
)
from app.utils.balance_predicates import enters_settled_band


@dataclass(frozen=True)
class StatedRecord:
    """What a DOOR states the settlement record IS: its figure and its tender.

    The two facts of a row's record a submission can state or correct -- what
    moved and the account it moved through -- which the settle arm hands the
    verb and the identity arm turns into one corrected record
    (:func:`_correction_for_status`).  One value because the two always
    travel together through :func:`apply_requested_status`; it was two
    keywords until plan step ``credit_card:CC-5-4a-5`` gave that door a
    sixth argument (the parameter object a public function over the limit
    takes).  The DAY is not in it: it is the assertion, not the record.

    Attributes:
        figure: The figure the door STATED and who wrote it
            (:class:`~app.services.stated_figure.StatedFigure`): ``typed``
            from the popover, ``observed`` from the statement matcher's
            transaction arm (plan step **X-bi-3e-1**, ruling **R-BAL61**).
            Read by the SETTLE arm, which decides whether it is a correction
            to record, and by the identity arm, which records it as one on a
            row staying settled; ``None`` means nobody stated one, and the
            settle records what it resolved instead.  Every other status
            change ignores it, because a figure records what MOVED and
            nothing else here moves money.
        tender_account_id: The account the door named as the one the money
            MOVED THROUGH (plan step ``credit_card:CC-5-3``): the popover's
            "Paid from" picker, posted on every Save and preselected from
            what the row records -- the one door that names one since plan
            step ``credit_card:CC-5-4a-5`` (leaf 5c-2a, ruling **R-CC137**),
            when the statement matcher stopped naming its own account.
            Read by the SETTLE arm, which hands it to the verb, and by the
            identity arm, which re-points a settled row's covering movement
            when it names an account other than the recorded one, a card's
            among them (ruling#6496);
            ``None`` means nobody named one.
    """

    figure: StatedFigure | None = None
    tender_account_id: int | None = None


#: A door that states nothing about the record -- a revert, a cancel, a
#: status the door asked for with no figure and no tender.
NOTHING_STATED = StatedRecord()


def apply_requested_status(
    txn: Transaction,
    new_status_id: int,
    *,
    settle_day: SettleDay | None = None,
    stated: StatedRecord = NOTHING_STATED,
    press: Press | None = None,
) -> None:
    """Apply the status a DOOR requested: a settle through the verb, else the seam.

    **The route layer's ONE status entry point, and the reason it exists is
    that a route was deciding what a status change MEANS.**  The transaction
    PATCH handler and the cancel handler each called
    ``status_seam.apply_status_change`` directly -- the MECHANICS primitive,
    which verifies the transition, assigns the column and maintains the settle
    day, and deliberately does nothing else.  For "the user cancelled this row"
    the mechanics ARE the whole act.  For "the user marked this row Paid" they
    are not: settling also decides what the row is WORTH
    (:func:`._settle.settle_transaction`), and a door that flips the status without
    asking books whatever figure the row happened to be carrying.  That is
    finding **N-219** on the transaction PATCH door, and the shape of it is a
    ROUTE holding a money rule -- this arc's own root cause 1.

    So the routes stop choosing.  A door states the status the USER asked for
    and this decides what applying it means.  After plan step X-ap the only
    ``app/`` callers of the seam are this function, :func:`._settle.settle_transaction`,
    :func:`._envelope_close.settle_from_entries` and ``transfer_service._status`` (a transfer,
    one row, which settles through ``transfer_service`` because every write of a
    transfer does: the transfer paragraph of ``CLAUDE.md``'s Architecture) -- so
    a FOURTH transaction settle door cannot be opened by reaching for the obvious
    primitive, which is how the third one was.  ``credit_workflow`` was a
    fourth caller, an old Credit row's revert, until step#1034 deleted it.

    **It reconciled the stored ledger too, until task#3097** deleted
    that reconcile with the stored ledger's transaction doors
    (ruling#2911, option A).  The worked-out ledger reads the records the seam
    writes, so nothing a door does after this call, nor the order it does it
    in, has a ledger to keep in step.

    Does NOT flush or commit -- the caller owns the session boundary.

    Args:
        txn: The transaction whose status the door is changing.  Must be a
            REGULAR row: a transfer's status is the transfer's own
            (``transfer_service.update_transfer``), and no row names a
            transfer since plan step ``balance:X-bi-6-5`` dropped the column
            (``balance:X-bi-6-4d-2`` deleted the shadows).
        new_status_id: The ``ref.statuses.id`` the door asked for -- the
            SUBMITTED status when the form carried one, else the row's own (an
            edit that changes only the settle day is an identity transition).
        settle_day: The civil day the money moved and HOW that day is known
            (:class:`app.services.settle_day.SettleDay`), when the door knows
            it, after the door's own
            :func:`app.services.status_seam.settle_day_for_status` reading of
            the submission -- which is what stamps the ``entered`` basis on a
            day that came out of a date box.  ``None`` leaves the seam's rule in
            force.
        stated: The figure and the tender the door states for the record
            (:class:`StatedRecord`, whose attributes say how each arm reads
            them); :data:`NOTHING_STATED` when it states neither.
        press: The save's :class:`~app.services.match_press.Press` (ruling **R-CC135**), or
            ``None`` when its door named nothing; asked by the act that takes
            the payment out of its matches (``status_seam.apply_status_change``,
            ruling **R-CC127**): an undo, a ``$0.00`` correction or a changed
            "Paid from".  A settle meets no payment, so its verb takes none.

    Raises:
        ValidationError: From an illegal transition, the seam's settle-day
            refusals, or the tender gate.  A 400 at the route.
        NotFoundError: When *stated*'s tender names no account of the row's
            owner.  A 404 at the route.
    """
    # THE DISPATCH, and it is the whole of finding **N-219**'s fix.  Moving a
    # row INTO the settled band is a SETTLE, which decides an amount before it
    # decides a status; every other status change is the mechanics plus
    # whatever the caller stated about what moved.
    if enters_settled_band(txn, new_status_id):
        reject_mismatched_settled_status(txn, new_status_id)
        settle_transaction(
            txn, submitted=stated.figure, settle_day=settle_day,
            tender_account_id=stated.tender_account_id,
        )
        return
    # Everything else is ONE seam pass carrying every fact the door was given:
    # the status, the day, and what the row records as having moved.
    #
    # **It was two passes with an early return between them, and that dropped
    # status changes on the floor** -- measured, not reasoned: a row moving
    # Paid -> Settled (the archive) while carrying a corrected figure recorded
    # the figure, returned, and left the row Paid, answering 200.  The archive
    # WAS offered by the popover's own Status dropdown beside the Actual box,
    # so a user correcting a figure on the way to filing the row away silently
    # got only half of what they asked for.  (That status is deleted at plan
    # step **balance:X-am**; the measurement is quoted as it was taken.  What it
    # established is about the DOOR -- two independent facts in one request are
    # not alternatives -- and the popover still posts a status beside the Actual
    # box on every Save, so the composition it forced is still live.)
    #
    # The revert direction failed the same
    # way one step further out: a service caller reverting a settled row while
    # naming a figure recorded it, posted the ledger difference, and never
    # reverted -- booking money for a row it had just been told had not moved.
    #
    # The cause was treating a CORRECTION and a STATUS CHANGE as alternatives.
    # They are independent facts, and the seam already takes both in one call
    # -- which is what makes "a settled row states what moved" its property
    # rather than a convention each door keeps.
    #
    # **A figure on a row STAYING in the settled band is a CORRECTION to what
    # it recorded**, and it is applied rather than refused (developer ruling,
    # 2026-08-17).  The estimate and the actual are two different facts about a
    # row and get two different boxes: editing the estimate is a budget
    # decision and touches nothing that moved, and editing the actual states
    # what the bank really took.  Correcting a figure therefore does not
    # require undoing the payment, which takes the whole of it away
    # (step#6229) -- the one act of this door that removes what a row recorded.
    settlement = _correction_for_status(
        txn, new_status_id, stated, settle_day=settle_day,
    )
    apply_status_change(
        txn, new_status_id, settle_day=settle_day, settlement=settlement,
        press=press,
    )


def _correction_for_status(
    txn: Transaction,
    new_status_id: int,
    stated: StatedRecord,
    *,
    settle_day: SettleDay | None,
) -> Settlement | None:
    """Return the record a submitted figure or tender makes on *txn*, or ``None``.

    **The Actual box's write rule for a plain row** (developer ruling,
    2026-08-17): a settled row's figure is an observation about the bank, and
    an observation gets corrected when the statement disagrees.  Its sibling
    for the other half of the same assertion is the transfer's day correction
    (a stated side's day through
    :func:`app.services.transfer_service._status.apply_status_to_all_three`),
    which corrects the DAY on the identical argument.  **And the "Paid from"
    picker's, since plan step ``credit_card:CC-5-3``**: which account the
    money moved through is the record's third fact, observed the same way
    and corrected in place on the same argument -- a tender naming an account
    other than the recorded one re-points the covering movement (the seam's
    ``_re_point``), and rides the same record the figure does, so the two are
    written in ONE seam pass exactly as the status and the figure are.

    **It resolves rather than writes**, and that is what lets the caller hand
    the status and the record to the seam in ONE pass.  An earlier shape wrote
    the record itself and returned, so a status change arriving in the same
    request was never applied at all -- see :func:`apply_requested_status` for
    the two measured failures.

    **Every refusal is asked BEFORE the caller's seam call**, so a refused
    request leaves the row untouched.  That ordering is the reason this is a
    separate function rather than three guards inlined among the writes.

    The echo rule and the ``corrected`` basis are
    :func:`app.services.status_seam.correction_record`'s, stated once for both
    tables; the tender's echo rule is
    :func:`app.services.status_seam.tender_for_status`'s; the refusals below
    are this table's.

    Args:
        txn: The row the figure arrived for.
        new_status_id: The ``ref.statuses.id`` the row is moving to -- the
            SUBMITTED status when the form carried one, else the row's own.
        stated: The figure and the account the door stated, each ``None``
            where it stated none.
        settle_day: The day the same save states, or ``None`` when it states
            none and the row keeps its own: the day a payment moved onto a
            card is graded on (:func:`_reject_a_day_the_card_holds`).

    Returns:
        A :class:`~app.services.status_seam.Settlement` -- ``corrected`` and
        carrying the stated source when a figure arrived, else the row's own
        record -- with the re-pointed tender when one arrived; or ``None``
        when nothing arrived or everything that did is an echo of what the
        row already records.

    Raises:
        ValidationError: When the status settles nothing (propagated from
            :func:`~app.services.status_seam.reject_figure_without_settled_status`
            / :func:`~app.services.status_seam.reject_tender_without_settled_status`),
            when the row takes its
            figure from its own purchases, when a tender arrives for a row
            recording no payment movement, from the tender gate, or when the
            tender is a card whose opening balance holds the payment's day.
        NotFoundError: When *tender_account_id* names no account of the row's
            owner (the gate's 404).
    """
    # The SUBMISSION's own reading, echo-aware: a figure counts where the row
    # settles or stays settled, an untouched box on the way OUT of the band is
    # dropped (ruling **R-EG**), and a figure the user CHANGED beside a revert
    # is refused rather than discarded.  It lives at the door rather than at the
    # route because only here is the row in hand, and the comparison is against
    # what the row RECORDS -- which is what the box was prefilled from.  The
    # tender's reading is the same shape against the same record.  Read ONCE:
    # the echo rule below compares against the same figure.
    recorded = settled_figure(txn)
    figure = figure_for_status(txn, new_status_id, stated.figure, recorded)
    tender = tender_for_status(
        txn, new_status_id, stated.tender_account_id, tender_account_id_of(txn),
    )
    if figure is None and tender is None:
        return None
    # **The door owns its own precondition**, which is the rule
    # :func:`._row_rules.reject_unsettleable` states for the settle verbs: an
    # envelope's figure IS the sum of its purchases (ruling **R-FF**), so a
    # typed one would be written and then contradicted by the row's own
    # children -- and its purchases each carry their own account, so there is
    # no ONE tender to re-point either.  The PATCH handler refuses both first
    # (the figure with a message naming the purchase list, the account with
    # one naming the purchase's own account); this is the service-tier
    # backstop, so a caller that skips the route cannot write a ``corrected``
    # record onto a row whose figure is derived.
    if settles_from_entries(txn):
        raise ValidationError(
            f"Transaction {txn.id} takes its figure from the purchases "
            "recorded against it, so it has no separate actual to correct "
            "and no single account its money moved through. Record the "
            "purchase, or correct one that is already there.",
        )
    record = (
        correction_record(recorded, figure) if figure is not None else None
    )
    if tender is None:
        return record
    tender = admitted_payment_account_id(txn, tender)
    if record is None:
        # A tender alone: the row's own record, whole, re-pointed.  A settled
        # row records a figure and its source on its covering movement, or --
        # a close of nothing (ruling **R-BAL82**) -- nothing at all, and a
        # record with nothing to book names no tender (``Settlement`` refuses
        # it).  The page of an item closed at $0.00 draws "Paid from" beside
        # its amount, so picking another account and typing no amount is an
        # ordinary Save, and this is what it is told.
        record = recorded_settlement(txn)
        if record is None or record.source is None:
            named = db.session.get(Account, tender).name
            raise ValidationError(
                f"{txn.name} was closed at $0.00, so it has no payment to move "
                f"to {named}. Type the amount that moved too."
            )
    _reject_a_day_the_card_holds(
        txn, tender, txn.settled_on if settle_day is None else settle_day.day,
    )
    return replace(record, account_id=tender)


def _reject_a_day_the_card_holds(
    txn: Transaction, tender: int, day: date,
) -> None:
    """Refuse moving *txn*'s payment onto a card whose opening balance holds *day*.

    A payment dated on or before the day the card's books open is inside the
    balance typed then, or was left out of it as a pending charge, and only the
    owner knows which.  The seam refuses it on every account
    (``cash_ledger.reject_movement_before_books_open``, asked by the write);
    asked here first on a card, it says the way past it too, as a Credit press
    does (``._card_day.past_the_opening``).

    Args:
        txn: The paid row.
        tender: The account its payment moves to, admitted.
        day: The day the payment has once this save lands.

    Raises:
        ValidationError: When *tender* is a card and its books hold *day*.
    """
    account = db.session.get(Account, tender)
    if is_revolving(account):
        reject_movement_before_books_open(
            tender, day,
            remedy=past_the_opening(txn, account, act="save this again"),
        )
