"""
Shekel Budget App -- Entry service: what a PURCHASE WRITE may not do.

**Split out of :mod:`._doors` at plan step X-au-j**, whose N-323 predicate took
that module past ``max-module-lines`` -- it sat at exactly 1000 of 1000, which
this project's own rule calls a cap reached rather than headroom.  The cut is by
what each function DECIDES rather than by size, the same seam
:mod:`app.services.status_seam._refusals` was cut on: *"they are gathered here
because they are one subject"*.

The subject here is what a purchase write may not do.  Nothing in this module
writes, flushes, or resolves a figure: each function reads the state a door is
about to change and RAISES, or returns.  A door composes them ahead of any
mutation, so a refused call leaves the session untouched.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows and plain data in, a
raise or ``None`` out; no Flask import, no writes.
"""

from datetime import date
from decimal import Decimal

from app.enums import CardItemKindEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import transfer_legs
from app.services.status_seam import undo_act, undo_refusal
from app.utils.balance_predicates import is_cancelled
from app.utils.dates import display_today
from app.utils.hidden_row import HiddenRow


def purchases_are_closed(txn: Transaction) -> bool:
    """Return whether *txn*'s purchases may not change.

    **One rule for every act and every reader** (**ruling#4901**): the
    purchase doors refuse an add, an edit and a delete on it, the purchase list
    prints :func:`closed_purchases_refusal`'s sentence where the add form would
    stand (:class:`~app.services.entry_service._removals.PurchaseControls`),
    and the statement matcher asks it before it offers a row a purchase or
    promises to take one back.

    **What decides it is what the row RECORDS, never that it has settled.**  A
    settled row records what moved in one of two ways:

    * **As its purchases**: ``Sigma(entries)``
      (:func:`app.services.row_valuation.settled_figure`).  Each purchase is a
      movement of its own and the row books nothing (ruling **R-BAL80**), so an
      add, a re-price or a delete moves exactly that purchase's money and the
      record follows.  So does the budget such an envelope carried forward,
      derived from it each time it is read (plan step ``balance:X-ax``,
      **ruling#3973**).  Worked: `$57.96` spent of a carried `$500.00` envelope
      leaves the next one worth `$942.04`; corrected to `$67.96` it is worth
      `$932.04`.  A close of nothing is such a row too (ruling **R-BAL82**).
    * **As one fixed figure**: the covering movement the status seam wrote for
      a row that held no purchase.  A purchase beside it would be counted
      twice.  Worked: a `$600.00` purchase under a `$500.00` close reads
      `-$1,100.00`.  **Nothing else refuses that**, no constraint and no
      reader, so this function is the guarantee.  The status seam refuses the
      same pair from the other side, a figure typed over purchases (ruling
      **R-BAL78**).

    **A typed re-price was refused on every settled row until
    ruling#4901** (finding **N-229**; ruling **R-GE** let only a bank statement
    through).  A delete and a fresh add reached the same end and neither was
    refused, so the refusal protected nothing.  Its remedy, set the row back
    and mark it paid again, lost what a carried envelope had carried: setting
    it back undoes the carry (**ruling#3977**), and Mark Paid makes none.

    Args:
        txn: The purchase's row.  Its ``status`` is read, and the ``entries``
            of a settled one.

    Returns:
        ``True`` when no purchase of it may be added, changed or removed.
    """
    return (
        txn.status is not None
        and txn.status.is_settled
        and bool(txn.covering_movements)
    )


def closed_purchases_refusal(txn: Transaction) -> "str | None":
    """Return why *txn*'s purchases may not change, or ``None`` where they may.

    The words of :func:`purchases_are_closed`, with the remedy that keeps the
    money: undo the payment, make the change, and mark it paid again, or carry
    it forward again where it was carried.  Where the undo itself is refused,
    that refusal is said instead (``status_seam.undo_refusal``, step#6229), so
    the remedy is named only where it works.

    It answers where a door raises, because two readers need the answer before
    anything is written: the purchase list, and the matcher's undo, which must
    not promise a removal its press would refuse.

    Args:
        txn: The purchase's row.  Its ``status`` is read, and the ``entries``
            of a settled one.

    Returns:
        The refusal, naming the row, or ``None``.

    Raises:
        AmountUnresolvable: From ``status_seam.undo_refusal``.
        UnsupportedStateError: From ``status_seam.undo_refusal``.
    """
    if not purchases_are_closed(txn):
        return None
    undo = undo_act(txn).capitalize()
    remedy = undo_refusal(txn) or (
        f"{undo}, make the change, and mark it paid again: it then records "
        "what its purchases add up to."
        if txn.rolled_into_id is None else
        f"{undo}, make the change, and carry it forward again. The undo takes "
        "what it carried out of the next paycheck, and marking it paid does "
        "not put that back."
    )
    return (
        f"{txn.name} has settled and records a fixed figure, so no purchase "
        "can be added to it, changed or removed: that figure would not move "
        f"with its purchases. {remedy}"
    )


