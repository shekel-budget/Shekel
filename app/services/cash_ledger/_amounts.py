"""
Shekel Budget App -- Cash ledger: what of each plan is to come, and what each comes to in all.

**Two questions about a plan beside what its amount IS** (:mod:`._amount_source`).  Each is asked
of a set, loads what it reads first, and neither sums nor folds what it answers:

* :func:`remaining_by_key`: what is still to come of it (step#6239), which is what the forecast
  moves by, what a page says is still due and what marking it paid records.  A bill of ``$120.00``
  with ``$70.00`` paid has ``$50.00`` to come; one that is closed has nothing.
* :func:`whole_amounts_by_key`: what it comes to in all, what was recorded and what is to come.

What money that MOVED is worth is neither: it is the money's own
(:func:`app.services.money_moved.movement_cash_leg`), counted on the day it moved and in the
account it moved through.  A reader whose items have all settled asks
:func:`app.services.row_valuation.settled_contribution`, which needs no basis; that module's
docstring says why it stands below this package.

**Each is a question about a PARENT** (**ruling#1983**): a plan row is its own, and a side of a
transfer is worth what its transfer is
(:func:`~app.services.transfer_legs.parent_of`), so both sides read one figure.

**The rule each applies to one plan is next door** (:func:`._amount_source._remaining`,
:func:`._amount_source._whole_amount`), because what is left of an envelope is part of the amount
of the one it carries into, and what is left of the money set aside for one-time expenses depends
on what each of those comes to: one recursion, so one module.  The subtraction itself is
:class:`app.services.planned_and_spent.PlannedAndSpent`'s, which the pages read too.

:class:`ReconciledThrough` answers whether a modelled movement is inside a declared balance.

Services-boundary discipline (``CLAUDE.md`` Architecture / B6-01): plain data
in, ``Decimal`` out; no Flask import, no writes.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.transfer_legs import PlanItem

from ._amount_source import AmountBasis, _remaining, _whole_amount
from ._input_graph import PROJECTION, SETTLEMENT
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


def remaining_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal]":
    """Return ``{cell_key(item): what of its parent is still to come}`` for *items*.

    **The one rule for a bill, a deposit and an envelope** (step#6239,
    :func:`~._amount_source._remaining`): what each was planned at less what was recorded for it,
    never below zero, and nothing once it is closed.  It is what the forecast moves each by
    (:func:`~._flows.planned_deltas`), so a page and the balance beside it cannot say two things.

    **It TAKES the basis rather than building one** (plan step X-au-c2b), and it loads what it
    prices before it prices (step#4093, ruling#4121), over
    :data:`~._input_graph.PROJECTION`: a paycheck is priced off the owner's whole calendar once a
    read pass (finding **N-228**), and a set costs the statements one row does.

    Every key in *items* appears in the result, so a caller indexes it with ``[]`` and an item it
    forgot to price raises a ``KeyError`` where it is read.

    Args:
        items: The rows and transfer legs, loaded in whatever shape the caller's own reads needed.
            They may span accounts, but every one must belong to *basis*'s owner and scenario.
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        ``{cell_key: Decimal}`` covering every item; a row's key is its id.  Each is a magnitude,
        and the item's ``is_income`` says which way it moves the account.

    Raises:
        AmountUnresolvable: From the resolver, for the first parent in item order whose rule
            cannot answer; the set is refused whole.  A refusal is never a fallback.
        UnsupportedStateError: From the resolver, for a salary-linked row whose profile is in a
            state the tax law does not list (plan step salary:X-at-3).
    """
    return _first_refusal_raised(_priced_each(items, basis, PROJECTION, _remaining))


def remaining_by_key_or_none(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal | None]":
    """Return :func:`remaining_by_key`'s map, ``None`` for an item it cannot price.

    **Its per-item form** (ruling#4557): one load for the whole set, and a refused item answers
    ``None`` alone.  For the settle composition's per-item form
    (``transaction_service.settle_amounts_by_key_or_none``), through which the statement
    matcher prices what it offers and counts what it cannot (finding **N-302**).  ``None`` is
    never a figure: the caller says what an unpriced item means.

    Args:
        items: As :func:`remaining_by_key` takes them.
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        ``{cell_key: Decimal | None}`` covering every item.

    Raises:
        UnsupportedStateError: As :func:`remaining_by_key` raises it: no caller answers it
            per item.
    """
    return _refusals_as_none(_priced_each(items, basis, PROJECTION, _remaining))


def whole_amounts_by_key(
    items: Iterable[PlanItem], basis: AmountBasis,
) -> "dict[int | tuple[int, int], Decimal]":
    """Return ``{cell_key(item): what the item comes to in all}`` for *items*.

    What a screen LISTING an item shows beside its name, whichever accounts its money is on:
    everything recorded for it plus what is still to come of it
    (:func:`~._amount_source._whole_amount`), so ``$100.00`` budgeted with ``$130.00`` bought is
    ``$130.00`` (ruling#4938).  How much of it moved on ONE account is the balance seam's question
    (``balance_at.cash_moved_by_item``), and the two are one figure for an item whose money is all
    on that account.

    Args:
        items: The rows and transfer legs, as :func:`remaining_by_key` takes
            them.  Each row's purchases and item are loaded with what prices it
            (:data:`~._input_graph.SETTLEMENT`).
        basis: The read pass's :class:`~._amount_source.AmountBasis`.

    Returns:
        ``{cell_key: Decimal}`` covering every item, each a magnitude in the
        ordinary case and negative for an envelope its refunds carried below
        zero (ruling **bank_import:R-II**).

    Raises:
        AmountUnresolvable: From the resolver, for the first parent in item
            order whose rule cannot answer; the set is refused whole.
        UnsupportedStateError: From the resolver, as
            :func:`remaining_by_key` raises it.
    """
    return _first_refusal_raised(
        _priced_each(items, basis, SETTLEMENT, _whole_amount),
    )
