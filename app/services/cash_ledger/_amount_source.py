"""
Shekel Budget App -- Cash ledger: WHERE one row's amount comes from.

The TOTAL dispatch behind ruling **R-FI** (plan step **X-au-b**): a row's amount
is either its OWN -- a human authored the figure, or the money already moved --
or it is DERIVED, and a derived amount is not stored at all.  Five rules, one
per source, each delegating to the producer that already answers it.  Given a
row, :func:`_own_transaction_amount` answers what its amount column holds or
would hold, and REFUSES rather than falling back for a row it cannot place;
:func:`_resolve_transaction_amount` adds the money a carry-forward rolled into
the row, derived from its source and stored nowhere (plan step balance:X-ax,
:mod:`._carry`).

**What was used of an amount is here too since step#6129** (:func:`_money_of`,
:func:`money_by_key`), with what a plan comes to in all (:func:`_whole_amount`).
What is left of a carried envelope is part of the next one's amount, and what is left
of the money set aside for one-time expenses depends on what each of those comes to:
one recursion, so one module.

**This is the sibling of :mod:`._amounts`, not a second copy of it, and the two
answer different questions.**  This module answers *what is this row's amount* --
the quantity ``budget.transactions.estimated_amount`` and
``budget.transfers.amount`` carry, and the one plan step X-au-c1 made NULLABLE.
:mod:`._amounts` answers *what is this row worth to checking*, which composes
that amount with an entered actual, an excluded status and an envelope's
purchases.  Splitting them by question is what the package already does
(:mod:`app.services.cash_ledger` docstring's table).  **It is a separate module
rather than more of ``_amounts``, and that was a developer decision**
(2026-08-12): the two questions are different tiers, and ``_amounts`` was 690
lines against a live ``too-many-lines`` ceiling of 1000.  *Re-derived at plan
step X-bx, because a figure quoted as a REASON decays invisibly: ``_amounts``
reads 664.  The clause that followed -- "a ceiling nothing in ``app/`` exceeds"
-- is DELETED rather than tensed.  It is still true and it implied room that is
gone: three modules now sit exactly ON 1000 and two more at 999, so the ceiling
binds this tree generally and a module needing space must SPLIT, never shave.*
A module INSIDE this package rather than a new top-level service,
because the W9909 completeness fence is keyed on the package and prefix-matched,
so a sibling module is scoped the day it is written -- where a new top-level
module would escape it, which is finding N-28's shape.

**The six rules, and the DECLARATION that picks between them.**  They are NOT a
partition over a row's links -- ruling R-FI refuted that discriminator by
tracing -- because four of them are SUBSETS of another:

  1. **OWN** -- the row states its own figure, and SAYS SO by carrying
     ``amount_source_id IS NULL``.  A transfer with no definition, and a row a
     human re-priced.  **A settled row is NOT automatically one of them**: plan
     step X-au-c3 records what MOVED in its own columns and writes no plan
     column at all, so a settled row's plan keeps whatever ownership it had.
  2. **SALARY** -- a paycheck, priced by the salary profile driving its
     template (``salary_row_pricing.salary_net_on`` over the pass's
     ``SalaryPricing``).  A SUBSET of rule 3: ``SalaryProfile.template_id``
     names an ordinary transaction template.
  3. **TEMPLATE** -- an ordinary recurring row, priced by its definition's
     effective-dated series as of the row's OWN due date
     (``template_amount_service.amount_as_of``, plan step X-au-a).
  4. **LOAN_PAYMENT** -- a loan payment's parent TRANSFER, priced by the loan
     (:func:`._loan_pricing.derive_cash`, a module of this package since plan
     step X-au-g-2a).  A SUBSET of rule 3: a loan payment's definition is a
     transfer template.  **It was a rule about the SHADOW until plan step
     X-au-f-2** (ruling **R-BAL10**), where it moved onto the transfer and
     took the standing ``extra_principal`` with it.
  5. **CARD_PAYMENT** -- a card's worked-out payment, priced inside the card's
     own balance (plan step ``credit_card:CC-6``; rulings **R-CC22**,
     ruling#2666, ruling#2887): what the card owes on the rule's day, less the
     credits not yet inside that figure, never more than what is left of it now,
     floor zero.  A SUBSET of rule 3: its definition is a transfer template.  The
     answer is a fold's, so the read pass injects it
     (:attr:`AmountBasis.card_payments`).
  6. **TAX_RETURN** -- a year's refund, or the tax owed, priced by the Taxes
     tab's own figure for the year before the row's date (step#7648;
     :attr:`AmountBasis.tax_years`).  A SUBSET of rule 3: its definition is an
     ordinary transaction template that names the return.

An earlier rule, **TRANSFER**, numbered 5 until the card's rule took the
number, priced a transfer's two shadow rows by their parent (a row
declaring ``parent_transfer``).  Plan step ``balance:X-bi-6-4d-2``
deleted the shadows (ruling **R-BAL166**), and plan
step ``balance:X-bi-6-5`` deleted the rule, its refusal of a row with no
parent to read, and the relation (finding **BAL-642**).  A leg is priced as
its parent (:func:`_resolve_amount`).

**WHICH rule owns a row is next door** (:mod:`._amount_rule`, split out at plan
step X-au-f-2 when this module passed ``max-module-lines``).  That leaf holds
the :class:`AmountRule` enum, both classifiers and their refinement tables; this
one holds what each rule ANSWERS.  The seam is *ownership is DECLARED and the
refinement is READ* -- plan step X-au-c2's design, finding **N-262** -- and the
argument for it is written once, there.  **SIX RULES, TWO ROW TABLES, and
neither table takes all six**: a TRANSACTION takes rules 1, 2, 3 and 6
(:func:`_own_transaction_amount`), a TRANSFER takes rules 1, 3, 4 and 5
(:func:`_resolve_transfer_amount`).  Each has its own total dispatch below, and
the suite grades their UNION against the enum.

**WHICH TABLE prices a plan item is asked ONCE, in :func:`_resolve_amount`**
(**ruling#1983**, "price the parent, draw the side").  A plan item is a
row or one side of a transfer, and its PARENT -- the row itself, or the
transfer -- stores its money facts once
(:func:`~app.services.transfer_legs.parent_of`).  Every reader of a plan
asks :func:`_resolve_amount` of a parent, and a page's map is
:func:`amounts_by_key`, keyed by the side and valued by its parent, so both
sides of one transfer read one figure.  The leg twins this replaced
(``leg_amounts_by_key`` here and ``planned_leg_contribution`` in
:mod:`._amounts`) were the same expression spelled a second and a third time.

**What the column read buys is a resolver whose answer cannot contradict the
CHECK.**  Until plan step X-au-c2 the OWN arm was INFERRED from ``is_override``
and from having left Projected, neither of which
``ck_transactions_amount_ownership`` can see -- so four live doors could write a
row the schema admits and this dispatch refuses: a pay-period move alone sets the
flag (``routes/transactions/mutations.py:251``), carry-forward sets it in a bulk
``query.update`` no ORM validator sees (``carry_forward_service._discrete``),
and Cancelled (and Credit, a status until step#1034) left Projected WITHOUT entering
the settled band, so no freeze ever fired.  Production carried 7 Cancelled and 2 Credit
template-linked rows then and ``routes/grid/_items.py``'s ``load_grid_items`` loads every one
of them with no status predicate,
so the first bucket to derive would have taken out the whole screen.  Asking the
column instead makes the two agree by construction: the state the CHECK pairs a
figure with is exactly the state this dispatch answers from that figure.

X-au-c1 backfilled no declaration at all, so every row was OWN and this resolver
answered its stored column through ONE arm.  That is what made X-au-c2's
fifteen-module reader refactor byte-identical by construction rather than by
measurement -- before it, a Projected template-linked row priced from the SERIES
and agreed with its column only because X-au-b measured ``$0.00`` drift.  **The
per-kind cutovers are what stamp a relation as each bucket stops being priced**:
X-au-g-2c-2 declared every transfer SHADOW (350 rows on production, 2026-09-01;
plan step ``balance:X-bi-6-4d-2`` deleted the shadows), **X-au-d** every
non-override SALARY row (59 rows, 2026-09-02), **X-au-e** the non-override
TEMPLATE rows and **X-au-f** a generated transfer's own amount.  *The sentence
this replaces still said every production row was OWN; it went stale at the
first of those and is corrected here rather than at the step that made it false
a second time.*  A CC payback was the one kind OWN here by its column while its
amount was derived (a copy of its source's figure, or the sum of the source's
card purchases), until step#1034 deleted the last of them.

**A refusal is a refusal, never a fallback.**  Where a derived rule's producer
cannot answer -- an EMPTY series, no live net for the row's period, a loan
whose basis will not resolve, a missing parent
-- :class:`~app.exceptions.AmountUnresolvable` is raised naming the row and the
rule.  Falling back to the stored column would publish exactly the stale figure
this arc exists to delete, and once a per-kind cutover (plan steps
X-au-d..X-au-i) declares that row's relation its column is NULL, so the fallback
would be a ``None`` in a money path.  Zero rows on
production take any refusal arm (measured 2026-08-12 over all 997), so each one
carries a seeded control instead.

**The DERIVATION tier is separate, and finding N-228 is why.**  The salary
derivation runs the paycheck engine over the owner's WHOLE pay-period set, so
asking it per row is quadratic work and was already measured as a defect.
:func:`amount_basis` holds each live derivation ONCE and hands the resolver
both; the rules read the derivation their own kind owns, so which rule applies
is never decided by which map a row appears in.  That distinction is the refuted
discriminator one level down.  It is keyed on a ``(user_id, scenario_id)`` pair
rather than on an ``Account`` -- it only ever read ``account.user_id`` -- so a
CROSS-ACCOUNT reader builds one basis for everything it loaded instead of
grouping its rows by account first (plan step X-au-c2).

**A basis is pinned to an OWNER and a SCENARIO, not to a row set** (plan step
X-au-c2b), and that is what makes "one pricing pass per read pass" structural
rather than a convention each surface remembers.  Everything expensive here is
scoped that way already -- the paycheck engine by owner, a loan's P&I and escrow
history by loan -- so storing per-row ANSWERS made a pass row-set-shaped for no
reason and cost a re-derivation every time a request loaded a second row set
(findings **N-268**, **N-269**).  A read pass carries its own through
``balance_at.BalanceContext.amounts``; a write door that prices one row builds
one and pays only for the rules that row reaches.

**Each rule's arm is :mod:`._rule_answers`'s**, moved there when the merge of
``dev`` at task#5011 took this module past the 1,000-line ceiling: the
doors here look a row's rule up in its two tables,
:data:`~._rule_answers._RULE_ANSWERS` and
:data:`~._rule_answers._TRANSFER_RULE_ANSWERS`, and read nothing else there.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): plain data and ORM
rows in, ``Decimal`` out; no Flask import, no writes.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import replace
from decimal import Decimal

from app.exceptions import AmountUnresolvable
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.money_moved import spent_on
from app.services.planned_and_spent import PlannedAndSpent
from app.services.row_valuation import fixed_contribution
from app.services.transfer_legs import PlanItem, PlanParent
from app.utils.balance_predicates import is_projected

from ._amount_basis import AmountBasis
from ._amount_rule import amount_rule, transfer_amount_rule
from ._carry import _carries_into
from ._input_graph import PRICING, SETTLEMENT
from ._inputs import _first_refusal_raised, _priced_each, _refusals_as_none
from ._rule_answers import _RULE_ANSWERS, _TRANSFER_RULE_ANSWERS
from ._set_aside import Taken, _comes_out, _set_aside_in, _spent_from, _taken_from


def _resolve_transaction_amount(txn, basis: AmountBasis) -> Decimal:
    """Return what *txn*'s amount is: its own amount, plus any money carried into it.

    The resolver plan step X-au-b exists to build.  It is TOTAL over rows -- one
    of the three rules a transaction takes applies to every one -- and total in
    its answer: it returns a
    ``Decimal`` or it raises, never ``None`` and never a plausible substitute.

    **A row's amount is a COMPOSITION since plan step balance:X-ax**
    (**ruling#3973**)::

        amount(row) = own amount(row)
                      + sum(what source has left
                            for each source in row.carried_from)

    :func:`_own_transaction_amount` is the rule dispatch, which this function
    was until that step; the second term is what every settled envelope a
    carry-forward linked into the row carries into it
    (:func:`._carry._carries_into`), each source's budget being this same
    function's answer for it (:func:`_money_of`), so a chain composes: a row
    carried into, settled and carried on passes forward what it received and did
    not spend.  The
    sources are the row's own relation (``Transaction.carried_from``, **ruling#4052**), an
    input of :data:`~._input_graph.PRICING` like its definition, so each set
    door loads the whole chain before this runs, and a link or purchase written
    in memory reaches the next price.  What one-time expenses took from a source
    set aside for them does not: the pass keeps it once read
    (:class:`~._set_aside.TakenOut`).  A deleted
    source is none of them (its link went with it).  The recursion ends
    because a link needs a settled source
    (``fk_transactions_closed_is_settled``) and a carry only lands in a
    row that has not settled, so no chain returns to a row in it.  A row
    nothing rolled into answers its own amount exactly, as it did before the
    step.  Every reader of a row's BUDGET, its WORTH to a balance or its plan in
    a report asks this; a reader that offers or writes the row's OWN figure asks
    the own doors (:mod:`._own_amounts`), since writing the total back as an own
    figure would count the carried money twice.

    **Two controls grade it, and each can FAIL.**
    ``tests/manual/verify_amount_resolver.py`` resolves every transaction row
    of a database the operator names: its first pass fails on any row that
    refuses, and its perturbation pass moves one source at a time -- the
    row's own column, a definition's price series, a salary profile -- and
    fails unless each row its expectation says must follow does, and every
    other row holds.  That expectation is read off the declarations and
    stored columns and makes no call to this function, though it shares the
    classifier :func:`amount_rule` with it; the harness's docstring holds its
    negative control and what else it cannot see.  The
    ``tests/test_services/test_amount_source/`` package grades what no
    database shows: the figure each rule answers, hand-computed, and each of
    a rule's refusals reached and shown to raise
    (``test_what_each_rule_answers.py``); the dispatch's totality, the
    declaration that picks the rule, the scenario pin's refusal, and the
    status and clock no rule reads (``test_which_rule_prices_a_row.py``); the
    column the rules do not read,
    and the basis this reads (``test_what_pricing_reads.py``); and a
    definition's price and the maps that answer through the basis
    (``test_definitions_and_the_batch.py``).

    *This paragraph said "proven equal to the answer the app gives today for
    every one of the 997 rows" of the 2026-08-12 production clone, on that
    harness's word, until task#3886.  The harness struck the figure: its
    agreement pass compared this function with itself, and plan step X-bl-1
    deleted it.  The sentence after it said the app gave two answers, the
    grid's override map and the dashboard's raw column (finding **N-224**),
    and that the oracle graded the first.  Plan step X-au-c2b put the
    dashboard on :func:`amounts_by_key` and X-au-d deleted the last of the
    override map (:mod:`._amounts`' docstring), so the app's answer is this
    function's and there is no second one to grade it against.*

    **It was UNWIRED at plan step X-au-b**: nothing in ``app/`` called it
    until plan step X-au-c2 routed the readers through it, and X-au-c3 made a
    settled row RECORD what moved.

    **What pricing reads, the amount model loads** (step#4093,
    ruling#4121): each set door re-selects what the rows it is handed
    miss, where it is missing, over the graph :mod:`._input_graph`
    declares, so a caller loads only what its own screen reads.  That graph
    was a paragraph naming seven relationships every routed loader had to
    remember, then from plan step X-au-g-2c-2 an option set,
    ``pricing_load_options``, re-exported from this package for loaders to
    apply, because that step is what made the ``Transaction.transfer`` chain
    load-bearing -- a transfer shadow was DERIVED from then, so a surface
    that loaded projected shadows walked to a parent per row without it.
    Plan step ``balance:X-bi-6-4d-2`` deleted the shadows (ruling
    **R-BAL166**); the grid prices a transfer's legs since leaf ``X-bi-6-1``
    (:func:`amounts_by_key` over their parents), and the cash fold and the
    loan payment feed read projected transfers as legs of the PARENT.  The
    option sets went at task#4569 with the last loader that applied
    one.

    **Private since step#4093** (ruling#4123): it reads what it is
    handed and loads nothing, so a caller prices a SET of rows through
    :func:`amounts_by_key` or :func:`~._amounts.contributions_by_key`, which
    load what this reads first, one row being a set of one.  It is reached
    through :func:`_resolve_amount`, and from the envelope reservation
    (``_amounts._entry_aware_amount``) under the plan door's own load.  A
    public one-row form was what let a caller price row by row in a loop,
    each row costing a statement per input it had not loaded.

    **The scenario pin is checked in** :func:`_own_transaction_amount`, for
    this row and then for each source.  A carry joins rows of one owner and
    scenario (``fk_transactions_rolled_into``), so a source never refuses where
    its target did not.

    Args:
        txn: The :class:`~app.models.transaction.Transaction` to price.  It must
            belong to *basis*'s scenario.
        basis: The read pass's :class:`AmountBasis` (:func:`amount_basis`).

    Returns:
        The row's amount as a ``Decimal``, carried money included.

    Raises:
        AmountUnresolvable: When *txn* belongs to another scenario than *basis*,
            or when the rule that owns this row, or a source carried into it,
            cannot answer.  See the module docstring: a refusal is never a
            fallback.

            **No OTHER exception this arc defines reaches a caller here**
            -- ``amount_rule`` can still raise ``KeyError`` for a ref member
            added without a rule beside it, which is documented at that
            dispatch -- **and a second clause here said otherwise until plan
            step X-au-g-2c-1 re-took it.**  That clause named a refusal of a
            missing settle day, "propagated from the DERIVE-mode loan arm,
            whose producer loads the loan's payment history" -- true when it was
            written and false since plan step **X-au-g-1** deleted that load.
            The derive arm reaches ``_loan_installment._installment_cash``,
            which derives an installment date (``loan_loaders.installment_for``,
            total: a stored ``due_date`` or one computed from the period start)
            and reads a rate period and an escrow
            version on it.  No settle day is consulted on any of the four
            rules' paths.  A stale ``Raises:`` is the quietest kind of false
            claim: nothing executes it, so nothing contradicts it.

        UnsupportedStateError: Another arc's refusal, through the salary rule's
            pricer (plan step salary:X-at-3): a salary-linked row whose
            profile is in a state the tax law does not list.  It is a refusal
            like the one above and is answered app-wide by its own page
            (:mod:`app.error_handlers`); ``salary_profile_service
            .archive_profile``, which answers :class:`AmountUnresolvable`
            alone per row (:func:`amounts_by_key_or_none`), lets it
            through, so such a profile cannot be archived
            while a row it prices still derives its figure from the profile
            (the usual case: a template whose rows fall in the saved
            calendar) until its state is one the law lists.
    """
    carries = _carries_into(txn, lambda source: _money_of(source, basis))
    return _own_transaction_amount(txn, basis) + sum(
        (carry.amount for carry in carries), Decimal("0"),
    )


def _own_transaction_amount(txn, basis: AmountBasis) -> Decimal:
    """Return *txn*'s OWN amount: what the rule that owns it answers, before any carry.

    The rule dispatch (ruling **R-FI**'s rules 1 to 3), which
    :func:`_resolve_transaction_amount` composes with the money carried into the
    row (plan step balance:X-ax, **ruling#3973**).  A row a carry landed in
    keeps its own price: a recurring row its definition's, a hand-priced row
    the figure its owner typed.  A caller asks it of a SET, through
    :mod:`._own_amounts`.

    **It no longer asks whether *txn* was in the basis's row set** (plan step
    X-au-c2b).  A basis holds DERIVATIONS pinned to an owner and a scenario, not
    answers pinned to a row set, so every row of that owner and scenario is
    resolvable against it and the membership refusal this used to raise has no
    state left to describe.

    **What it asks INSTEAD is the pin the caller can still get wrong**, and the
    substitution is the point rather than a smaller guard.  ``priced_ids``
    caught "this row was not in the set I built over"; it could not catch "this
    basis belongs to another scenario", which is the mistake that actually
    changes a figure -- ``basis.salary`` answers from ITS scenario's profiles,
    so a foreign basis answers a different paycheck
    with no error at all.  A row states its own ``scenario_id`` in a column, so
    the check is free and TOTAL where the membership set was neither.

    An adversarial review of this step's own build is what put it here: the
    control that replaced the deleted membership test proved the SAFE direction
    (a basis answers for a row it was not built over) and left the unsafe one --
    a silently different number -- with nothing asserting it.

    Args:
        txn: The :class:`~app.models.transaction.Transaction` to price.  It must
            belong to *basis*'s scenario.
        basis: The read pass's :class:`AmountBasis` (:func:`amount_basis`).

    Returns:
        The row's own amount as a ``Decimal``.

    Raises:
        AmountUnresolvable: When *txn* belongs to another scenario than *basis*,
            or when the rule that owns this row cannot answer for it.
        UnsupportedStateError: From the salary rule's pricer, as
            :func:`_resolve_transaction_amount` states.
    """
    if txn.scenario_id != basis.scenario_id:
        raise AmountUnresolvable(
            f"Transaction {txn.id} is in scenario {txn.scenario_id} and this "
            f"AmountBasis prices scenario {basis.scenario_id}. Resolving it "
            "here would price it from another scenario's salary profiles and "
            "another scenario's loans -- a different figure, with nothing to "
            "say so. Build the basis for the scenario you are pricing."
        )
    return _RULE_ANSWERS[amount_rule(txn)](txn, basis)


def _resolve_amount(parent: PlanParent, basis: AmountBasis) -> Decimal:
    """Return what *parent*'s amount is, by its table's rule set.

    **The ONE place the plan amount branches on a parent's table**
    (**ruling#1983**): a plan row is priced by :func:`_resolve_transaction_amount`,
    a transfer by :func:`_resolve_transfer_amount` -- the two R-FI rule tables,
    which differ in which rules a table takes (module docstring), and in that
    only a row receives a carry (plan step balance:X-ax).  Every door that
    prices a plan item asks this of the item's
    :func:`~app.services.transfer_legs.parent_of`, so a transfer's two sides
    read the one stored figure and a rule changed once changes both shapes.

    It replaces ``planned_leg_contribution`` (``._amounts``) and this module's
    ``leg_amounts_by_key``, each the transfer arm of this branch spelled again
    for a side (leaves ``X-bi-6a`` and ``X-bi-6-1``).

    **Private since step#4093** (ruling#4123), with the two table arms
    it branches to: a caller prices a SET through :func:`amounts_by_key`,
    whose load runs first, so nothing outside the amount model can price one
    parent at a time in a loop.

    Args:
        parent: The plan row or transfer to price.
        basis: The read pass's :class:`AmountBasis` (:func:`amount_basis`).

    Returns:
        The parent's amount as a ``Decimal``.

    Raises:
        AmountUnresolvable: From the table's resolver, when the rule that owns
            *parent* cannot answer (or, for a row, when *basis* prices another
            scenario).
        UnsupportedStateError: From :func:`_resolve_transaction_amount`'s
            salary rule, for a row whose profile is in a state the tax law
            does not list (plan step salary:X-at-3).
    """
    if isinstance(parent, Transfer):
        return _resolve_transfer_amount(parent, basis)
    return _resolve_transaction_amount(parent, basis)


def _money_of(
    parent: PlanParent, basis: AmountBasis, closing: Collection[int] = frozenset(),
) -> PlannedAndSpent:
    """Return what *parent* was to cost, what was spent on it and what came out of it.

    **The one place a plan's three figures are put together** (step#6129), so what a
    page says is left, what a balance holds back and what an envelope carries on
    cannot leave one out.

    What came out of a plan is zero but for the money its owner sets aside for
    one-time expenses, and is what each of them took, added up (:func:`_shares_of`).

    Args:
        parent: The plan row or transfer, what was recorded for it loaded or loadable.
        basis: The read pass's :class:`AmountBasis`.
        closing: The one-time expenses to price as closed (:func:`money_once_closed`).

    Returns:
        The :class:`~app.services.planned_and_spent.PlannedAndSpent`.

    Raises:
        AmountUnresolvable: When the rule that owns *parent*, or an expense that
            comes out of it, cannot answer.
        UnsupportedStateError: From the salary rule's pricer.
    """
    return PlannedAndSpent(
        planned=_resolve_amount(parent, basis),
        spent=spent_on(parent),
        taken=sum(
            (share.amount for share in _shares_of(parent, basis, closing)), Decimal("0"),
        ),
    )


def _shares_of(
    parent: PlanParent, basis: AmountBasis, closing: Collection[int] = frozenset(),
) -> list[Taken]:
    """Return what each one-time expense took from *parent*, first made first.

    Each expense is priced by :func:`_whole_amount`, and no row set aside for them is
    ever one of them, so the recursion ends.

    Args:
        parent: The plan row or transfer.
        basis: The read pass's :class:`AmountBasis`, which keeps what it has read.
        closing: The ids of expenses to price as closed, at what was spent on each.  What
            they then took is worked out apart from what the pass keeps.

    Returns:
        :func:`~._set_aside._taken_from`'s answer: none for any plan but the money
        set aside for them.
    """
    return _taken_from(
        parent, replace(basis.set_aside, taken={}) if closing else basis.set_aside,
        comes_to=lambda expense: (
            spent_on(expense) if expense.id in closing else _whole_amount(expense, basis)
        ),
        room_in=lambda row: _resolve_amount(row, basis) - spent_on(row),
    )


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


def _open_envelope(
    parent: PlanParent, basis: AmountBasis,
) -> PlannedAndSpent | None:
    """Return an open envelope's three figures (:func:`_money_of`), or ``None``.

    Its budget is the RESOLVED amount (plan step X-au-c2), the figure
    :func:`_contribution_of` answers for the row while nothing is spent, so the
    two cannot price one row two ways.

    Args:
        parent: The plan row or transfer.
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        The :class:`~app.services.planned_and_spent.PlannedAndSpent`, or ``None``
        for a parent nothing was used of, which is worth its amount: one with no
        purchase that is not set aside for one-time expenses, a transfer among
        them.  ``None`` too for one no longer Projected, whose record is what it is
        worth.

    Raises:
        AmountUnresolvable: As :func:`_money_of` raises it.
    """
    # What was used first: ``is_projected`` resolves a ``ref_cache`` id, which is
    # work a row nothing was used of has no reason to pay for.
    was_used = bool(parent.purchases) or parent.takes_one_time_expenses
    if not was_used or not is_projected(parent):
        return None
    return _money_of(parent, basis)


def _whole_amount(parent: PlanParent, basis: AmountBasis) -> Decimal:
    """Return what one parent comes to in all: its purchases and what it still holds.

    Only an open envelope with something used has both halves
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


def amounts_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal]":
    """Return ``{cell_key(item): what its parent's amount IS}`` for *items*.

    **The batch every reader that takes an item's BUDGET uses** (plan step
    X-au-c2b), keyed by the side and valued by its parent
    (**ruling#1983**): a row by its id and its own plan, a transfer leg by its
    ``(transfer id, account id)`` and its transfer's plan
    (:func:`_resolve_amount`), so the one ``budgets`` map a page publishes
    holds both shapes and both legs of one transfer read one figure -- the
    figure the transfer popover the same click opens shows
    (``routes._render_helpers.transfer_budgets``).  ``amounts_by_id`` and its
    leg twin ``leg_amounts_by_key`` (leaf ``X-bi-6-1``, ruling **R-BAL87**)
    were the two halves of it until that ruling.  The resolver is asked once
    per item rather than once per parent because the cost is a lookup on
    every arm but a derive-mode loan payment's, and a cache here would be a
    second home for the answer.

    It is the sibling of :func:`~._amounts.contributions_by_key` rather than
    a second spelling of it.  The two answer different questions and a
    reader wants one or the other:

      * a CONTRIBUTION is what the item is worth to a balance -- ``0`` for an
        excluded parent, what the parent RECORDED as having moved once it has
        settled (``row_valuation.settled_figure``), else the resolved amount;
      * an AMOUNT is what the item's budget IS, unconditionally.

    **Ruling E-21 is why the second exists.**  An entry-tracked bill row's
    budget base is ``estimated_amount`` -- never what the row recorded as
    having moved, never status-dependent -- so the row's three figures (the amount cell, the
    remaining, the over-budget flag) all answer one question.  A contribution
    would break both halves of that: it answers ``$0.00`` for a Cancelled
    envelope, whose budget is still its budget, and it answers the entered
    actual for a settled one, which would silently re-base a variance on the
    number it is being compared against.

    **There is deliberately NO status gate above the resolve**, which is the one
    place this differs in shape from ``contributions_by_key``.  That batch gates
    first because an excluded row is worth ``$0.00`` and has no producer to
    answer it; here the excluded row's budget is exactly what is being asked
    for, so the resolver is asked for every row.  A per-kind cutover
    (X-au-d..X-au-i) that declares a row derived owes that row a producer that
    answers whatever its status -- and rule 2 and rule 4 stopped reading status
    at this same step precisely so they can.

    Every key in *items* appears in the result, so a caller indexes it with
    ``[]`` and an item it forgot to price raises a ``KeyError`` where it is
    read.  There is deliberately no ``.get(key, default)`` shape: a default
    here is a fabricated figure in a money path.

    **It loads what it prices before it prices** (step#4093,
    ruling#4121): whatever the parents miss of what the rules read is
    re-selected first, over
    :data:`~._input_graph.PRICING`, so the resolve below
    runs no query whatever its caller loaded, and a set already loaded
    costs none at all.  The load and the walk are the set door's one body
    (:func:`._inputs._priced_each`), which :func:`amounts_by_key_or_none`
    reads too.

    Args:
        items: The rows and transfer legs to price, loaded in whatever shape
            the caller's own reads needed.  They may span accounts -- the
            basis is keyed on the owner, not on one account -- but every one
            must belong to *basis*'s owner and scenario.
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        ``{cell_key: Decimal}`` covering every item; a row's key is its id.

    Raises:
        AmountUnresolvable: From the resolver, for the first parent in item
            order whose rule cannot answer; the set is refused whole and the
            items after it are not priced.  A refusal is never a fallback
            (see the module docstring).
        UnsupportedStateError: From the resolver, for a salary-linked row
            whose profile is in a state the tax law does not list (plan step
            salary:X-at-3).
    """
    return _first_refusal_raised(
        _priced_each(items, basis, PRICING, _resolve_amount),
    )


def amounts_by_key_or_none(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal | None]":
    """Return :func:`amounts_by_key`'s map, ``None`` for an item it cannot price.

    **Its per-item form** (ruling#4557): the same body
    (:func:`._inputs._priced_each`), one load for the whole set, and a
    refused item answers ``None`` alone where :func:`amounts_by_key`
    refuses the set.  For a caller whose rule is that an item the amount
    model cannot price is left as it is while its neighbours are priced --
    the salary archive, which leaves such a row declared -- so that caller
    asks its whole list once rather than a set of one per item around a
    ``try``.  ``None`` is never a figure: the caller says what an unpriced
    item means, and no default stands in for one.

    Args:
        items: The rows and transfer legs to price, as
            :func:`amounts_by_key` takes them.
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        ``{cell_key: Decimal | None}`` covering every item.

    Raises:
        UnsupportedStateError: From the resolver, as
            :func:`amounts_by_key` raises it: no caller answers it per item.
    """
    return _refusals_as_none(
        _priced_each(items, basis, PRICING, _resolve_amount),
    )


def money_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], PlannedAndSpent]":
    """Return ``{cell_key(item): its parent's three figures}`` for *items*.

    What a reader asks that shows or adds up what is LEFT of a plan, or how far it
    went over (:class:`~app.services.planned_and_spent.PlannedAndSpent`):
    :func:`amounts_by_key` is one of the three, for a reader that wants it alone.
    A page that needs both asks this once and reads the amounts off it
    (:func:`~app.services.planned_and_spent.planned_amounts`).

    Args:
        items: The rows and transfer legs, as :func:`amounts_by_key` takes them.
            What was recorded for each row is loaded with what prices it
            (:data:`~._input_graph.SETTLEMENT`).
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        ``{cell_key: PlannedAndSpent}`` covering every item; a row's key is its id.

    Raises:
        AmountUnresolvable: For the first parent in item order whose rule cannot
            answer; the set is refused whole.
        UnsupportedStateError: From the salary rule's pricer.
    """
    return _first_refusal_raised(
        _priced_each(items, basis, SETTLEMENT, _money_of),
    )


def money_once_closed(
    row: Transaction, closing: Iterable[Transaction], basis: AmountBasis,
) -> PlannedAndSpent:
    """Return *row*'s three figures as they will stand once *closing* are closed as well.

    For a page that says what an act will do before it closes several rows together, as
    Carry Forward's window does (step#6129).  $350.00 is set aside and a one-time envelope of
    $100.00 that carries nothing on holds $40.00 of purchases: open it takes all $100.00, and
    closed the $40.00, so $310.00 is what is left once both are.

    Args:
        row: The money set aside for one-time expenses, priced on this pass already
            (:func:`money_by_key`), so what it reads is loaded.
        closing: The rows that close with it and carry nothing on.
        basis: The read pass's :class:`AmountBasis`.

    Raises:
        AmountUnresolvable: When the rule that owns an expense cannot answer.
    """
    return _money_of(row, basis, frozenset(one.id for one in closing))


def taken_by(row: Transaction, basis: AmountBasis) -> list[Taken]:
    """Return what each one-time expense took from the money *row* sets aside for them.

    What the row's popup lists (step#6129).  They add up to the
    :attr:`~app.services.planned_and_spent.PlannedAndSpent.taken` that
    :func:`money_by_key` answers for it on the same pass, being that figure's parts.

    Args:
        row: The plan row.
        basis: The read pass's :class:`AmountBasis`.

    Returns:
        One :class:`~._set_aside.Taken` for each that took something or gave some back,
        first made first, and after them the purchase being tried on a pass that holds one;
        none for a row that sets nothing aside.

    Raises:
        AmountUnresolvable: When the rule that owns an expense cannot answer.
    """
    return _shares_of(row, basis)


def set_aside_for(
    filed_on: Account, paycheck_id: int, basis: AmountBasis,
) -> list[Transaction]:
    """Return the rows a one-time expense would come out of in a paycheck.

    One in almost every paycheck, and none where nothing is set aside there or the
    account's spending is its own (:func:`~app.services.one_time_expenses.is_spent_from`).
    For a page that says what an expense takes, or would, before it says it comes out
    (step#6129).

    Args:
        filed_on: The account the expense is filed on, or would be.
        paycheck_id: The saved paycheck whose money it is.
        basis: The read pass's :class:`AmountBasis`, which keeps what it has read.

    Returns:
        The rows, first made first, closed ones too.
    """
    return _spent_from(filed_on, _set_aside_in(
        paycheck_id, basis.set_aside,
        user_id=basis.user_id, scenario_id=basis.scenario_id,
    ))


def comes_out_of_set_aside(row: Transaction, basis: AmountBasis) -> bool:
    """Return whether *row* is a one-time expense that comes out of money set aside for them.

    What it comes to is then in the
    :attr:`~app.services.planned_and_spent.PlannedAndSpent.taken` of the row it comes out
    of, so a page that measures that row does not measure it a second time (step#6129).

    Args:
        row: Any plan row, its account loaded.
        basis: The read pass's :class:`AmountBasis`, which keeps what it has read.
    """
    return _comes_out(row, basis.set_aside)


def _resolve_transfer_amount(xfer, basis: AmountBasis) -> Decimal:
    """Return what a parent TRANSFER's amount is, by the rule that owns it.

    ``budget.transfers.amount`` is the second column ruling R-FI's CHECK covers,
    so its rules belong here beside the transaction's rather than in a module of
    their own.  Three of the four can apply: a transfer owns its figure, its
    definition's series states it as of the transfer's own due date, or -- since
    plan step X-au-f-2 -- it is a LOAN PAYMENT and the loan says what it costs.
    Which of the three is :func:`transfer_amount_rule`, asking the
    ``amount_source_id`` column and then the definition, never an inference from
    ``is_override``, from having left Projected, or from carrying a template
    (plan step X-au-c2, finding **N-262**).  An AD-HOC transfer is structurally
    in the first state: ``ck_transfers_adhoc_owns_amount`` refuses a declaration
    on one, because nobody generated it and no definition states its price.

    **A LOAN PAYMENT'S CASH IS ANSWERED HERE, AND THAT IS RULING R-BAL10**
    (plan step X-au-f-2, closing finding **N-263**).  This function took no
    basis and had no loan arm: a derive-mode payment's parent reached the series
    arm and was REFUSED by ``template_amount_service.owns_its_amount``, which
    was correct while the parent still stored a figure and unpriceable the
    moment the cutover emptied that column (``X-au-f-3``, absorbed into
    ``X-au-f-2``).  The occurrence is ONE economic
    event, held as three rows until plan step ``balance:X-bi-6-4d-2`` deleted
    its two shadows (ruling **R-BAL166**) and as one since; the two legs are
    its PROJECTION, so the value's home is the parent and each leg is priced
    as it, through :func:`_resolve_amount` (**ruling#1983**).

    **The OWN arm is asked FIRST, and on a loan payment that is the whole of
    R-JM.**  A transfer carrying a figure owns it whatever its template says, so
    an owner who typed ``$1,325.00`` on a derive-mode payment gets
    ``$1,325.00`` at the parent and at both legs -- the contract does not
    overrule them and the standing extra is not added on top of what they
    typed, because the figure they typed IS the cash that leaves the bank
    (**R-IO**, **R-IW**).  Before this step the legs answered the CONTRACT
    while the parent answered the owner, which is the ``$174.10`` divergence
    R-JM was ruled to make unrepresentable.

    **It takes the read pass's basis and states NO scenario pin, which is where
    it differs from its transaction twin.**  That twin refuses a foreign basis
    because rule 2 resolves against ``basis.salary``, an owner-and-scenario
    derivation, so a foreign basis answers a different figure with nothing to
    say so.  A loan's terms are neither owner-scoped nor scenario-scoped, and
    its last installment alone reads the record in the basis's scenario
    (:func:`._loan_pricing.derive_cash`), and every owner has one scenario today.
    **The card's rule is scenario-scoped whole**, so the check is on that arm
    (:func:`~._rule_answers._card_payment_answer`): a card's balance is folded
    over one scenario's rows.

    **Private since step#4093** (ruling#4123): it is reached only
    through :func:`_resolve_amount`, so a caller prices a transfer as a leg
    of it in a SET (:func:`amounts_by_key`), whose load runs first.

    Args:
        xfer: The :class:`~app.models.transfer.Transfer` to price.
        basis: The read pass's :class:`AmountBasis` (:func:`amount_basis`).
            Only rule 4's DERIVE arm and the card's rule read it, so a transfer
            that owns its figure or reads a series is answered off the row
            already loaded.

    Returns:
        The transfer's amount as a ``Decimal``.

    Raises:
        AmountUnresolvable: When the transfer declares a relation that cannot
            price a transfer, when it is priced by its definition and that
            definition states no price for its due date, when it is a
            derive-mode loan payment whose loan will not resolve, or when it is
            a card's worked-out payment and *basis* holds no read pass or
            prices another scenario.
    """
    return _TRANSFER_RULE_ANSWERS[transfer_amount_rule(xfer)](xfer, basis)