def cancelled_purchase_refusal(txn: Transaction) -> "str | None":
    """Return why a cancelled *txn* takes no new purchase, or ``None`` where it is not one.

    It expects no spending, so a purchase belongs under a live item.  An add's
    alone: a purchase already there counts whatever became of its item
    (step#6230), and may be corrected or removed.

    Args:
        txn: The row a purchase would be added to.

    Returns:
        The refusal, naming the row and what to do first, or ``None``.
    """
    if not is_cancelled(txn):
        return None
    return (
        f"{txn.name} is cancelled, so it takes no new purchase. Undo the "
        "cancel first."
    )


def hand_purchase_refusal(
    txn: Transaction, *, item: "CardItemKindEnum | None",
) -> "str | None":
    """Return why the owner may add no purchase to *txn* by hand, or ``None``.

    What the purchase list prints where its Add form would stand and the add
    route refuses with.  Every row :func:`closed_purchases_refusal` closes,
    and a card's Cash back row besides (step#1038): its entries are the cash
    back the card has redeemed, and the one door that records one by hand is
    Redeem on the card's page, which dates it, files it under the row of its
    own paycheck and makes that row where there is none.  A
    redemption already there is corrected or deleted like any purchase, so
    this is asked of an add alone, and of the owner's own: the writer of a
    redemption (``card_cash_back.place_redemption``) adds through the same
    door and is not refused.

    **A card's Interest or Fees row takes one** (step#1247's decision): no
    other door records by hand a charge no statement shows.

    Then a cancelled row (:func:`cancelled_purchase_refusal`, step#6583),
    last, because its sentence sends the owner to undo the cancel, and a
    Cash back row takes no purchase by hand once that is done.

    Args:
        txn: The row a purchase would be added to.
        item: Which of its card's own items it is a row of, or ``None``
            (``card_item.item_kinds_of_rows``), asked by the caller because a
            screen asks it of every row it draws at once.

    Returns:
        The refusal, naming the row, or ``None``.
    """
    closed = closed_purchases_refusal(txn)
    if closed is not None:
        return closed
    if item is CardItemKindEnum.CASH_BACK:
        return (
            f"{txn.name} lists the cash back your card has redeemed.  Record a "
            f"redemption with Redeem on the card's page."
        )
    return cancelled_purchase_refusal(txn)


def _reject_closed_purchases(txn: Transaction) -> None:
    """Raise :func:`closed_purchases_refusal`'s answer, for the three doors that write.

    Args:
        txn: The row the purchase belongs to, or would.

    Raises:
        ValidationError: When the row's purchases may not change.
    """
    refusal = closed_purchases_refusal(txn)
    if refusal is not None:
        raise ValidationError(refusal)


def deleted_row_purchase_refusal(gone: HiddenRow) -> str:
    """Return the sentence a purchase on a hidden row is refused with.

    **One sentence for the two places that refuse it**: the purchase door
    (:func:`app.services.entry_service.create_entry`, ruling **R-CC89**'s
    third layer), and the add-purchase route, which shows it where the
    purchase list stood for a row that is gone (rulings **R-CC101**,
    **R-CC103**, **R-CC104**).  The status seam's
    ``deleted_row_payment_refusal`` is its twin for a payment.  Named, never
    numbered (ruling **R-CC98**), in the words ruling **R-CC96** quotes:
    *"Groceries was deleted: a purchase cannot be recorded under it"* -- or
    "was archived" where the row's recurring item is (ruling **R-CC107**).

    It takes a :class:`~app.utils.hidden_row.HiddenRow` rather than the row
    because a one-off row's delete removes the row from the table: the route
    read the name while the row was live, and after the delete there is no row
    left to hand over.  Whoever builds the value asks the one read it needs;
    this module reads nothing.

    Args:
        gone: The hidden row's name, and whether its recurring item is
            archived.

    Returns:
        The refusal, naming the row.
    """
    return (
        f"{gone.name} {gone.went}: a purchase cannot be recorded under it.  "
        "Reload the page."
    )


