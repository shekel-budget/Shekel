"""What ONE candidate is WORTH, and when the app believes its money moved.

The VALUATION half of the offer set, split out of :mod:`._candidates` at plan
step ``credit_card:CC-5-4a-1`` when that module crossed the 1,000-line bound
(ruling **balance:R-IR**: the session that breaks a module is the one that
splits it, by SUBJECT).  The seam is the one :func:`repriced`'s own docstring
has drawn since plan step ``bank_import:X-f6a-3c-2``: *the scope answers WHICH
rows an act may reach; this answers what one of them is WORTH, and the two
must be asked at different moments.*  :mod:`._candidates` keeps the scope --
the arms that decide which rows exist and may be offered, and the claims
that say which are already spoken for -- and calls the constructors here once
per row; the write doors call :func:`repriced` once per act.

**ONE construction per kind, because two callers build each and one of them
writes money with it** (plan step ``bank_import:X-f6a-3c-2``): the offer set
builds a candidate for every row the account holds, and the accept door
re-builds the one to four rows an act names -- through the same function, so
what a row is worth and when the app believes it moved come from one read on
both sides of the money gate.  One constructor per subject of
:class:`~._subjects.RowKind`, and two for the SETTLEMENT because a payment has
two kinds of parent: a PURCHASE (:func:`purchase_candidate`), a Projected
TRANSACTION (:func:`transaction_candidate`), a still-planned transfer LEG
(:func:`~._leg_valuation.leg_candidate`, leaf ``balance:X-bi-6-4c-1``, in its
own module since that leaf took this one past the 1,000-line bound, ruling
**balance:R-IR**: the seam is the kind), and a SETTLEMENT -- a
settled row's covering movement, the subject of every settled match since
ruling **R-CC43** (:func:`settlement_candidate`), or a paid transfer leg's
(:func:`leg_settlement_candidate`).

**Pricing is the cash ledger's and the settle verbs', never restated here.**
A purchase and a covering movement are worth
``cash_ledger.movement_cash_leg`` (ruling **R-BAL35**), the one valuation
the fold and the ledger book for a movement, over its parent -- a row, or
the transfer LEG the movement is the record of.  A Projected row is worth
``cash_ledger.cash_leg_of`` over what its own settle verb says it would book,
and a still-planned leg over what the TRANSFER's would: one price for both,
:func:`~._settle_price.settle_prices`, the item's PARENT's answer from the
settle composition (**ruling#1983**).  A
matcher that computed its own figure could offer a line against a number no
door would book.

**No site here reaches a transfer through its shadow row** (leaf
``balance:X-bi-6-4c-1``, ruling **R-BAL106**): a leg arrives as a
``transfer_legs.TransferLeg`` from the offer set's leg loaders, and every
figure is asked of the leg's transfer (:func:`~._settle_price.settle_prices`)
or of the leg (the cash ledger's producers, which take a leg as a row).

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import TYPE_CHECKING

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services import cash_ledger, transfer_legs
from app.services.settle_day import recorded_settle_day
from app.services.transfer_legs import TransferLeg

from ._leg_valuation import (
    leg_candidate,
    matched_elsewhere,
    repriced_leg,
)
from ._settle_price import settle_prices
from ._subjects import CandidateRow, RowKind

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import PayCalendar


def _day_basis(row) -> SettledDayBasisEnum | None:
    """Return WHICH KIND of settle day *row* records, or ``None`` for none.

    Plan step **X-az**.  ONE reading for both candidate constructors, because a
    transaction and a purchase carry the same pair of columns and answering the
    question twice is two chances to answer it differently -- which is exactly
    what the two ``reconciled_by_id`` tests this replaced were.

    **It reads the stored basis and derives nothing.**  The basis is what the
    row's own settle door recorded: ``observed`` for a day the bank posted,
    ``asserted`` for the day a balance was asserted FOR (an upper bound), and
    ``entered`` for the owner's own.  Nothing here re-classifies, because a
    re-classification is the defect finding **N-332** names.

    Its parameter is the two models' shared
    :class:`~app.models.mixins.SettleDatedMixin`, which is where the pair is
    declared once for both -- so this reads a column set the schema guarantees
    rather than one it happens to share.

    Args:
        row: A :class:`~app.models.transaction.Transaction` or a
            :class:`~app.models.transaction_entry.TransactionEntry`.

    Returns:
        Its :class:`~app.enums.SettledDayBasisEnum` member, or ``None`` when the
        row carries no settle day at all.

    Raises:
        ValueError: When the row carries a day and no basis, or a basis and no
            day (propagated from
            :func:`app.services.settle_day.recorded_settle_day`).  Each table's
            ``ck_*_settle_day_basis_pairing`` makes both unstorable, so reaching
            either means something wrote around every door.
    """
    recorded = recorded_settle_day(row)
    return None if recorded is None else recorded.basis


def purchase_candidate(
    entry: TransactionEntry, calendar: "PayCalendar",
) -> CandidateRow:
    """Return one purchase as the candidate value every consumer here shares.

    **ONE construction, because two callers build it and one of them writes
    money with it** (plan step ``bank_import:X-f6a-3c-2``):
    :func:`~._candidates._purchase_candidates` builds it for every purchase this account
    holds, and :func:`~._create.create_purchase_from_line` builds it for the
    ONE purchase that door has just created -- a row no offer set derived
    before it can contain.  Two constructions would be two answers to what a
    purchase is worth and when the app believes it moved, on the two sides of a
    single match.

    A purchase's cash is :func:`app.services.cash_ledger.movement_cash_leg`
    -- its stored figure in its PARENT's direction, the one valuation every
    reader of a movement shares since plan step ``balance:X-bi-3b`` (ruling
    **R-BAL35**).  This spelled ``-entry.amount`` for itself before that
    step, total over both signs of the figure (it read *"always money
    LEAVING"* until plan step ``bank_import:X-gj-2b-3``; ruling
    **bank_import:R-II** ended that, and a stored refund of ``-28.29`` is a
    ``+28.29`` cash candidate here, which is why :mod:`._already_held`'s
    positive-cash set need not be income) but wrong in direction for a
    movement under an income row.  Every purchase offered here is a DEBIT
    under a CONTRIBUTING expense row (:func:`~._candidates._purchase_candidates`'s filter;
    ``create_entry`` refuses an income parent), so on that set the two agree
    to the cent; the producer is also total where this was not.

    **It takes the calendar since plan step ``bank_import:X-gz``**, for the
    reason its twin always has: the row states the paycheck it is budgeted in
    (ruling **R-BI9**), and a purchase's is its ENVELOPE's --
    ``entry.transaction.pay_period_id``, which every caller already has loaded
    beside the envelope's name.  Unlike the twin it never declines a row
    whose period the calendar lacks: a purchase is dated by its own day, and
    the offer set's period filter is what keeps such a row out of it
    (``TestTheCalendarIsTheOwnershipSCOPE``), so the placement is ``None``
    there and the row is otherwise what it was.

    Args:
        entry: The purchase, with its parent transaction loaded.
        calendar: The pass's
            :class:`~app.services.pay_calendar.PayCalendar`, which the
            envelope's period is read from.

    Returns:
        Its :class:`~._subjects.CandidateRow`.
    """
    return CandidateRow(
        kind=RowKind.PURCHASE,
        row_id=entry.id,
        name=f"{entry.transaction.name}: {entry.description}",
        cash_amount=cash_ledger.movement_cash_leg(entry.transaction, entry),
        settled_on=entry.settled_on,
        is_settled=entry.settled_on is not None,
        parent_id=entry.transaction_id,
        envelope_definition_id=entry.transaction.template_id,
        category_id=entry.transaction.category_id,
        # WHERE it is budgeted: its envelope's paycheck, read off the parent
        # the name already reads (plan step ``bank_import:X-gz``).
        period=calendar.period_by_id(entry.transaction.pay_period_id),
        # A purchase's budget clock is ONE day, so both ends of its window are
        # that day: it is not undated, it is dated on a clock the cash column
        # does not hold (ruling **R-FW**).  ``expected_on`` and
        # ``expected_through`` derive from it.
        purchased_on=entry.purchased_on,
        # WHICH KIND of day ``settled_on`` is, READ rather than inferred (plan
        # step **X-az**, finding **N-332**).  It tested ``reconciled_by_id`` --
        # a different question, WHICH statement was seen to show this money --
        # and that inference was exact over the panel's bound and the bank's
        # observation and blind to the owner's own typed day, which carries no
        # link and so read as an observation.  ``CandidateRow.expected_window``
        # is the single reader and states the measurement.
        # WHICH REVISION the screen is about to show (plan step
        # ``bank_import:X-f6d-3``, finding **N-336**).  Read here rather than
        # by the reader that emits it, for the reason every fact beside it is:
        # the OFFER SET and the ACCEPT DOOR both build a candidate through this
        # one constructor, so the state a review is checked against and the
        # state it was taken against come from the same read.
        version_id=entry.version_id,
        settle_day_basis=_day_basis(entry),
    )


def transaction_candidate(
    txn: Transaction, calendar: "PayCalendar", amount: Decimal,
) -> "CandidateRow | None":
    """Return one transaction as the candidate value every consumer shares.

    :func:`purchase_candidate`'s twin, and it exists for the same reason plus
    one more: **an act RE-PRICES the rows it names**
    (:func:`~._resolve.resolve_rows`), so the construction the offer set uses
    and the construction a write door uses have to be one.  Two would be two
    answers to what a row is worth and when the app believes it moved, on the
    two sides of a money gate.

    Args:
        txn: The row, with ``entries`` loaded.
        calendar: The pass's
            :class:`~app.services.pay_calendar.PayCalendar`, which the row's
            window is read from.
        amount: Its signed cash effect, already resolved by
            :func:`~._settle_price.settle_prices` --
            taken rather than computed here because the caller has to tell an
            UNPRICEABLE row (reported) from a zero-valued one (not offerable),
            and a constructor returning ``None`` for both could not.

    Returns:
        Its :class:`~._subjects.CandidateRow`, or ``None`` when the row is worth
        nothing or its pay period is not one this calendar carries -- neither
        is offerable, and neither is an error.  A transfer's shadow never
        reaches it (both row arms exclude one, leaf ``balance:X-bi-6-4c-1``),
        so the candidate carries no ``transfer_id``.
    """
    if not amount:
        return None
    # The row's PAY PERIOD is the whole of what the app asserts about when this
    # money moves, so both ends travel and the proposer bounds the row by the
    # span rather than by its opening day (finding **N-312**).
    period = calendar.period_by_id(txn.pay_period_id)
    if period is None:
        return None
    return CandidateRow(
        kind=RowKind.TRANSACTION,
        row_id=txn.id,
        name=txn.name,
        cash_amount=amount,
        settled_on=txn.settled_on,
        is_settled=txn.status.is_settled,
        category_id=txn.category_id,
        is_envelope=txn.tracks_purchases,
        # Its own paycheck, whole: ``expected_on`` / ``expected_through`` are
        # its two ends, derived.
        period=period,
        # The same fact its twin carries, from the same column and for the same
        # reason.  A transaction settled through the reconcile panel takes the
        # assertion's day (``reconcile_service._transactions``), so its window
        # opens at the period rather than closing on that day.
        # WHICH REVISION the screen is about to show (plan step
        # ``bank_import:X-f6d-3``, finding **N-336**).  Read here rather than
        # by the reader that emits it, for the reason every fact beside it is:
        # the OFFER SET and the ACCEPT DOOR both build a candidate through this
        # one constructor, so the state a review is checked against and the
        # state it was taken against come from the same read.
        version_id=txn.version_id,
        settle_day_basis=_day_basis(txn),
    )


def settlement_candidate(
    entry: TransactionEntry, calendar: "PayCalendar", account_id: int,
) -> "CandidateRow | None":
    """Return one covering movement as the candidate value every consumer shares.

    The third constructor (plan step ``credit_card:CC-5-4a-1``, ruling
    **R-CC43**), and it exists for the reason the other two do: the offer
    set and the accept door's re-price build it through ONE function, so
    what a row's payment is worth and when the app believes it moved come
    from one read on both sides of the money gate.

    **A SETTLEMENT is the movement's identity with the ROW's record**
    (:class:`~._subjects.RowKind`): the member names the movement
    (``row_id``, on the account the money moved through), the price is the
    movement's own (``cash_ledger.movement_cash_leg``: its stored figure in
    its row's direction, ruling **R-BAL35**), the window is the row's
    paycheck (``period``; no ``purchased_on``, a payment's stored purchase
    day being its settle day, ruling **R-BAL39**), and the door is the row's
    (``parent_id`` is the row :func:`~._moving._apply_day` dates, naming no
    tender, so the money stays where it moved: ruling **R-CC137**).  **It is
    never a row worth its purchases**: a payment never shares a row with a
    purchase (a purchase door refuses one under it,
    ``entry_service.closed_purchases_refusal``, and the status seam a stated
    figure over purchases, ruling **R-BAL78**).  **Its row has settled and it
    is dated** (step#6229): an item set back to Projected holds no payment, so
    a row is offered as itself while it is planned and as its payment once it
    is paid, never both.  A transfer leg's payment is
    :func:`leg_settlement_candidate`'s, and never reaches this constructor:
    the offer set's row arm excludes a shadow's movement in SQL (leaf
    ``balance:X-bi-6-4c-1``).  The REVISION is the movement's
    counter PLUS the row's: the seam mirrors the row's assertion onto the
    movement, so a day or figure correction and a tender re-point UPDATE the
    movement -- but a row can be renamed without its movement changing, and
    the row's counter is what sees that.  Both counters only ever rise, so the
    sum rises on any change to either and a form drawn against an older
    state of EITHER home is refused as moved
    (:func:`~._resolve._reject_moved_since_review`); the review of this leaf
    named the movement's counter alone as narrower than its docstring
    claimed.

    Args:
        entry: The covering movement, with its transaction loaded.
        calendar: The pass's :class:`~app.services.pay_calendar.PayCalendar`,
            which the row's window is read from.
        account_id: The screen's account, which decides whether the bill is
            planned on another one (:attr:`~._subjects.CandidateRow
            .budgeted_on`).

    Returns:
        Its :class:`~._subjects.CandidateRow`, or ``None`` when the movement is
        worth nothing, is not ON this screen's account, or its pay period is
        not one this calendar carries -- none is offerable, and none is an
        error.  The
        account test is the offer set's first clause re-asked in Python for
        :func:`repriced`'s sake: a payment re-pointed onto another account
        since the screen offered it (a "Paid from" correction, plan step
        ``credit_card:CC-5-3``) is refused as no longer available rather
        than written as a member the key
        ``fk_statement_match_members_entry_account`` would reject at the
        flush -- a first cut of this leaf declined it in SQL alone, and its
        own re-price docstring claimed a refusal it did not make.
    """
    if entry.account_id != account_id:
        return None
    txn = entry.transaction
    amount = cash_ledger.movement_cash_leg(txn, entry)
    if not amount:
        return None
    period = calendar.period_by_id(txn.pay_period_id)
    if period is None:
        return None
    return CandidateRow(
        kind=RowKind.SETTLEMENT,
        row_id=entry.id,
        name=txn.name,
        cash_amount=amount,
        settled_on=entry.settled_on,
        is_settled=True,
        category_id=txn.category_id,
        is_envelope=txn.tracks_purchases,
        budgeted_on=(
            None if txn.account_id == account_id else txn.account.name
        ),
        parent_id=txn.id,
        period=period,
        version_id=entry.version_id + txn.version_id,
        settle_day_basis=_day_basis(entry),
    )


def leg_settlement_candidate(
    leg: TransferLeg, calendar: "PayCalendar", account_id: int,
    *, other_side_matched: bool,
) -> "CandidateRow | None":
    """Return a transfer leg's covering movement as the candidate every consumer shares.

    :func:`settlement_candidate`'s LEG twin (leaf ``balance:X-bi-6-4c-1``):
    **a SETTLEMENT whose parent is a transfer's leg rather than a row** --
    the member names the movement (``row_id``), the figure is what the
    movement moves on its account (``cash_ledger.movement_cash_leg``, which
    takes a leg as a parent: its direction and contributing gate are the
    transfer's and side's), the window is the transfer's paycheck, the door
    is the transfer's (``transfer_id``; no ``parent_id``, since it pays no
    row), and the REVISION is the movement's counter plus the TRANSFER's,
    for :func:`settlement_candidate`'s reason one row over.  Until this leaf
    it was built off the SHADOW the movement hangs off.

    **A side is a LEG while its transfer is Projected, and its payment once
    the transfer has settled** (ruling **R-BAL80**): only a settled transfer
    holds records and every one is dated, by the status-band rule
    (:mod:`app.side_band_infrastructure`).  So a leg's payment is never priced
    by a derivation that can refuse, and no leg payment is ever unpriceable.

    Args:
        leg: The leg, carrying the movement as its ``record``
            (``transfer_legs.recorded_transfer_legs``).
        calendar: The pass's :class:`~app.services.pay_calendar.PayCalendar`.
        account_id: The screen's account.
        other_side_matched: Whether a bank line on the other account is
            matched to the transfer's other side
            (:func:`~._leg_valuation.matched_elsewhere`).  Until it has, the
            bank's figure is written to the transfer (ruling#5258,
            :attr:`~._subjects.CandidateRow.figure_is_correctable`).
            **Keyword-only and with no default**: ``False`` lets the bank's
            figure be written, so a caller that forgot to ask would let one
            statement overwrite what another already showed.

    Returns:
        Its :class:`~._subjects.CandidateRow`, or ``None`` when the leg has
        no record on this screen's account, the movement is worth
        nothing, or the transfer's pay period is not one this calendar
        carries -- none is offerable, and none is an error.
    """
    record = leg.record
    if record is None or record.account_id != account_id:
        return None
    # **The leg's own candidate, re-keyed onto its record**: the name, the
    # transfer and the paycheck are the LEG's (one construction,
    # :func:`~._leg_valuation.leg_candidate`, which also declines a zero
    # figure and a period the calendar lacks), and the movement contributes
    # its figure, its identity, its day and how that day is known, and its
    # counter -- which is what a SETTLEMENT is (``RowKind``: the movement's
    # identity with its parent's record).
    candidate = leg_candidate(
        leg, calendar, cash_ledger.movement_cash_leg(leg, record),
    )
    if candidate is None:
        return None
    return replace(
        candidate,
        kind=RowKind.SETTLEMENT,
        row_id=record.id,
        settled_on=record.settled_on,
        is_settled=True,
        other_side_matched=other_side_matched,
        version_id=record.version_id + leg.transfer.version_id,
        settle_day_basis=_day_basis(record),
    )


def repriced(
    row: CandidateRow, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis", account_id: int,
) -> "CandidateRow | None":
    """Return *row* as it stands NOW, re-read and re-valued on *account_id*.

    **The scope answers WHICH rows an act may reach; this answers what one of
    them is WORTH, and the two must be asked at different moments.**  Plan step
    ``bank_import:X-f6a-3c-2`` first shared both, on the argument that the only
    way one act can move another's figure is by adding a purchase to it or
    posting one under it -- which makes the two an envelope and its own child,
    and is refused.  **Adversarial financial review measured that argument
    false on 2026-08-19**, with a counterexample and a booked figure:

    ``entry_service.update_entry`` -- which every matched PURCHASE goes through
    -- called ``entry_credit_workflow.sync_entry_payback`` until step#1034
    deleted it, and that WROTE the envelope's CC Payback ``estimated_amount``.
    A payback was a transaction on the SAME account, so it was a candidate, and
    it was priced from that column.
    The purchase and the payback were SIBLINGS under one envelope rather than a
    parent and its own child, so no guard here could see the relation.  Measured:
    matching a `$25.00` purchase and then the payback dropped the payback from
    `$60.00` to `$50.00`, and the second match was accepted against the stale
    `$60.00` -- the ledger booked `$50.00` for a `-$60.00` bank line and the
    account read **`$10.00` high**.  A fresh derivation refused it by name.

    **So the figure is re-derived per act and the enumeration is abandoned.**
    Enumerating sibling writes is a guard the next unenumerated writer
    reopens; re-pricing is total.  It is also cheap in the only way that
    matters: the 3.593 s belongs to the 827-row SCAN, which is still derived
    once, and an act names one to four rows.

    Args:
        row: The candidate the scope offered.
        calendar: The pass's
            :class:`~app.services.pay_calendar.PayCalendar`.
        basis: The pass's
            :class:`~app.services.cash_ledger.AmountBasis` (plan step X-au-j).
            **Sharing it does NOT weaken the re-derivation this function
            exists for**, and the counterexample above is why it cannot: an
            :class:`~app.services.cash_ledger.AmountBasis` holds the owner's
            salary and loan DERIVATIONS, never a per-row answer, and the
            sibling write that defect turns on writes a ROW's own column.
            This re-reads the row and its entries from the database either
            way.  Nothing an accept act does -- settling rows, creating
            purchases -- writes a salary profile, a payday or a loan
            parameter, which is the same argument that lets the calendar
            beside it be shared across the pass.  **A card's worked-out payment
            is the one exception** (task#2859): its price is read off the
            pass's memoized fold, so it stays what it was when the pass first
            folded the card, and what refuses a stale one is
            :func:`~._accept._reject_drifted_under_the_act`.
        account_id: The pass's account (:class:`~._scope.ReviewScope`), the
            screen a SETTLEMENT is re-read for (:func:`settlement_candidate`:
            what it says of the bill's account) -- so a payment re-pointed onto
            another account since the screen offered it re-prices to nothing
            here and the act naming it is refused rather than booked against
            money this account never moved.

    Returns:
        The row as it stands now, or ``None`` when it has gone, cannot be
        priced, or is no longer worth anything -- each of which means the act
        naming it must be refused rather than applied against a stale figure.
        **A TRANSACTION that has SETTLED since it was offered is ``None``
        too** (plan step ``credit_card:CC-5-4a-1``, ruling **R-CC43**): its
        subject is its movement now, and the act that named the row is a
        stale form -- and so is a LEG whose transfer has settled, or that is
        no longer offerable on this screen at all (leaf
        ``balance:X-bi-6-4c-1``).
    """
    if row.kind is RowKind.PURCHASE:
        return _repriced_purchase(row, calendar)
    if row.kind is RowKind.LEG:
        return repriced_leg(row, calendar, basis, account_id)
    if row.kind is RowKind.SETTLEMENT:
        # WHICH parent the payment has is the candidate's own tag, set by the
        # arm that offered it (``RowKind``'s rule: tagged, never derived
        # downstream), and a movement never changes parent.
        if row.transfer_id is not None:
            return _repriced_leg_settlement(row, calendar, account_id)
        return _repriced_settlement(row, calendar, account_id)
    return _repriced_transaction(row, calendar, basis)


def _repriced_purchase(
    row: CandidateRow, calendar: "PayCalendar",
) -> "CandidateRow | None":
    """Return :func:`repriced`'s PURCHASE arm: the purchase as it stands now."""
    entry = db.session.get(TransactionEntry, row.row_id)
    if entry is None or not entry.amount:
        return None
    return purchase_candidate(entry, calendar)


def _repriced_settlement(
    row: CandidateRow, calendar: "PayCalendar", account_id: int,
) -> "CandidateRow | None":
    """Return :func:`repriced`'s SETTLEMENT arm: the payment as it stands now.

    Re-read by the movement's id and rebuilt for *account_id*'s screen
    (:func:`settlement_candidate`).  One an Undo has taken away since is gone,
    and answers ``None``.  An entry that is no longer a covering movement is not this subject and
    answers ``None`` -- unreachable through any door (the mark is written once
    and never cleared; the seam deletes the row instead), stated so a stale
    id cannot be re-valued as a purchase.
    """
    entry = db.session.get(TransactionEntry, row.row_id)
    if entry is None or not entry.covers_settlement:
        return None
    return settlement_candidate(entry, calendar, account_id)


def _repriced_transaction(
    row: CandidateRow, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis",
) -> "CandidateRow | None":
    """Return :func:`repriced`'s TRANSACTION arm: the Projected row as it stands now.

    A row that has SETTLED since it was offered answers ``None`` (plan step
    ``credit_card:CC-5-4a-1``, ruling **R-CC43**): its subject is its
    covering movement now, and an act still naming the row is a stale form
    the caller refuses.
    """
    txn = db.session.get(Transaction, row.row_id)
    if txn is None or txn.status.is_settled:
        return None
    amount = settle_prices([txn], basis)[txn.id]
    if amount is None:
        return None
    return transaction_candidate(txn, calendar, amount)


def _repriced_leg_settlement(
    row: CandidateRow, calendar: "PayCalendar", account_id: int,
) -> "CandidateRow | None":
    """Return :func:`repriced`'s leg-payment arm: the paid leg's movement as it stands now.

    :func:`_repriced_settlement`'s LEG twin: re-read by the movement's id as
    its leg's record (``transfer_legs.recorded_transfer_legs``), which a
    movement that is no longer a covering movement, or that a revert has taken
    away since, is not -- ``None`` then, as there.
    """
    return _leg_payment(
        transfer_legs.recorded_transfer_legs(
            TransactionEntry.id == row.row_id,
        ),
        calendar, account_id,
    )


def recorded_leg_payment(
    transfer_id: int, calendar: "PayCalendar", account_id: int,
) -> "CandidateRow | None":
    """Return *transfer_id*'s side on *account_id* as its payment's candidate, or ``None``.

    The accept door's read-back of a LEG it has just settled
    (``_accept._as_recorded``, leaf ``balance:X-bi-6-4c-1``): the side's
    covering movement, reached as the leg's RECORD through
    ``transfer_legs.recorded_transfer_legs`` by the transfer and the account,
    and priced by the same constructor the offer set prices a paid leg with
    -- the same function on both sides of the money gate, as every candidate
    here is.  Until that leaf a transfer was ticked as its shadow and read
    back off the shadow row (``status_seam.covering_movement_of``).

    Args:
        transfer_id: The transfer the ticked leg is a side of.
        calendar: The pass's :class:`~app.services.pay_calendar.PayCalendar`.
        account_id: The screen's account, the leg's.

    Returns:
        The SETTLEMENT, or ``None`` when that side holds no covering movement
        or its movement is not a candidate on this screen -- after the
        transfer's own settle, a broken invariant the caller raises on.
    """
    return _leg_payment(
        transfer_legs.recorded_transfer_legs(
            Transfer.id == transfer_id,
            TransactionEntry.account_id == account_id,
        ),
        calendar, account_id,
    )


def _leg_payment(
    legs: "list[TransferLeg]", calendar: "PayCalendar", account_id: int,
) -> "CandidateRow | None":
    """Return the one paid leg a lookup found as its payment's candidate, or ``None``.

    The shared tail of the two ways a paid leg is looked up again -- by its
    movement (:func:`_repriced_leg_settlement`) and by its transfer and
    account (:func:`recorded_leg_payment`): at most one leg matches either,
    since a side holds at most one covering movement.
    """
    if not legs:
        return None
    (leg,) = legs
    return leg_settlement_candidate(
        leg, calendar, account_id,
        other_side_matched=bool(
            matched_elsewhere(account_id, (leg.transfer.id,)),
        ),
    )
