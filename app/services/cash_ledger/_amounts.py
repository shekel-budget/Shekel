"""
Shekel Budget App -- Cash ledger: what ONE row is WORTH to checking.

The per-transaction valuation rules, and nothing that sums or folds them.  Given
a single row, these answer "how much of this hits the checking balance right
now?" -- the cash analog of the loan replay's
:class:`~app.services.loan_ledger.PaymentOutcome`, which answers the same
question for one loan payment (principal / interest / escrow).

**The VALUATION is here and the AMOUNT is next door.**  :mod:`._amount_source`
answers *what is this row's amount* -- the quantity the amount column holds or
would hold, by ruling R-FI's rules.  This module answers *what is it
worth*, which composes that amount with an entered actual, an excluded status, a
soft delete and an envelope's purchases.  :func:`contributed_amount` is that
composition in one function and it took over from
``Transaction.effective_amount`` at plan step X-au-c2: a model property could not
resolve a derived amount -- it is a pure in-memory read, and a paycheck's
derivation needs the owner's whole pay-period set -- so the figure arrives as an
ARGUMENT a caller cannot forget.  :func:`contributions_by_key` is the batch a
reader with an item set uses, and
:func:`~app.services.row_valuation.settled_contribution` is the cheap accessor
for a reader whose items have all SETTLED.  The BUDGET sibling
of the batch is :func:`._amount_source.amounts_by_key`, which answers what an
item's amount IS rather than what it is worth (ruling E-21, plan step X-au-c2b).
**Every valuation here is a question about a PARENT** (**ruling#1983**):
a plan row is its own parent and a transfer leg's is its transfer
(:func:`~app.services.transfer_legs.parent_of`), so a leg is worth what its
transfer is and the leg twins this module carried (``leg_contribution_of``,
``leg_contributions_by_key``, ``planned_leg_contribution``) are deleted.
*The cheap accessor had a budget twin too -- ``owned_amount`` -- and plan step
X-bu DELETED it: a public accessor answering "what is this row's plan" from the
``estimated_amount`` column is a second spelling of what
:func:`._amount_source._resolve_transaction_amount` answers, and the two parted
on a row a cutover had declared DERIVED (finding **BAL-462**).  Its body is now
rule 1's own arm.  The accessor was ``owned_contribution`` and carried the SAME
shape at its fall-through; plan step **X-bx** deleted that too (finding
**BAL-465**), and the two steps did not end the same way.  X-bu's reader wanted
a PLAN, so it was re-pointed at the resolver.  This one's readers ask what a
row's money DID, and a row that has not settled has done nothing -- so the
fall-through became a REFUSAL rather than a second producer, and the name
changed to state the precondition the seven readers had always relied on.*

**The arms that need no producer live one module DOWN, in
:mod:`app.services.row_valuation`** (plan step X-au-c2).  ``fixed_contribution``
(the status / soft-delete / settlement gate) and ``settled_contribution`` are
pure per-row reads.  The loan stack
needs the second of them and cannot name this package without raising pylint's
``cyclic-import``, because :mod:`._amount_source` reaches UP into
``loan_payment_service`` for rule 4's producer; that module's docstring carries
the measurement.  Of the two, only ``settled_contribution`` is re-exported from
this package (``__init__``'s ``__all__``); ``fixed_contribution`` is imported
here for the valuations below, an internal use rather than public surface.
*There were THREE until plan step X-bx.  ``own_figure`` -- the NULL refusal that
keeps the amount model total -- sat there because the accessor above spelled the
OWN column read at its fall-through; deleting that spelling left both remaining
callers inside :mod:`._amount_source`, so the leaf MOVED there and is private
(``_own_figure``).  A caller that means "this row's OWN stored figure" is now,
by construction, one of the amount model's own two arms.*  There is
still exactly ONE definition of each rule, which is the claim this module
exists to make.  What is genuinely inverted is that upward reach, and plan step
X-au-g owns unwinding it.

**THE READ-TIME REPAIR IS GONE, and its deletion is what this module's shape
now records.**  Three functions stood at the top of it -- ``live_override``,
``live_amounts`` and ``display_amounts_by_id`` -- and beneath them two
valuations, ``income_amount`` (which consumed the override) and
``_expense_amount`` (a one-line forward that existed for symmetry with it).
Every one of them was the same mechanism: a row stored a figure the app also
COMPUTED, so a lookup laid the computation over the column at read time and
wrote nothing back (finding **N-224**).  Plan step X-au-g-2c-2 deleted its LOAN
half by declaring every transfer shadow DERIVED; plan step **X-au-d** deleted
the SALARY half the same way.  With no stored figure left to supersede,
``display_amounts_by_id`` was ``amounts_by_id`` and ``income_amount`` was
``_contribution_of`` -- two spellings of one walk, which ``CLAUDE.md`` rule 14
resolves by deleting a spelling rather than keeping them in step.  What the
callers ask now is the resolver directly.

Two rule families live here, split by the question they answer.

What a parent is worth while it is still PROJECTED -- a reservation, money not
yet gone -- is :func:`_contribution_of` for an ordinary row or a transfer and
:func:`_entry_aware_amount` for a row carrying purchases, the second being the
envelope reservation rather than a second amount rule.  A still-projected
TRANSFER is worth to each of its two accounts what :func:`_contribution_of` of
the transfer answers, its resolved amount (plan step **X-bi-6a**, ruling
**R-BAL13**: the same figure the TRANSFER rule answered for the shadow row a leg
replaced, read from the parent without the shadow in between).

What money that really MOVED is worth is the other, and it is deliberately
neither of the above:

  * :func:`app.services.money_moved.movement_cash_leg` is a movement's whole figure in its
    parent's direction, signed by the parent's transaction type (ruling
    **R-BAL35**) -- what the cash WALK folds for every dated movement and the
    ledger WRITER books for it, through one function.  A settled ROW is
    worth nothing of its own since plan step ``balance:X-bi-4a`` (ruling
    **R-BAL80**): its money is its movements'.  The reservation above cannot
    reach a settled row (it filters to ``is_projected``), and an un-dated
    purchase under one is a movement in flight, a plan item beside the
    reservation rather than a leg of the row (ruling **R-BAL77**).
    ``_cash_leg.settled_cash_leg`` -- ``settled_contribution -
    Sigma(credit entries) - Sigma(dated purchases)`` -- outlived that step by
    one cut as the statement matcher's pricing of a settled row and is
    deleted (ruling **R-BAL81**: a settled row is worth what its covering
    movement moves, ``money_moved.payment_of``; ``bank_import``'s
    question, stated there), read by neither the walk nor the ledger.

**Why they are one module (plan step D1c).**  They were split across two: the
override map's producer sat in the cash event sources while the rules that
read its output sat inside ``balance_calculator``, a PRODUCER module, where
the fence had ruled all four explicit non-producers.  (The override map itself
is gone as of plan step X-au-d, above; the reason the valuations live together
is not.)  A producer module holding
the valuation rules is what stranded them (finding N-30) -- and
the reservation formula was the one behind the grid-vs-savings divergence
(F-002 Pair C / E-25), which a sibling module documented itself as
"mirroring".  One home is what stops two producers agreeing by coincidence;
D1c deleted that mirror.  *The formula left this module at plan step
balance:X-ax*: what an envelope has left is also what a settled one carries
forward, so it is :class:`app.services.planned_and_spent.PlannedAndSpent`'s
(step#6232), read by the reservation here, by the carry and by the pages.

Services-boundary discipline (``CLAUDE.md`` Architecture / B6-01): plain data
in, ``Decimal`` out; no Flask import, no writes.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

# ``settled_contribution`` is imported for the package's public surface rather
# than for this module's own use: ``__init__`` re-exports it from here so a
# reader takes it from the same place as the valuations (see the module
# docstring).  Its budget twin ``owned_amount`` was re-exported beside it until
# plan step X-bu deleted the accessor.
# Pylint: ``unused-import`` -- the re-export IS the use; ``__init__`` names it.
from app.services.row_valuation import (  # pylint: disable=unused-import
    fixed_contribution,
    settled_contribution,
)
from app.services.money_moved import purchases_of
from app.services.planned_and_spent import PlannedAndSpent, planned_and_spent
from app.services.transfer_legs import PlanItem, PlanParent
from app.utils.balance_predicates import is_projected

from ._amount_source import (
    AmountBasis,
    _resolve_amount,
    _resolve_transaction_amount,
)
from ._input_graph import VALUATION
from ._inputs import _first_refusal_raised, _priced_each, _refusals_as_none


@dataclass(frozen=True)
class ReconciledThrough:
    """The day through which an account's movements are inside a declared balance.

    Ruling R-DH (a): an assertion is the CLOSING balance for its civil day, so
    a movement dated at or before that day is inside it by definition.

    **It answers for the MODELLED side now, and that narrowing is plan step
    X-f3a-1's** (ruling **R-FL**).  This was "the ONE statement of the question
    this whole arc turns on", and for a CASH line it no longer is: whether the
    bank showed a transaction or a purchase is a RECORDED fact, asked through
    :class:`~app.services.typed_balances.StatementCoverage`, because the developer's own bank
    exports measured the date comparison wrong on 70% of matched movements.
    What is left here is the case R-FL calls not an exception -- a payroll
    contribution (R-Z) and a modelled accrual (R-L / R-Y) are not lines anyone
    can tick, so the assertion legitimately outranks the model and the question
    really is "is this payday after the latest assertion".  (The posted
    self-heal's cost guard, which graded journal-entry DATES rather than lines,
    was one more until task#3133 deleted the self-heal.)

    An adversarial review once found a seventh statement of the rule hiding
    behind a loose date (``balance_at._asset_contributions``: a payroll
    contribution on a payday the assertion already covers is money the asserted
    balance contains, and modelling it again double counts); that consumer is
    one of the two this type now exists for.

    **The two days it stands between are types too** (finding#1338):
    :attr:`~app.services.typed_balances.CashAnchorFact.observed_on` and a side's bank day
    (``money_moved.Side.bank_day``) were plain ``date`` fields until step#6231,
    so ``x <= fact.observed_on`` compiled in any module.  It raises now
    (:mod:`app.utils.kinds_of_day`).

    **It is a TYPE rather than a bare date because the mistake it prevents is
    the one that cost production ``$4,001.42``.**  The question had FOUR
    implementations when
    ``docs/audits/balance_architecture/archive/anchor_settle_partition.md`` was
    written, three of them comparing different things in different units, and
    the plan's answer was a pylint checker that would flag a fifth.  A checker
    cannot see through ``earliest <= latest``, which is the very site finding
    N-133 / F4 was about, so it would have fenced everything except the one
    with the history.  This class fences it structurally instead: with no
    ordering methods, ``settled_on <= reconciled_through`` raises
    ``TypeError`` rather than silently answering the question a fifth way.
    Asking it correctly and asking it wrongly stopped being the same keystroke.

    A caller that genuinely needs the raw civil day -- an SQL bound, a rendered
    caption -- reads :attr:`observed_day` and says so at the call site.  That
    is the deliberate escape hatch, and naming it is the point: reaching for it
    is visible in review, where a ``<=`` was not.

    **Why the day and not the instant, measured.**  Neither instant available
    is a fact about money: ``Transaction.paid_at`` WAS ``db.func.now()`` at the
    click (deleted at plan step X-f1) and an assertion's ``created_at`` is
    when it was typed.  So the
    instant partition asked "which button was pressed first" and answered a
    question about cash with it.  On production 2026-07-31 an ordinary session
    -- read the bank, enter ``$1,307.66``, tick off what cleared -- recorded
    three already-cleared payments in the NINE SECONDS after the assertion and
    subtracted ``$4,001.42`` a second time, rendering ``-$4,021.37`` against a
    true ``-$19.95``.  Across four months of that account, 65 of 139 settled
    rows (``$19,602.13`` gross) were classified by click order, and the
    correction the model was forced to plug at each assertion totalled
    ``$40,554.34`` gross / ``-$6,998.90`` net against ``$15,367.94`` /
    ``-$940.06`` under this rule.  The instant partition's own stated evidence
    was ONE 2026-07-25 pair (an anchor at 12:57 UTC, two expenses at 13:07,
    ``$108.15`` a date-keyed rule absorbs -- finding cash D1); scored over the
    whole account rather than that pair, the day rule books a SMALLER plug at
    that very assertion (``$39.27`` against ``$68.88``), because the rows it
    absorbs were overwhelmingly recorded late rather than cleared late.

    **The residual is stated rather than hidden.**  A payment that genuinely
    clears AFTER the balance was observed on the same day is absorbed anyway,
    and the projection reads high until the next assertion.  It is bounded
    (median ``$184.55`` a day against the ``$4,161.47`` the instant rule
    produced on 2026-07-31) and it self-corrects at the next assertion.

    **What removes it is an OBSERVATION, not a second derived date.**  With
    both real dates recorded, a movement made after the balance was read still
    carries the same civil day as one made before it, so no rule comparing two
    dates can tell them apart (``anchor_settle_partition.md`` Section 10.3).
    The guess ends only where the user says what their statement showed --
    which plan step S1-c built for PURCHASES
    (``reconcile_service.record_settled_days``) and which a bank import would do
    for settles.  Until then this is the best available guess on the settle
    side, and saying so is the honest form of it.

    Attributes:
        observed_day: The civil day the account's latest balance assertion is
            the closing balance for (``AccountAnchorHistory.observed_on``), or
            ``None`` when no balance has ever been declared for it.  Read it
            only to render or to bound a query; to ask whether a movement is
            inside the balance, call :meth:`covers`.
    """

    observed_day: date | None

    def covers(self, event_day: date | None) -> bool:
        """Return whether an event dated *event_day* is inside this balance.

        Ruling R-DH (a): an assertion is the closing balance for its civil day,
        so a movement dated at or before that day is inside it.

        **Total in both the argument and the boundary**, so it is a rule rather
        than one with a precondition each caller must remember.  A ``None``
        *event_day* is a purchase whose posting day has never been observed --
        still outstanding, whatever any balance says (ruling R-DH (d) as
        restated at plan step S1-c: the engine never guesses a posting day).  A
        ``None`` :attr:`observed_day` is an account that has never had a
        balance declared, so there is nothing for anything to be inside of.

        **Totality is what the remaining callers need, and the paragraph that
        used to be here described callers this type no longer has.**  It
        explained how a ``False`` behaved inside the two walks' ``while`` loops
        -- loops plan step X-f3a-1 deleted, along with every cash caller of this
        method.  What asks it now is the modelled contribution feed (R-Z), for
        which a ``None`` on either side means "not inside any declared balance",
        which is the answer wanted and needs no precondition remembered.

        Args:
            event_day: The civil day the money moved -- a settled row's or a
                purchase's ``settled_on`` -- or ``None`` when it has not been
                observed.

        Returns:
            True when the event is already inside the declared balance.
        """
        if event_day is None or self.observed_day is None:
            return False
        return event_day <= self.observed_day


def contributed_amount(txn, resolved: Decimal) -> Decimal:
    """Return what *txn* contributes to a balance, given its RESOLVED amount.

    **The replacement for ``Transaction.effective_amount``** (plan step
    X-au-c2), and the argument is the whole difference.  That property was a
    pure in-memory read with four arms, the last of which was "the stored
    ``estimated_amount``" -- and under the amount model a derived row stores
    none, so it could not answer at all (ruling **R-FI**).  It could not be
    taught to: resolving a paycheck needs the owner's whole pay-period set --
    four of the engine's judgements read it (**N-390**), the biweekly rounding
    residue that was this sentence's reason having been deleted at plan step
    balance:X-aw -- so no per-row property can hold the derivation.

    Taking the figure as an ARGUMENT is what a caller cannot forget.  A property
    is free to read and answers whatever it can; this signature does not exist
    without a resolved figure, and the only way to get one for a row set is
    :func:`contributions_by_key`, which takes the basis the resolver requires.

    Args:
        txn: The row being valued.
        resolved: What its amount resolves to
            (:func:`~._amount_source._resolve_transaction_amount`).

    Returns:
        ``0`` for a row that contributes nothing, what the row RECORDED as
        having moved once it has settled, else *resolved*.
    """
    fixed = fixed_contribution(txn)
    return resolved if fixed is None else fixed


def contributions_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal]":
    """Return ``{cell_key(item): what its parent contributes}`` for *items*.

    **The BATCH valuation every reader that can see a still-projected item
    uses** (plan step X-au-c2), keyed by the side and valued by its parent
    (**ruling#1983**): a row by its id and its own worth, a transfer leg
    by its ``(transfer id, account id)`` and its transfer's, so the one
    ``contributions`` map the dashboard's bills and the calendar's day cells
    index holds rows and legs side by side.  ``contributions_by_id`` and its
    leg twin ``leg_contributions_by_key`` (leaf ``X-bi-6-1b``) were the two
    halves of it until that ruling.  It values each parent through
    :func:`_contribution_of`, resolving only the parents that reach the amount
    model at all -- so the paycheck engine runs once per read pass rather than
    once per row (finding **N-228**).

    **It TAKES the basis rather than building one** (plan step X-au-c2b).  A
    basis is pinned to an owner and a scenario, not to a row set, so a caller
    that also needs the budget map (:func:`~._amount_source.amounts_by_key`)
    asks both against ONE -- which is how a single request stopped running the
    paycheck engine once per row set (findings **N-268**, **N-269**).  A caller with a
    read pass passes ``ctx.amounts()``; one without builds its own with
    :func:`~._amount_basis.derived_amount_basis`, the interim that goes site
    by site as each producer takes its pass.

    Every key in *items* appears in the result, so a caller indexes it with
    ``[]`` and an item it forgot to price raises a ``KeyError`` where it is
    read.  There is deliberately no ``.get(key, default)`` shape: a default
    here is a fabricated figure in a money path.

    **It loads what it values before it values** (step#4093,
    ruling#4121), as :func:`~._amount_source.amounts_by_key` does, over
    :data:`~._input_graph.VALUATION`: the pricing graph
    plus a settled row's entries, the record it is worth.  The load and the
    walk are the set door's one body (:func:`._inputs._priced_each`), which
    :func:`contributions_by_key_or_none` reads too.

    Args:
        items: The rows and transfer legs to value, loaded in whatever shape
            the caller's own reads needed.  They may span accounts -- the
            basis is keyed on the owner, not on one account -- but every one
            must belong to *basis*'s owner and scenario.
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        ``{cell_key: Decimal}`` covering every item; a row's key is its id.
        A leg's value is a magnitude; its ``is_income`` says which way it
        moves the account.

    Raises:
        AmountUnresolvable: From the resolver, for the first parent in item
            order whose rule cannot answer; the set is refused whole and the
            items after it are not valued.  A refusal is never a fallback
            (see :mod:`app.services.cash_ledger._amount_source`).
        UnsupportedStateError: From the resolver, for a salary-linked row
            whose profile is in a state the tax law does not list (plan step
            salary:X-at-3).
    """
    return _first_refusal_raised(
        _priced_each(items, basis, VALUATION, _contribution_of),
    )


def contributions_by_key_or_none(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal | None]":
    """Return :func:`contributions_by_key`'s map, ``None`` for an item it cannot value.

    **Its per-item form** (ruling#4557), as
    :func:`~._amount_source.amounts_by_key_or_none` is the amounts door's:
    the same body (:func:`._inputs._priced_each`), one load for the whole
    set, and a refused item answers ``None`` alone where
    :func:`contributions_by_key` refuses the set.  For the settle
    composition's per-item form (``transaction_service
    .settle_amounts_by_key_or_none``), which the statement matcher prices
    its offer list through, counting an item it cannot price rather than
    hiding it or refusing the screen (finding **N-302**'s shape).  ``None``
    is never a figure: the caller says what an unvalued item means.

    Args:
        items: The rows and transfer legs to value, as
            :func:`contributions_by_key` takes them.
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        ``{cell_key: Decimal | None}`` covering every item.

    Raises:
        UnsupportedStateError: From the resolver, as
            :func:`contributions_by_key` raises it: no caller answers it
            per item.
    """
    return _refusals_as_none(
        _priced_each(items, basis, VALUATION, _contribution_of),
    )


def whole_amounts_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal]":
    """Return ``{cell_key(item): what the item comes to in all}`` for *items*.

    What a screen LISTING an item shows beside its name, whichever accounts
    its money is on: every purchase recorded against it plus the budget it
    still holds back (:func:`_entry_aware_amount`).  It differs from
    :func:`contributions_by_key` on one shape, an OPEN envelope its purchases
    have carried past its budget: ``$100.00`` budgeted with ``$130.00`` bought
    is ``$130.00`` here, where the plan alone says ``$100.00``
    (ruling#4938).  How much of it moved on ONE account is the balance seam's
    question (``balance_at.cash_moved_by_item``), and the two are one figure
    for an item whose money is all on that account.

    Args:
        items: The loaded rows and transfer legs, as
            :func:`contributions_by_key` takes them, a row with its
            ``entries`` loaded or loadable.  One load for the whole set, as
            every set door's (:func:`._inputs._priced_each`).
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        ``{cell_key: Decimal}`` covering every item, each a magnitude in the
        ordinary case and negative for an envelope its refunds carried below
        zero (ruling **bank_import:R-II**).

    Raises:
        AmountUnresolvable: From the resolver, for the first parent in item
            order whose rule cannot answer; the set is refused whole.
        UnsupportedStateError: From the resolver, as
            :func:`contributions_by_key` raises it.
    """
    return _first_refusal_raised(
        _priced_each(items, basis, VALUATION, _whole_amount),
    )


def _whole_amount(parent: PlanParent, basis: AmountBasis) -> Decimal:
    """Return what one parent comes to in all: its purchases and its unspent budget.

    Only an open envelope with something spent has both halves
    (:func:`_open_envelope`); every other parent, a settled envelope included, is
    worth :func:`_contribution_of`.

    Args:
        parent: The plan row or transfer.
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        The figure.
    """
    envelope = _open_envelope(parent, basis)
    if envelope is None:
        return _contribution_of(parent, basis)
    return envelope.left + envelope.spent


def _contribution_of(parent: PlanParent, basis: AmountBasis) -> Decimal:
    """Value one parent against *basis*, resolving it only if it must.

    The per-parent body of :func:`contributions_by_key`, and the ONE
    valuation of a plan row or a transfer (**ruling#1983**): what the
    parent is worth WITHOUT a producer -- ``0`` for one that does not
    contribute, the figure it RECORDED once it has settled
    (:func:`~app.services.row_valuation.fixed_contribution`) -- else its
    resolved amount (:func:`~._amount_source._resolve_amount`).

    That ordering is the point rather than an optimisation: an excluded row is
    worth ``$0.00`` and its derived amount has no producer to answer it, so a
    valuation that resolved first and gated afterwards would 500 on a row
    nobody is counting.  A transfer leg is valued as its transfer, so both
    legs of one transfer read one figure; ``leg_contribution_of`` restated
    these two steps over a leg's parent (leaf ``X-bi-6-1b``) until that
    ruling, and ``planned_leg_contribution`` restated the second alone for
    the cash fold's legs, which are never settled (plan step **X-bi-6a**).

    **Private since step#4093** (ruling#4123): it reads what it is
    handed and loads nothing, so a caller values a SET through
    :func:`contributions_by_key` (or the plan door,
    :func:`._flows.planned_deltas`), whose load runs first, one parent being
    a set of one.

    Args:
        parent: The plan row or transfer being valued
            (:func:`~app.services.transfer_legs.parent_of` of a leg).
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        What the parent contributes, as a magnitude.

    Raises:
        AmountUnresolvable: From the resolver, when the parent's rule cannot
            answer.  A refusal is never a fallback.
    """
    fixed = fixed_contribution(parent)
    if fixed is not None:
        return fixed
    return _resolve_amount(parent, basis)


def _entry_aware_amount(txn: PlanParent, basis: AmountBasis) -> Decimal:
    """Return what one still-planned expense parent still takes out of its account.

    An open envelope takes what it has LEFT, its budget less everything spent of
    it and never below zero
    (:attr:`app.services.planned_and_spent.PlannedAndSpent.left`, which a settled
    envelope's carry reads too).  Every other parent takes what it is worth
    (:func:`_contribution_of`).  The user's grocery bug, worked: `$500.00`
    budgeted and `$462.34` bought leaves `$37.66` to hold back.

    **Three tiers sum to what an envelope costs**, and this is one of them (plan
    step ``balance:X-bi-4a``, ruling **R-BAL77**).  A purchase the bank has taken
    is a movement on its own day in the ledger (ruling **R-FM**); one it has not
    is money on its way, a plan item of its own
    (:func:`app.services.money_moved.on_its_way`); what is not spent yet is held
    here.  Every purchase leaves this tier the moment it is recorded, whichever
    account it moved through: a card purchase spends the envelope's budget and its
    money is the card's (ruling **R-BAL75**).  So recording a purchase and typing
    a balance lower by the same amount cannot move the projected balance (ruling
    R-DH (c)).

    **It asks no date.**  A purchase records something that happened, so the write
    doors refuse one dated in the future
    (``entry_service._reject_future_purchase_date``, ruling R-M), and what a row is
    worth is a function of the row: the reader's clock decides when it lands
    (ruling R-G), never what it is worth.

    **The purchases are loaded before this runs**: every parent it is handed comes
    through the plan door (:func:`app.services.cash_ledger._flows.planned_deltas`),
    which loads them over :data:`~._input_graph.PROJECTION`.  One caller loading
    them and another not is what once showed `$160.00` on the grid and `$114.29`
    on /savings for one row (F-009, E-25); a caller that skips the load now pays a
    query and gets the same figure.

    Args:
        txn: The parent being valued (**ruling#1983**): a plan row, or the
            transfer a cash-fold leg is priced as, which holds no purchase.
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        What it still takes out of its account, as a magnitude.

    Raises:
        AmountUnresolvable: From the resolver, when the parent's rule cannot
            answer.
    """
    envelope = _open_envelope(txn, basis)
    if envelope is None:
        return _contribution_of(txn, basis)
    return envelope.left


def _open_envelope(
    parent: PlanParent, basis: AmountBasis,
) -> PlannedAndSpent | None:
    """Return an open envelope's budget beside what was spent of it, or ``None``.

    The budget is the RESOLVED amount (plan step X-au-c2), the figure
    :func:`_contribution_of` answers for the row while nothing is spent, so the
    two cannot price one row two ways.

    Args:
        parent: The plan row or transfer.
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        The :class:`~app.services.planned_and_spent.PlannedAndSpent`, or ``None``
        for a parent with no purchase, a transfer among them, and for one no
        longer Projected, whose record is what it is worth.

    Raises:
        AmountUnresolvable: As :func:`_entry_aware_amount` raises it.
    """
    # The purchases first: ``is_projected`` resolves a ``ref_cache`` id, which is
    # work a row holding none has no reason to pay for.
    if not purchases_of(parent) or not is_projected(parent):
        return None
    return planned_and_spent(parent, _resolve_transaction_amount(parent, basis))