def _reject_zero_amount(amount: Decimal | None) -> None:
    """Refuse a purchase worth nothing -- ruling **bank_import:R-II**.

    **The table's own invariant, stated where every caller meets it.**
    ``ck_transaction_entries_positive_amount`` is ``amount <> 0`` since
    migration ``b8e4c1f7a903``, and a constraint is a backstop rather than a
    door: a zero reaching the database arrives as an ``IntegrityError``, which
    the route layer renders as *Something went wrong* over a traceback for what
    is an ordinary bad input.  Both write doors ask this instead, so the
    refusal is a ``ValidationError`` naming the field.

    **It is the NON-ZERO rule and deliberately not the positive one.**  R-II
    splits the two by tier and the split is the ruling's point: *a purchase
    worth nothing is not a purchase* is a fact about the row, so it belongs
    here, on the path the bank-import door takes as well as the form; *a typed
    negative is a typo* is a fact about a hand-entry FORM composing a new
    purchase, so it stays on that form (``EntryCreateSchema``, the
    add-purchase input's ``min``).  Stating positivity here would refuse the
    refund this whole plan step exists to record.

    Args:
        amount: The submitted amount, or ``None`` where the caller is not
            setting one -- a partial update that leaves ``amount`` alone must
            not be refused for a value it is not writing, which is the same
            narrowing :func:`_reject_future_purchase_date` gets at its update
            call site.

    Raises:
        ValidationError: When *amount* is exactly zero.
    """
    if amount is not None and amount == 0:
        raise ValidationError(
            "A purchase amount cannot be zero. Enter what the purchase cost, "
            "or what a refund returned as a negative amount."
        )


def _reject_future_purchase_date(purchased_on: date) -> None:
    """Refuse a purchase dated after the user's today (ruling R-M).

    The ONE statement of "a purchase entry records a purchase that HAPPENED",
    shared by both write doors (:func:`create_entry` and :func:`update_entry`)
    so the boundary cannot hold on one and not the other -- the same
    both-doors-one-derivation shape ruling R-C's origination guard uses.

    **Why the source and not the reader** (ruling R-M, whose work shipped at
    plan step S1-c, so it is recorded in
    ``docs/audits/balance_architecture/archive/phase_x_as_built_2026-08-04.md``
    Section 3 rather than in the live README).  A future
    purchase is not merely odd data: it moves a rendered balance.  The
    projection holds back
    ``max(estimated - settled_debit - credit, outstanding_debit)`` for a
    still-projected envelope, so an entry dated ahead changes today's balance in
    EITHER direction depending only on whether it is on a card -- measured on the live
    Groceries envelope (``$780.00`` budgeted, ``$60.55`` held back): a
    ``$150.00`` future debit takes the reservation to ``$150.00`` through the
    ``max()`` floor (``-$89.45`` on the balance), while the same amount ticked
    CC takes it to ``$0.00`` (``+$60.55``).  Refusing it here is what lets the
    reservation's ``as_of`` window -- the parameter the calendar passed and the
    grid did not, which was the divergence itself -- stay DELETED at plan step
    X-c2 rather than ruled.

    **This guard survived the 2026-08-01 re-ruling of R-M, and it survived by
    moving onto the column it was always about.**  R-M and ruling R-DH (e) had
    been defining ONE column two ways -- "the day the purchase happened, never
    in the future" and "the day the money hit the account, one to two days
    later for a debit card".  The column split rather than the guard bending:
    ``purchased_on`` keeps this boundary intact and ``settled_on`` carries the
    posting day, so the forward case the developer needs to express has its own
    field and this one no longer has to admit a forecast.  Widening THIS bound
    was rejected: the column would then mean "purchase day" on some rows and
    "posting day" on others, with nothing in the schema recording which, and
    the remaining-budget figure and the out-of-period warning both read it as
    the purchase day.

    Backdating stays fully allowed, and is used: a purchase logged days after it
    happened, or one dated into the previous pay period, is ordinary (the real
    2026-05-21 Groceries row carries entries from 05-18).  A purchase you have
    not made yet is the envelope's remaining BUDGET, which the row already
    models.

    The comparison is against :func:`~app.utils.dates.display_today` -- the
    user's wall-clock date, not the server's UTC one -- because
    ``purchased_on`` is a civil date the user types on their own clock.
    Judging it in UTC would refuse a legitimate same-day entry for the hours
    the two frames disagree.

    Args:
        purchased_on: The civil date the caller wants the entry to carry.

    Raises:
        ValidationError: When *purchased_on* is after the user's today.  The
            message carries both dates so the surface can show what was
            rejected and what the boundary was.
    """
    today = display_today()
    if purchased_on > today:
        raise ValidationError(
            f"A purchase entry records a purchase that has already happened, "
            f"so its date cannot be in the future: {purchased_on.isoformat()} "
            f"is after today ({today.isoformat()}).  Log the purchase when it "
            f"happens; money you have not spent yet is already held back by "
            f"this row's remaining budget.  If the purchase is made but has "
            f"not reached your bank yet, that is what the posting date is for."
        )


