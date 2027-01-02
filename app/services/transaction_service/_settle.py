"""
Shekel Budget App -- Transaction Service: what SETTLING a row means

Ruling **R-FA**'s verb and everything it is made of: the branch predicate that
says whether a row's amount is DERIVED from its entries, the two preconditions
no settle door may skip, the valuation the panel displays and the verb books,
and the predicate that tells a human's correction from the panel's own prefill.
The envelope primitive underneath it all is :mod:`._envelope_close`'s.

**Two settle entry points, and the difference is deliberate.**
:func:`settle_transaction` is what settling a row MEANS -- amount and status
together.  :func:`._envelope_close.settle_from_entries` is the envelope
PRIMITIVE underneath it, and it stays public for ``carry_forward_service``,
which settles a BATCH and names the row each envelope's unspent budget rolls
into, so an empty envelope settles at ``$0.00`` there and at its estimate
through the verb (ruling **R-FJ**).

**The rule this module holds is that a door states an INTENT and the service
decides what it costs.**  Every public function here is one of those decisions,
and none of them is reachable from a template or a form field.

Architecture:
  - No Flask imports.  Receives ORM objects, mutates them, and
    raises domain exceptions on precondition violation.
  - All monetary arithmetic uses ``Decimal``.  What a settle books
    from an envelope's purchases is ``money_moved.spent_on``.
  - Does NOT flush or commit -- the caller owns the transaction
    boundary so the helper can safely participate in larger atomic
    operations (e.g. the carry-forward batch in Phase 4).  The ledger
    reconcile :func:`settle_transaction` ran flushed until
    task#3097 deleted it.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.exceptions import PageOutOfDate, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.cash_ledger import (
    AmountBasis,
    derived_amount_basis,
    load_settlement_inputs,
    remaining_by_key,
    remaining_by_key_or_none,
)
from app.services.movement_account import admitted_payment_account_id
from app.services.money_moved import Share, payments_of, spent_on
from app.services.money_writer import Recorded
from app.services.settle_day import SettleDay
from app.services.status_seam import (
    Settlement,
    apply_status_change,
    tender_account_id_of,
    tender_for_status,
)
from app.services.transaction_service._envelope_close import settle_from_entries
from app.services.transaction_service._status_rules import settled_status_id
from app.services.transfer_legs import PlanItem, PlanParent, cell_key, parent_of
from app.utils.balance_predicates import (
    is_done,
    is_identity_move,
    is_projected,
    settled_status_ids,
)
from app.utils.money import money_text

from ._card_day import settle_day_on_a_card
from ._row_rules import reject_unsettleable, settles_from_entries


def fixed_settle_amount(parent: PlanParent) -> "Decimal | None":
    """Return what a settle books from the parent's OWN RECORDS, or ``None``.

    **The pure prefix of :func:`settle_amounts_by_key`**, and the sibling in
    shape of :func:`app.services.row_valuation.fixed_contribution`: the arm that answers
    before any producer is consulted, so a row it answers
    does not run the paycheck engine to find out there was nothing to run it
    for.  ``None`` means it does not apply and the parent's amount must be
    RESOLVED, which is what :func:`settle_amounts_by_key` goes on to do.

    One arm: a row that closes on its PURCHASES closes at what it holds
    (:func:`settles_from_entries`, ruling **R-FF**), a payment recorded for it before it was an
    envelope among them, and takes no figure.  A transfer holds no purchase
    (``Transfer.purchases``), so it never takes it.  A second arm booked the
    corrected figure an earlier settle had recorded and a revert had kept (plan step
    X-au-c3), until step#6229 made a revert take the payment away.

    Pure and cheap: a status test and a read of the row's purchases.  No
    producer runs, so a whole grid costs no paycheck engine, and every batch
    caller loads the entries once.

    Args:
        parent: The row or transfer being priced (**ruling#1983**).

    Returns:
        The figure the parent's own records answer, or ``None`` when they do
        not.
    """
    if settles_from_entries(parent):
        return spent_on(parent)
    return None


def settle_amounts_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal]":
    """Return ``{cell_key(item): what settling its parent would BOOK}``.

    **The ONE valuation act 1 of :func:`settle_transaction` uses**, published
    because the reconcile panel must show the figure a tick will book.  A panel
    that renders the row's own figure beside a verb that books something else is
    two answers to one money question, one screen apart -- and after plan step
    X-aq the verb genuinely books something else for a salary row.  The verb
    asks this rather than re-branching, so there is no shape in which the
    displayed figure and the booked one can drift.

    **A set door, one parent being a set of one** (step#4093,
    ruling#4123: callers price a set).  ``settle_amount`` was its
    one-parent form until that step moved its last caller onto this; the
    verbs ask a set of one and the reconcile panel its whole offer list, and
    the statement matcher asks :func:`settle_amounts_by_key_or_none`, the
    same composition answering ``None`` for an item the amount model cannot
    price (ruling#4557).  It is keyed by the side and valued by its
    parent like the amount model's own set doors
    (``cash_ledger.amounts_by_key``), so both legs of one transfer read one
    figure, and it loads what it prices before it prices, as they do
    (ruling#4121; :func:`_settle_figures` says how).

    **A transfer is priced here too, by the same three rules**
    (**ruling#1983**, "price the parent, draw the side"): refuse a deleted one,
    sum its purchases where it settles from them, else what is still to come of it.
    ``transfer_service._settle.settle`` books this for the pair, and the
    reconcile panel and the statement matcher offer each leg at its
    transfer's answer.  ``transfer_service.leg_settle_amount`` was its twin
    until that ruling's settle fold, the same three rules spelled over a leg,
    with a refusal of its own and a third spelling inside the transfer's
    settle; nothing a tick offers and nothing it books can part across the
    two tables now.

    It is a PURE read: nothing here mutates, so the panel asks it of its
    offered rows and the verb asks it again at the settle.

    **The basis is the CALLER'S and this builds none** (plan step X-au-j,
    findings **N-295** / **N-309**).  The one-parent form built its own per
    call until then, and both live callers are PASSES, so the paycheck engine
    ran over the owner's whole pay-period set once per offered row: N-309
    measured **609 salary-pricing and 609 loan-pricing constructions** over
    825 candidates and `4.7 s` to render, which ``amount_basis``'s own
    docstring had already named as finding **N-228**.

    **It is REQUIRED rather than defaulted, and that is the structural half.**
    An optional basis leaves the expensive shape as what a caller gets by
    saying nothing, so the next pass to reach this function reintroduces N-228
    in silence -- which is how the cost regrew one tier up after plan step
    X-au-c2b closed it WITHIN a call (N-268 / N-269).  The pass's PayCalendar
    one package over is required for the same reason and says so the same way:
    *"a producer that rebuilt its caller's pass would be the copy this
    parameter exists to remove"*.  A caller holding no pass builds one and says
    so in a line.

    **The MANUAL branch was two figures until plan step X-au-d**, resolved
    together by a ``_manual_branch_figures`` helper: what the settle books, and
    the "freshest" live recompute that superseded the row's cached column.  The
    second existed only because a salary row's ``estimated_amount`` was a cache
    of a derivation (finding **N-224**) and the settle was the one moment the
    arc reconciled it.  Such a row stores no figure now, so there is nothing to
    supersede and nothing to reconcile; the branch is what is still to come alone
    (``cash_ledger.remaining_by_key``), so a bill of ``$120.00`` with ``$70.00`` paid
    books ``$50.00`` (step#6239).

    Args:
        items: The rows and transfer legs about to be offered or settled,
            each still Projected and loaded in whatever shape the caller's own
            reads needed; a parent holding no item is asked as its item
            (``transfer_legs.item_of``).
        basis: The read pass's
            :class:`~app.services.cash_ledger.AmountBasis`, built for THESE
            items' owner and scenario.  The amount model REFUSES a foreign
            one rather than answering from another scenario's salary profiles
            and another scenario's loans.

    Returns:
        ``{cell_key: Decimal}`` covering every item; a row's key is its id.
        Each figure is ``sum(purchases)`` when its parent
        :func:`settles_from_entries`, else what is still to come of it.

    Raises:
        ValidationError: When any parent is one no door may settle
            (:func:`reject_unsettleable`), before anything is loaded.  A
            deleted parent's value is nothing, and answering for one here
            would publish a figure the settle verbs refuse to book.
        AmountUnresolvable: From the amount model, for a parent whose rule
            cannot price it.  A refusal is never a fallback, and the set is
            refused whole at its first one.
    """
    return _settle_figures(items, basis, remaining_by_key)


def settle_amounts_by_key_or_none(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal | None]":
    """Return :func:`settle_amounts_by_key`'s map, ``None`` for an item it cannot price.

    **Its per-item form** (ruling#4557): the same composition over
    ``cash_ledger.remaining_by_key_or_none``, so a parent the amount
    model cannot price answers ``None`` alone, for the statement matcher,
    which counts such an item unpriceable.  A parent no door may settle
    still refuses the set: a defect to surface, never an item's answer.

    Args:
        items: As :func:`settle_amounts_by_key` takes them.
        basis: As :func:`settle_amounts_by_key` takes it.

    Returns:
        ``{cell_key: Decimal | None}`` covering every item.

    Raises:
        ValidationError: As :func:`settle_amounts_by_key` raises it.
    """
    return _settle_figures(items, basis, remaining_by_key_or_none)


def _settle_figures(
    items: Iterable[PlanItem],
    basis: AmountBasis,
    to_come_of: "Callable[[list[PlanItem], AmountBasis], Mapping]",
) -> "dict[int | tuple[int, int], Decimal | None]":
    """Return what settling each item's parent would book, asked of *to_come_of*.

    The settle composition's ONE body (ruling#4557): its two forms
    differ only in the amount model door asked for what is still to come.
    ``cash_ledger.load_settlement_inputs`` refuses every parent no door may
    settle (:func:`reject_unsettleable`) before anything could flush, so a
    refused set writes none of a caller's staged state, then re-selects
    what the parents miss of what the settle reads, so nothing below runs a
    query.  Each parent is answered by its own records where they answer
    (:func:`fixed_settle_amount`), and the rest are priced as one set by
    *to_come_of*: this composition lives above the amount model (it reads the
    status seam, which imports it), so it asks the door rather than being
    one, and the door finds everything it reads already loaded.

    Args:
        items: The rows and transfer legs about to be offered or settled.
        basis: The read pass's ``AmountBasis``.
        to_come_of: ``cash_ledger.remaining_by_key`` or its per-item form.

    Returns:
        ``{cell_key: figure}`` covering every item.

    Raises:
        ValidationError: When any parent is one no door may settle.
        AmountUnresolvable: From *to_come_of*, when it refuses the set.
    """
    items = list(items)
    load_settlement_inputs(items, refuse=reject_unsettleable)
    fixed = {
        cell_key(item): fixed_settle_amount(parent_of(item)) for item in items
    }
    to_come = to_come_of(
        [item for item in items if fixed[cell_key(item)] is None], basis,
    )
    return {
        key: to_come[key] if figure is None else figure
        for key, figure in fixed.items()
    }


def is_correction(submitted: Decimal | None, booked: Decimal) -> bool:
    """Return whether *submitted* is a STATED figure this settle would BOOK.

    **The settle verbs' own act-1b decision, and it is finding N-231's fix.**
    Several doors may hand a settle a figure and only some of them are
    corrections: a figure equal to what the
    parent would book anyway is the panel's own prefill coming back untouched.

    **The two settle verbs ask it, each inside its own act, and nothing asks
    it beside a verb.**  It was public until the developer's 2026-08-17
    ruling so the reconcile writer could ask what the settle would count; it
    asked BEFORE the settle and re-resolved the row's amount to make its
    comparison, which meant one ticked row paid for the derivation twice and
    the count was a second answer to a question the write had already decided.
    :func:`settle_transaction` RETURNS that answer now -- the shape
    ``transfer_service._settle.settle`` already had -- so no writer asks it.
    It is published again, for a different caller, by **ruling#1983**'s
    settle fold: ``transfer_service._settle.settle`` asked the same echo rule
    in its own words (``submitted != booked``), one rule spelled once
    per table, and asks this now with the figure it already resolved.

    **What it replaced was a reading of the COLUMN, and that over-reported by
    construction.**  ``reconcile_service`` counted rows whose ``actual_amount``
    changed -- but an envelope's close always writes that column
    (:func:`~._envelope_close.settle_from_entries` sets it to ``sum(entries)``), so every envelope
    tick incremented a count whose whole purpose is to tell a human's figure
    from a machine's.  Measured before the fix: a probe settling one envelope
    with no correction submitted logged ``corrected_count: 1``.  Ruling
    **R-FB**'s production measurement ("11 of 93 settled bills carry a
    hand-typed correction") is made of exactly this signal.

    **It is asked BEFORE the settle**, because a settle verb mutates the very
    figures it compares: the seam writes the settlement record and flips the
    status, and nothing is to come of a parent once it has settled.  The comparison is exact
    rather than approximate -- ``booked`` is :func:`settle_amounts_by_key`'s
    own answer, which is the same expression the panel prefilled from.

    **The three-shape argument this paragraph used to make is GONE with its
    subject** (plan step X-au-d).  It reasoned about a cache refresh running
    between the resolve and the record, and about which side of that refresh
    the comparison stood on.  Nothing refreshes a cache here now, so there is
    one figure and one moment.

    Args:
        submitted: The figure a caller stated, or ``None``
            when nobody stated one.
        booked: What this settle would book absent a correction, resolved once
            by :func:`settle_amounts_by_key` and threaded here rather than
            re-derived.

    Returns:
        True when the verb will RECORD *submitted*.
    """
    return submitted is not None and submitted != booked


@dataclass(frozen=True)
class Settled:
    """What one settle of a row did.

    Attributes:
        corrected: Whether it booked a figure somebody stated, a person's or the bank's
            (:func:`is_correction`): what the reconcile writer counts (finding **N-231**).
        payment: The payment it recorded, or ``None`` where it recorded none: a row closed on
            its purchases or with nothing left to pay, and one that was paid already.  What is
            said of the press is said of this one (step#6239): the balance it was ticked in,
            and the card it went on.
    """

    corrected: bool = False
    payment: Recorded | None = None


def settle_transaction(
    txn: Transaction,
    *,
    submitted: Decimal | None = None,
    settle_day: SettleDay | None = None,
    tender_account_id: int | None = None,
    shown: Decimal | None = None,
) -> Settled:
    """Settle one regular transaction -- what "the money moved" MEANS for a row.

    **Ruling R-FA's verb.**  The rule lived in a ROUTE branch
    (``mutations.py:mark_done_regular``) until plan step X-f2-c2, which needs
    the reconcile panel's tick to settle a row the SAME way the grid's Mark
    Paid does.  The two alternatives R-FA rejected were the reconcile writer
    re-stating the amount rule -- this arc's own root cause 1, on a money rule
    -- and the tick calling the mark-done HTTP endpoint per row, which has no
    atomicity and no channel for a statement date.  So the rule left the route
    and both doors call it.

    Two acts, in this order and the order matters:

    1. **The amount, which is what the row is worth right now** (ruling
       **R-FE**, plan step X-aq).  An envelope-tracked row WITH entries settles
       at ``sum(entries)`` (:func:`~._envelope_close.settle_from_entries`), because its entries
       ARE the record of what it cost -- and its record stores NO figure at
       all, for that reason.  Everything else resolves ONCE
       (:func:`settle_amounts_by_key`, the row a set of one) and RECORDS
       what it booked.  A caller-supplied
       *submitted* figure -- a figure a HUMAN read off a statement -- is what
       the record states instead, and only if it differs from what the row
       would book anyway.
       **This act was TWO acts until plan step X-au-d**, and the deleted half
       is worth naming: a salary row's ``estimated_amount`` was a CACHE of a
       derivation (finding **N-224**) and this verb was the one moment the arc
       wrote it back, so act 1a refreshed the column before act 1b recorded the
       settle.  Such a row stores no figure now -- it DECLARES the definition
       that prices it -- so there is no cache to reconcile, no ordering between
       the refresh and the seam, and no way for the plan and the record to
       state one number twice.
       **That an envelope holds a purchase is load-bearing**
       (:func:`~._row_rules.settles_from_entries`), and production says so:
       ``Kayla's Spending Money`` carries no purchases at all, so settling it
       from purchases unconditionally would book ``$0.00`` against its
       ``$100.00`` estimate.  **Why the rule is HERE and not at each door**: it
       decides money, three doors settle a row, and a door that picks its own
       figure is how one row comes to book two amounts depending on which
       control the user pressed.
    2. **The status**, through the single seam, so the transition is verified
       and the settle day stamped by the one door that owns both -- and
       (ruling **R-BAL39**) the PAYMENT written: the seam records
       the figure and its day as one payment, so a bill's money is recorded the way an
       envelope's purchases already are (``status_seam._payment``).

    **A third act reconciled the stored ledger until task#3097**,
    LAST, so it read the final amount: the task deleted it with the stored
    ledger's transaction doors (ruling#2911, option A), which also closes
    finding **N-221** -- a reconcile tick looped this verb, so it reconciled
    the ledger once per ticked row.  ``carry_forward_service`` still calls
    :func:`~._envelope_close.settle_from_entries` directly rather than this verb, because it
    settles a BATCH whose unspent budgets roll into the next paycheck (ruling
    **R-FJ**); its own reconcile after the batch went with this one.  That is
    the layering: the primitive for a batch, this verb for a settle, and since
    plan step X-ap the batch is the ONLY non-caller -- the full-edit Status
    dropdown was the other one, and it was a defect rather than a layering
    choice.

    **It takes a settle DAY since plan step X-f2-c2's money commit**, which is
    the caller ruling **R-EC** was waiting for: the reconcile tick knows the day
    the statement covers, and stamping the user's today instead would date the
    money to when they got round to reconciling.  ``None`` leaves the seam's own
    rule in force -- the user's today on first entry to the settled band,
    preserved on re-entry -- which is what every other door means, but where
    the payment lands on a card: that takes the row's own date, as Credit does.

    Does NOT commit -- the caller owns the session boundary.

    **A verb owns its own preconditions** (:func:`reject_unsettleable`).  A
    first draft borrowed the refusal of a transfer's twin row from
    :func:`~._envelope_close.settle_from_entries`, a branch such a row never reached, and an
    adversarial review settled one leg of a pair through it, silently.  No
    row can be a twin since plan step ``balance:X-bi-6-4d-2`` deleted them
    (ruling **R-BAL166**) and plan step ``balance:X-bi-6-5`` the
    ``transfer_id`` column that named one.

    Args:
        txn: The transaction to settle.  A transfer is not one: it is one
            row of its own and settles through ``transfer_service``.
        submitted: What the row actually cost, when the CALLER
            knows: from the reconcile
            panel's tick, the grid's Mark Paid and the popover (through
            :func:`._door.apply_requested_status`), and from the
            statement matcher's transaction arm through the same door.
            ``None`` does NOT mean "keep the stored amount": it means "nobody
            stated one", and the settle then RECORDS what it resolved.  Ruling **R-FB** is
            what gives the parameter its real callers: a BILL's tick may
            correct its amount, prefilled, and an envelope's close may not: a
            figure for a row that closes on its purchases is refused
            (:func:`_reject_a_figure_for_an_envelope`).
        settle_day: The civil day the money moved and HOW that day is known
            (:class:`app.services.settle_day.SettleDay`), when the CALLER knows
            it -- the reconcile tick's statement date on the ``asserted``
            basis, the matcher's bank day on ``observed``.  ``None`` derives it:
            the row's own date where the payment lands on a card, as Credit
            dates one (``._card_day.settle_day_on_a_card``,
            task#3234), else the seam's rule.  A day in the future or one
            supplied for a non-settled status is refused there (rulings
            **R-EJ** / finding **N-183**);
            the tick cannot reach either, because an assertion's own
            ``observed_on`` is already refused in the future by
            ``anchor_service``.
        tender_account_id: The account the money MOVED THROUGH -- the
            TENDER (plan step ``credit_card:CC-5-3``, ruling **R-CC15**: a
            bill charged to the card is settled with its payment
            on the card) -- when the CALLER names one: the
            popover's "Paid from" picker, the ONE door that
            moves a bill's payment between accounts (ruling **R-CC137**,
            developer 2026-10-04: *"A bill's payment then changes account
            only through 'Paid from'"*).  The two statement-driven doors
            name none.  They FORCED the statement's own account (ruling
            **R-CC15**) until plan step ``credit_card:CC-5-4a-5`` -- the
            reconcile panel's tick at leaf 5c-1 (ruling **R-CC126**), the
            matcher's transaction arm at leaf 5c-2a -- and each offers only
            the rows planned on the statement's own account, which the
            default below books on (a row settling from its purchases takes
            the entries branch, which ignores a tender).  An
            ECHO of what the row records -- the popover's picker
            untouched, which always shows the recorded tender -- names
            nothing new and is dropped (``status_seam.tender_for_status``,
            the one echo rule, shared with the identity arm); anything else
            is gated here against the ROW's owner and "Paid from"'s list by
            the one gate the purchase door uses
            (``movement_account.admitted_payment_account_id``,
            ruling#3227), so a payment on a 401(k) or a loan is unwritable, a
            bill's payment on a card is Credit's and refused here, and a
            foreign account is a 404, before any mutation.  ``None`` means
            nobody named one, and the seam books on its one default, the
            row's own account: an undo takes the payment away with where it
            moved (step#6229; ruling **R-CC42** kept that account until
            then).  **The entries branch ignores it**:
            an envelope's purchases are its record and
            each carries its own account; the popover renders no picker on
            such a row and the PATCH door refuses one.

        shown: What the page said this press would book, for the one door whose page says no
            version of the row: the balance check (:func:`shown_another_amount`, step#6239).
            ``None`` for every other.

    Returns:
        What it did (:class:`Settled`).  **Answered by the act itself since
        the developer's 2026-08-17 ruling**, which is the shape
        ``transfer_service._settle.settle`` already had one table over: the
        caller used to ask :func:`is_correction` separately, which re-resolved
        the row's amount to make its comparison, so one ticked row paid for the
        paycheck engine twice and the count could in principle disagree with
        the write.  Asked by the verb, the two cannot differ and the figure is
        resolved once.  The envelope branch corrects nothing.

    Raises:
        ValidationError: On a row naming a transfer (one the database refuses
            to store) or a soft-deleted row, on a figure for a row that closes on
            its purchases, from the envelope branch's remaining preconditions, from an illegal
            transition, from the seam's settle-day refusals, or from the
            tender gate (an archived account, a credit card other than the
            row's own, or one that holds no cash), or on a row already paid
            from an account other than the one named
            (:func:`_reject_another_tender_on_a_paid_row`).  All are 400s at
            the route.
        PageOutOfDate: When it would book another figure than *shown*.
        NotFoundError: When *tender_account_id* names no account of the ROW's
            owner (the security response rule: one answer for "not found"
            and "not yours").  A 404 at the route.
    """
    # Checked FIRST and before any mutation, so a refused call leaves the row
    # untouched -- the ordering ``status_seam.apply_status_change`` uses for
    # its own three refusals, and for the same reason.  Nothing it reads
    # flushes (two of the row's columns, and for a deleted row's sentence one
    # more read, all under ``no_autoflush``), so a call refused here writes
    # none of a caller's staged state.  It also precedes the identity no-op
    # below, which answered first for a row already Paid: a replayed Mark Paid
    # on a row another tab had deleted returned quietly and the grid redrew
    # the deleted row as a live Paid chip (plan step ``credit_card:CC-5-4a-4``,
    # its review 9, measured 2026-09-24).
    #
    # **Everything below decides from the row as the request's owner lock
    # left it** (plan step ``balance:X-bn``, ruling **R-CC106**): whether it
    # settles from its purchases, and at what figure.  Decided from a read
    # taken before a racing purchase committed, a Groceries envelope with
    # nothing spent settled at its $300.00 plan while the companion's $12.34
    # purchase landed beside it -- $312.34 recorded against a $300.00
    # envelope, measured 2026-09-23.  The request's transaction took its
    # owner's write lock before it read any of the owner's data
    # (:mod:`app.db_transaction`), so the companion's purchase either
    # committed before this read, and the row settles at the purchases, or
    # waits and meets the purchase door's settled-row refusal.  Until that
    # step the row's own lock did it here (rulings **R-CC96**, **R-CC99**
    # (a)), and re-read ``is_deleted`` and the movements under it.
    reject_unsettleable(txn)
    # The tender's reading and its gate, before any mutation for the same
    # reason and ahead of the identity no-op below: a bad REFERENCE is refused
    # whatever the row's state, so a replayed settle naming a foreign account
    # is a 404 and never a silent 200.  The reading first
    # (``status_seam.tender_for_status``, the one echo rule): an account equal
    # to what the row RECORDS names nothing new and is not gated -- the
    # popover's picker always shows the recorded tender, an ARCHIVED card
    # included (the review of this leaf: a since-archived card's echo met the
    # gate's archived refusal and the documented Paid button refused a
    # tender nobody changed).
    # The status handed to the reading is the one this verb settles INTO, so
    # its non-settled refusal cannot fire here.
    #
    # **The gate is "Paid from"'s** (task#3232, ruling#3227):
    # every door that reaches this verb names the account a bill was PAID
    # from -- the popover's picker, a Mark Paid, the matcher and the reconcile
    # tick naming none -- so it admits what that box lists.  Credit puts a row
    # on a card through the same settle and admits a card instead, so it
    # enters at :func:`settle_onto_card`, its card gated by its own act
    # (``movement_account.the_card``); the gate cannot sit below the fork
    # without refusing Credit's card or admitting Paid's.
    tender = tender_for_status(
        txn, settled_status_id(txn), tender_account_id,
        tender_account_id_of(txn),
    )
    if tender is not None:
        tender = admitted_payment_account_id(txn, tender)
        _reject_another_tender_on_a_paid_row(txn, tender)
    return _settle(
        txn, submitted=submitted, settle_day=settle_day, tender=tender, shown=shown,
    )


def _reject_another_tender_on_a_paid_row(txn: Transaction, tender: int) -> None:
    """Refuse a Paid press naming *tender* on a row already paid, none of it from there.

    A settle of a row already settled is a no-op (:func:`_settle`), which is
    right for a press made twice and would drop a named account: a page drawn
    before another tab marked the $80.00 bill paid from Checking, pressed Paid
    from Savings, answered OK with the payment still on Checking.  The press is
    not taken for a correction, because its page named no bank line one would
    free.

    Args:
        txn: The row pressed.
        tender: The account the press named, admitted, and not the one *txn*
            records (``status_seam.tender_for_status`` drops that one).

    Raises:
        ValidationError: When *txn* is paid, and by no payment on *tender*.  A 400 at the
            route.
    """
    if txn.status_id not in settled_status_ids():
        return
    paid_from = list(dict.fromkeys(
        payment.side.account_id for payment in payments_of(txn)
    ))
    if not paid_from or tender in paid_from:
        return
    recorded = " and ".join(db.session.get(Account, each).name for each in paid_from)
    was = "received into" if txn.is_income else "paid from"
    named = db.session.get(Account, tender).name
    raise ValidationError(
        f"{txn.name} is already {was} {recorded}. If it was {was} {named}, "
        "change its account under Edit."
    )


def _reject_another_figure(txn: Transaction, shown: Decimal | None, now: Decimal) -> None:
    """Refuse a press that would book *now* where its page said *shown* (step#6239).

    Args:
        txn: The row pressed.
        shown: What the page said, or ``None`` where the door did not ask.
        now: What the press would book, before any figure typed over it.

    Raises:
        PageOutOfDate: When they differ.
    """
    if shown is not None and shown != now:
        raise shown_another_amount(txn, now)


def _reject_a_figure_for_an_envelope(txn: Transaction, submitted: Decimal | None) -> None:
    """Refuse a figure typed for a row that closes on its purchases (step#6239).

    Closing one records no payment, so a figure would be dropped and nobody told.  A page draws
    no box for it, and one drawn before the first purchase was added is refused as out of date,
    so this is met by a press that no page sends.

    Args:
        txn: The row pressed (:func:`~._row_rules.settles_from_entries`).
        submitted: The figure, or ``None``.

    Raises:
        ValidationError: When there is one.  A 400 at the route.
    """
    if submitted is None:
        return
    raise ValidationError(
        f"{txn.name} closes at what was bought under it, so no amount can be typed for it. "
        "Add or correct a purchase instead."
    )


def pay_in_part(
    txn: Transaction,
    *,
    amount: Decimal,
    settle_day: SettleDay | None = None,
    tender_account_id: int | None = None,
) -> Recorded:
    """Record *amount* as a payment of *txn*, and leave the rest of it to come (step#6239).

    The act beside :func:`settle_transaction`, which records what is left and finishes the row.
    Electric, `$120.00`: `$70.00` paid in part leaves `$50.00` in the forecast, and Paid then
    records the `$50.00`.  **Nothing recorded finishes a row by itself** (a Decision on
    step#6239), so `$120.00` paid in part leaves it open with `$0.00` to come.

    **An envelope takes none.**  What was spent on it is a purchase, and is added as one.

    Args:
        txn: The bill or deposit, still unpaid.
        amount: What was paid.
        settle_day: The day the money moved and how that is known; ``None`` for the day
            :func:`settle_transaction` would give it.
        tender_account_id: The account it moved through, as :func:`settle_transaction` takes
            it; ``None`` for the row's own.

    Returns:
        The payment.

    Raises:
        ValidationError: Where *txn* is deleted, paid or cancelled, or takes purchases; where
            *amount* is `$0.00`; and as :func:`settle_transaction` refuses the day and the
            account.
        NotFoundError: As :func:`settle_transaction` raises it.
    """
    reject_unsettleable(txn)
    done = "received" if txn.is_income else "paid"
    if not is_projected(txn):
        raise ValidationError(
            f"{txn.name} is not waiting to be {done}, so no payment can be added to it. "
            "Open it to see what it is now."
        )
    if txn.tracks_purchases:
        raise ValidationError(_takes_purchases(txn))
    if not amount:
        raise ValidationError(f"Type how much of {txn.name} was {done}.")
    tender = (
        None if tender_account_id is None
        else admitted_payment_account_id(txn, tender_account_id)
    )
    return apply_status_change(
        txn, txn.status_id,
        settle_day=settle_day or settle_day_on_a_card(txn, tender),
        settlement=Settlement(amount, stated=True, account_id=tender),
    )


def pay_further(
    bill: Transaction, *, amount: Decimal, settle_day: SettleDay, account_id: int,
) -> Recorded:
    """Record *amount* as one more payment of a bill already Paid, which stays Paid (step#8039).

    What the bank makes of one bill in two charges: Software, `$200.00`, is Paid by a charge of
    `$110.00`, and a second of `$90.00` comes.  The bill cost both, so it holds both and reads
    `$200.00`.  :func:`pay_in_part` is the act for a bill still to be paid.

    **Nothing of the plan is asked**: two charges can come to more than was planned, as one can.

    Args:
        bill: The bill, Paid.
        amount: What the bank took, above zero.
        settle_day: The day it took it, and how that is known.
        account_id: The account it took it from, one the bill was already paid from: a card's
            second charge is on the card the first one is on.

    Returns:
        The payment.

    Raises:
        ValidationError: Where *bill* is deleted or takes no other charge
            (:func:`further_payment_refusal`); and as the status code refuses the day.
    """
    reject_unsettleable(bill)
    refusal = further_payment_refusal(bill, payments_of(bill), account_id)
    if refusal is not None:
        raise ValidationError(refusal)
    return apply_status_change(
        bill, bill.status_id, settle_day=settle_day,
        settlement=Settlement(amount, stated=True, account_id=account_id, further=True),
    )


def settle_as_the_line_says(
    plan: Transaction, *, figure: Decimal, settle_day: SettleDay, account_id: int,
) -> Recorded:
    """Settle *plan*, just made for one bank line under a bill's name, at what the line says.

    **Money back is a payment below zero** (a Decision on step#6532): a bill holds no purchases,
    so a refund under its name is a plan of its own that lowers what the row came to.  Worked:
    a Blender at `$40.00` and a refund of `$15.00` come to `$25.00`.  The bank vouches for
    it, and no amount typed by hand is below zero.

    Args:
        plan: The plan, unpaid and planned at nothing.
        figure: What the line says, as a cost: below zero for money back.
        settle_day: The day the bank took or gave it, and how that is known.
        account_id: The account it moved on, which can be a card where *plan* is on the account
            that pays it.

    Returns:
        The payment.

    Raises:
        ValidationError: As the status code refuses the day.
    """
    reject_unsettleable(plan)
    return apply_status_change(
        plan, settled_status_id(plan), settle_day=settle_day,
        settlement=Settlement(figure, stated=True, account_id=account_id, by_a_line=True),
    )


def further_payment_refusal(
    bill: Transaction, payments: Sequence[Share], account_id: int,
) -> str | None:
    """Return why *bill* takes no other charge on *account_id*, or ``None`` where it takes one.

    What :func:`pay_further` refuses, apart so that a page offers the bills it takes and no
    others.

    Args:
        bill: The row a charge would be added to.
        payments: What it was paid with (``money_moved.payments_of``), which a caller asking of
            many bills has read for all of them at once.
        account_id: The account the charge is on.

    Returns:
        The sentence.
    """
    if not is_done(bill):
        return (
            f"{bill.name} is not a paid bill, so no other charge can be added to it. "
            "Open it to see what it is now."
        )
    if bill.tracks_purchases:
        return _takes_purchases(bill)
    if all(one.side.account_id != account_id for one in payments):
        return (
            f"{bill.name} was not paid from this account, so no charge on it can be added to "
            "that bill."
        )
    return None


def _takes_purchases(txn: Transaction) -> str:
    """Return why no payment is added to *txn*, an envelope: what was spent is a purchase."""
    return f"{txn.name} takes purchases, so what was spent on it is added as one."


def settle_onto_card(
    txn: Transaction, card: Account, *, settle_day: SettleDay,
) -> Recorded | None:
    """Settle *txn* with its money moved on *card*: what a Credit press books.

    :func:`settle_transaction` with the card as its tender
    (task#2929, ruling#2887 and ruling#2888), entered here rather than
    through that verb's tender because the two acts admit different accounts
    (task#3232, ruling#3227): "Paid from" lists the cash a
    bill was paid with and refuses a card, and Credit names the card it went
    on, gated by ``movement_account.the_card`` -- the one gate of the two
    acts that put money on a card, asked by the press before its day so its
    refusals come first.  Both entries share :func:`_settle`, so a Credit
    press records what Paid records, with its payment on the card, and
    nothing else.  The tender is read as that verb reads one (the echo rule):
    a bill that lives on the card names nothing new.

    Args:
        txn: The row pressed, already proven the caller's by the door.
        card: The card :func:`~app.services.movement_account.the_card`
            answered for this press.
        settle_day: The day the press puts the row on the card, and how it
            is known.

    Returns:
        The payment on the card, or ``None`` for a row with nothing to pay.

    Raises:
        ValidationError: From :func:`settle_transaction`'s own refusals but
            the tender gate's: a deleted row, an illegal transition, the
            seam's settle-day refusals.
    """
    reject_unsettleable(txn)
    return _settle(
        txn, submitted=None, settle_day=settle_day,
        tender=tender_for_status(
            txn, settled_status_id(txn), card.id, tender_account_id_of(txn),
        ),
    ).payment


def shown_another_amount(txn: Transaction, now: Decimal | None = None) -> PageOutOfDate:
    """Return the refusal of a press on *txn* whose page showed another amount than it books.

    Args:
        txn: The row pressed.
        now: What the press would book, where that was worked out.
    """
    if now is None:
        return PageOutOfDate(f"The page did not say what {txn.name} came to.")
    return PageOutOfDate(
        f"{txn.name} comes to {money_text(now)} now, which is not what the page showed."
    )


def _settle(
    txn: Transaction, *, submitted: Decimal | None,
    settle_day: SettleDay | None, tender: int | None, shown: Decimal | None = None,
) -> Settled:
    """Settle *txn* on a tender its entry has read and gated: the verb's two acts.

    The body of :func:`settle_transaction` and :func:`settle_onto_card`
    below each one's tender gate (task#3232): the identity no-op,
    then the amount and the status in one seam pass.  Its arguments are
    :func:`settle_transaction`'s, the tender already admitted by the entry
    that read it, or ``None`` for the seam's default.

    Returns:
        What it did (:class:`Settled`).
    """
    # **A row ALREADY in the status this settle would move it to is an
    # idempotent no-op**, which is the rule
    # ``transfer_service._update.settle_transfer`` has always stated one table
    # over and this verb did not.  Without it a replayed mark-done -- a double
    # click, a stale tab, a re-POST of an empty body -- would price the row again and
    # OVERWRITE its record, and the reconcile writer's correction count, read from
    # this verb's return, would un-count a correction that had
    # really been made (finding **N-241**, ruling **R-FH**).
    #
    # It protects the ENVELOPE replay too: ``settle_from_entries`` refuses an immutable row by
    # precondition, so a double-clicked Mark Paid on an already-Paid envelope
    # would 400 where nothing is wrong and nothing needs doing.  That is the
    # case ``TestAReplayedSettleIsANoOp`` pins, and it is pinned because this
    # return had no firing control anywhere in the suite until then -- all
    # 9,611 tests passed with it disabled, measured 2026-08-17.
    #
    # **It tests the row's own settled status, NOT the settled BAND**, and the
    # difference is a refusal: a first version asked ``status_id in
    # settled_status_ids()`` and thereby swallowed ``Paid -> Received``, an
    # ILLEGAL transition ``state_machine.verify_transition`` exists to reject,
    # turning a designed 400 into a silent 200.  Only the identity move is
    # nothing to do; every other settled-to-settled move still owes the state
    # machine its answer.
    #
    # Settling again is not how a settled row is changed: its figure and its day
    # are corrected in place (``_door.apply_requested_status``), and a payment
    # that never happened is undone (step#6229).
    if is_identity_move(txn, settled_status_id(txn)):
        return Settled()

    if settles_from_entries(txn):
        _reject_another_figure(txn, shown, spent_on(txn))
        _reject_a_figure_for_an_envelope(txn, submitted)
        settle_from_entries(txn, settle_day=settle_day)
        return Settled()
    # The correction DECISION.  The echo rule -- a figure equal to what the row
    # would book anyway is not a correction -- is :func:`is_correction`'s,
    # asked by the verb and by no caller beside it (finding **N-231**): the reconcile
    # writer's telemetry reads this verb's RETURN rather than asking the
    # predicate a second time, which is the developer's 2026-08-17 ruling
    # and what closed finding **N-258**.  Writing an echoed figure would
    # populate a column that is
    # NULL on every uncorrected row, destroying the only signal that says a
    # human typed one, which is what ruling R-FB's own production
    # measurement is made of ("11 of 93 settled bills carry a hand-typed
    # correction").  That half is load-bearing rather than tidy: the
    # reconcile panel PREFILLS its amount box, so an untouched tick submits
    # the figure the row would have booked anyway.
    #
    # **Four doors reach it with a figure**, and naming them replaces a
    # sentence this comment carried from plan step X-ap ("the panel is the
    # ONLY caller") that stopped being true when the popover's figure was
    # threaded through ``apply_requested_status`` (2026-08-17) and the
    # matcher's transaction arm through the same door: the reconcile
    # panel's tick, the grid's Mark Paid, the full-edit popover and the
    # matcher.  A justification naming a caller that does not exist is
    # the defect ruling R-EC deleted a whole parameter for; it is corrected
    # here rather than left to read as coverage.
    #
    # ONE basis for the whole act (developer ruling, 2026-08-17): the
    # figure this settle books and the echo rule's comparison are two
    # questions about one row against one derivation, and building a basis
    # for each ran the paycheck engine twice per settle.  It was THREE
    # questions until plan step X-au-d, whose third was a cache refresh
    # this verb no longer performs -- a derived row holds no cache.
    basis = derived_amount_basis(txn.account.user_id, txn.scenario_id)
    # A payment landing on a card is dated as Credit dates one: the row's
    # own date, not today (task#3234, ruling#3225).
    if settle_day is None:
        settle_day = settle_day_on_a_card(txn, tender)
    # What this settle BOOKS, read from the same published rule the
    # reconcile panel prefills from, so the figure offered and the figure
    # recorded cannot differ.
    #
    # Asked of the row as a set of one (step#4093, ruling#4123:
    # callers price a set).
    booked = settle_amounts_by_key([txn], basis)[txn.id]
    _reject_another_figure(txn, shown, booked)
    correction = submitted if is_correction(submitted, booked) else None
    # Acts 1 and 2 in ONE call: what moved and the day.
    # The record is written by the seam rather than here so that what moved
    # and its day have ONE writer (finding **N-185**) -- two writers of one
    # money fact in one request is the shape this arc removes.
    #
    # Nothing an earlier payment recorded is corrected: this settle books what is
    # still to come, beside what a bill paid in part already holds (step#6239).
    payment = apply_status_change(
        txn, settled_status_id(txn), settle_day=settle_day,
        settlement=Settlement.from_settle(
            booked, correction, tender=tender,
        ),
    )
    return Settled(corrected=correction is not None, payment=payment)