def _reject_future_posting_day(settled_on: "date | None") -> None:
    """Refuse a bank posting day after the user's today -- ruling **R-FM**.

    The purchase twin of
    :func:`app.services.status_seam.reject_future_settle_day`, and it arrived at
    plan step X-f3b because that step INVERTED the reason this column had no
    upper bound: a forward day was conservative while a purchase was not a cash
    movement, and now RELEASES the reservation today while booking the cash
    later.  The argument is stated once, at the rule it is about
    (``cash_ledger._amounts._entry_aware_amount``), rather than a second time
    here.  A purchase the bank has not taken yet leaves ``settled_on`` NULL,
    which is what that state has always meant, so nothing expressible is lost;
    measured before the bound was added, ZERO of 91 production purchases carried
    a forward day.

    The clock is the USER's (:func:`~app.utils.dates.display_today`), for the
    reason :func:`_reject_future_purchase_date` beside it states.

    Args:
        settled_on: The posting day the caller wants the entry to carry, or
            ``None`` to clear it (always allowed -- it is the outstanding
            state).

    Raises:
        ValidationError: When *settled_on* is after the user's today.
    """
    if settled_on is None:
        return
    today = display_today()
    if settled_on > today:
        raise ValidationError(
            f"A posting date records the day your bank TOOK the money, so it "
            f"cannot be in the future: {settled_on.isoformat()} is after today "
            f"({today.isoformat()}).  Leave the posting date empty until you "
            f"see the purchase on a statement: Shekel counts the purchase "
            f"without one."
        )


def _reject_settled_before_purchase(
    purchased_on: date, settled_on: date | None,
) -> None:
    """Refuse a posting day earlier than the purchase it belongs to.

    Money cannot leave the account before it was spent.  The database carries
    the same rule as ``ck_transaction_entries_settled_not_before_purchase`` and
    that constraint is the backstop; this is the door, so the user gets a
    message naming both dates instead of a 500 from an ``IntegrityError``.

    It is checked against the RESULTING pair rather than the submitted one,
    because either side can move: editing a purchase's date backwards past a
    posting day already recorded breaks the invariant just as surely as
    entering an early posting day does.

    The UPPER bound is :func:`_reject_future_posting_day`'s and it arrived at
    plan step X-f3b (ruling **R-FM**), which inverted the reason there was
    none: a recorded posting day is now the moment the money leaves the book,
    so a forward one takes already-spent money out of today's projection instead
    of holding it conservatively.  The two bounds are separate functions because
    they are separate rules -- this one is about a PAIR of the row's own dates
    and that one is about the clock -- and both are checked on the RESULT of an
    update rather than on its submission.

    Args:
        purchased_on: The day the purchase was made, after any pending update.
        settled_on: The day the bank took it, after any pending update, or
            ``None`` when it has not been observed.

    Raises:
        ValidationError: When *settled_on* precedes *purchased_on*.
    """
    if settled_on is not None and settled_on < purchased_on:
        raise ValidationError(
            f"A purchase cannot reach your bank before you make it: "
            f"{settled_on.isoformat()} is earlier than the purchase date "
            f"({purchased_on.isoformat()}).  Correct whichever of the two is "
            f"wrong."
        )


def _reject_tick_beside_another_account(
    account_id: int, row_account_id: int,
) -> None:
    """Refuse the add form's CC tick beside a "Paid from" other than the row's account.

    Plan step ``credit_card:CC-5-2``, ruling **R-CC15**: a card swipe in a
    checking envelope is a movement ON the card, named by the purchase's own
    ``account_id``.  The add form draws the CC tick and "Paid from" together
    (task#2930), and each would say where the money went, so a submission
    naming both is refused rather than one of them silently ignored.  The
    edit form draws no "Paid from": its tick MOVES the purchase (task#3142).

    Args:
        account_id: The account "Paid from" names, or the row's own where it
            names none.
        row_account_id: The purchase's parent row's account, which the refusal
            names: the one "Paid from" says when nothing was picked.

    Raises:
        ValidationError: When the two accounts differ.
    """
    if account_id != row_account_id:
        rows_own = db.session.get(Account, row_account_id).name
        raise ValidationError(
            "Tick CC or pick another account under \"Paid from\", not both: CC "
            "says a purchase went on a card. If this one did, keep CC and set "
            f"\"Paid from\" back to {rows_own}; if it did not, untick CC."
        )


def _reject_settlement_record(entry: TransactionEntry) -> None:
    """Refuse an entry-door write to a row's own SETTLEMENT RECORD.

    Plan step **X-bi-3a**, ruling **R-BAL39**: a bill (or an envelope closed
    empty) settling on the MANUAL branch has its figure mirrored as ONE
    covering movement, written and kept in step by the status seam alone --
    the settle writes it, a day or figure correction on the row moves it, and
    an undo or a ``$0.00`` correction takes it off the books (step#6229).
    Since plan step **X-bi-3e-2** no purchase list renders it (every purchase-meaning reader
    asks ``Transaction.purchases``, ruling **R-BAL68**), so a door reaches it
    by a crafted id alone; an edit or delete would still move the row's
    money out from under its own record: the day the money moved is the
    ROW's to state (its settle day), and the figure is the settle's.
    Refused by name, with the door that owns the act.

    **The name is the movement's PARENT's, asked of**
    :func:`app.services.transfer_legs.movement_parent` **since plan step
    ``balance:X-bi-6-4c-4``** (ruling **R-BAL160**): a plan row's own name,
    or for a transfer's payment its LEG's label -- the one the grid shows,
    composed from the endpoints' current names -- where it read the shadow
    row's stored copy of that label.  Byte-identical wherever no account was
    renamed since its transfer was written (0 of 40 transfer payments differ
    on the 2026-09-30 00:11 production dump), and the one read of a
    movement's parent ``X-bi-6-4d`` re-points when a transfer's payment has
    no row at all.

    **The advice is the PARENT's too since leaf ``X-bi-6-4d-1``**: a
    transfer's payment is corrected on the TRANSFER -- its "Money moved on"
    box for that side's account and its "Amount moved", the labels its page shows
    while the transfer is marked paid -- and a transfer has no purchases to
    be closed from, so the row's advice ("edit the row's settle day ...
    closing the row from its own purchases") named acts no transfer has.  It
    says only where the record is changed, not every way it can leave the
    books (a hard delete of the transfer also takes it).  Both sentences
    start with the parent's name, so a reader matching "This is the payment
    record of <name>," reads either.

    Args:
        entry: The purchase the door was asked to write.

    Raises:
        ValidationError: When *entry* is its parent's settlement record.
    """
    if not entry.covers_settlement:
        return
    parent = transfer_legs.movement_parent(entry)
    if isinstance(parent, transfer_legs.TransferLeg):
        raise ValidationError(
            f"This is the payment record of {parent.name}, written when "
            "that transfer was marked paid. It is not a purchase: change it "
            "on the transfer itself, through its \"Money moved on\" day "
            f"for {parent.account.name} and its \"Amount moved\", which the "
            "transfer shows while it is marked paid."
        )
    raise ValidationError(
        f"This is the payment record of {parent.name}, "
        "written when that row was marked paid. "
        "It is not a purchase: change its day, its amount or its account on "
        "the row itself, which shows them while it is marked paid."
    )
