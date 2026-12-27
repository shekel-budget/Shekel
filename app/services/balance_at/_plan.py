"""Balance-at-T seam -- BUILDING a loan's forward plan: records, not schedule rows.

Plan step **C6a** (``docs/audits/balance_architecture/README.md``).  A loan's
future balance is a fold over what it will be CHARGED and what it will PAY;
this module builds that model (:class:`LoanForwardPlan`) and :mod:`._plan_fold`
folds it.

**The two halves are separate values, and plan step R16-a is why.**  A loan
charges interest because time passed and impounds escrow because a month began;
a payment moves cash on whatever date its recurring definition names.  While the
charge rode ON the payment record, the payment COUNT was the clock -- measured on
a production clone, 30 payments of ``$531.94`` fourteen days apart charged the
same ``$1,096.34`` as 30 a month apart, split for split, so a loan paid twice as
fast modelled the identical interest.  :class:`AccrualCharge` is the time half
and :class:`PlannedPayment` the cash half, and neither can be derived from the
other.

The PAYMENTS come in two tiers:

* **PLANNED** -- the loan's PROJECTED transfers, each as the leg of its parent
  row INTO the loan (:func:`app.services.loan_loaders.projected_income_legs`;
  plan step **balance:X-bi-6a**, ruling **R-BAL13** -- a projected payment is
  derived from its parent transfer, not read off a shadow row), each at what
  the amount model prices the PARENT at
  (:func:`app.services.cash_ledger.amounts_by_key`, the SAME cash the
  checking side shows leaving).  A record is the evidence a payment will
  happen; where the record's due date has already passed but it has not
  settled, it is clamped forward to ``as_of + 1d`` -- "a plan cannot have
  already happened" (ruling D1).  **A payment settled after the read's day is
  PLANNED too** (plan step recurrence:R16-f, finding **REC-529**): to a read
  on that day it has not happened, so it is planned on the same two dates at
  the cash it moved (:func:`_planned_from_record`).  So every payment of the
  loan is a fact of the read or in this tier, whatever its row says today,
  save one the latest stated balance already covers (ruling **R-R72**).
* **ESTIMATED** -- **what a generate pass over the owner's whole schedule
  would write, priced as those rows would be priced** (plan step **R16-b-2**).
  EVERY active recurring transfer into the loan is walked on its OWN cadence
  under its AUTHORED closing (:func:`._plan_definitions.estimated_from_definitions`); each
  occurrence the schedule can place that NO ROW IN ANY STATE answers is dated
  as generation would date its row and priced through the amount model's own
  arm (:func:`app.services.cash_ledger.definition_cash_by_row`).  A loan with no
  definition at all is planned as its CONTRACT line (**ruling#3982**):
  every installment the contract still bills after the record's last event
  that no planned record covers, at its level P&I and escrow, and the term's
  last, which closes the loan on whatever is left of it
  (:func:`_estimated_from_contract`, over the contract's own
  cash source, :func:`~app.services.loan_ledger.contract_projections`), so
  its plan and its contract line are one projection and close at maturity.

**Why every definition, and why on its own cadence** (rulings **R-R35**,
**R-R36**, **R-R37**, **R-R65**; findings **D47**, **D48**).  Until R16-b-2
this tier synthesized one slot per CONTRACTUAL month and priced every slot
from ONE definition picked by lowest id, so it modelled the contract's rhythm
carrying one definition's price: re-authoring the Van's payment to every
paycheck left the estimate byte-identical at 12 installments a year against
the rule's 26.07, and re-pointing a ``$500.00`` every-paycheck sweep at the
Mortgage priced every uncovered installment at ``$500.00`` against a
``$616.99`` escrow, read the payoff ``None`` and grew the balance to
``$1,059,869.99`` by 2053 -- where summing each definition's occurrences
answered ``2034-10-01``.  The other two tiers (the settled fold and the
PLANNED tier) already summed every transfer into the loan with no template
filter; this was the one outlier, and four tie-break remedies were refused
to delete the question rather than answer it (R-R35).

**Why the fold prices an occurrence NO ROW answers, past or future** (ruling
**R-R64**, finding **D46**).  Generation has been exhaustive over the
schedule since R17, so "no row at all" for an occurrence the schedule places
means "not generated yet" -- and a cancelled row still ANSWERS
its occurrence, as a month its owner deleted is none of the schedule's (the
owner un-planned it).  Before R-R64 an occurrence dated
before ``as_of`` that no row answered when a pass read the loan was priced by
neither tier (B-9's "the past is the ACTUAL fold's"), so the payoff read one
installment late and generation bounded by that payoff wrote one installment
past the loan's life: ``$1,200`` at 3% over three months, ``as_of``
2026-03-01, the 02-15 row wiped by the reset door -- 4 rows against 3.
**Bounded by the SCHEDULE**, which the ruling's first statement did not say
and which is what makes it correct on live data: an occurrence the owner's
pay calendar cannot place (before its first payday under ``CONTAINING_DATE``)
is neither generated nor estimated.  The Mortgage's rule starts 2019-01-01
against a schedule opening 2026-03-26; priced literally, its 87 pre-schedule
occurrences would pay ``$166,252.65`` the day after ``as_of``.

**Why the DEFINITION and not the contract** (plan step **R7d-a**).  This tier
priced every uncovered slot at the contract's P&I, whatever the loan's own
recurring payment said it would pay, so "what will this loan be paid in month
M" had two answers and which one the fold used depended on whether the row had
been WRITTEN yet.  R16-b-2 finished that argument: the estimate is now the
row's own pricing function over the columns the row would carry, so the two
answers are one by construction rather than by two arms agreeing.  Two
consequences of the contract-priced tier, both measured on a production clone
with a PLANTED underpayment -- the Van Loan's definition moved to ``$300.00``
against its ``$531.94`` contractual installment, rolled back after each
probe:

* the plan SWITCHED figures at the materialized horizon, projecting a payoff of
  ``2030-02-22`` with rows to 2028-07 and ``2030-04-22`` with rows to 2029-01 --
  the owner's figure inside the horizon and the servicer's past it;
* and the payoff moved with materialization.  ``regenerate_pay_periods`` deleted
  the rebuildable tail of pay periods (``budget.transfers.pay_period_id``
  CASCADEs) and repopulated it until task#5692, and the payoff read AT that moment was
  ``2029-02-22`` against ``2030-02-22`` before and after -- twelve months early,
  on the very figure the recurrence's closing bound is derived from.

One rule for both tiers closes both: the loan is modelled as paying what the
owner has told it to pay, resolved AS OF each installment, materialised or not.
**Unplanted, on the developer's own data, it moves ``$0.00``** -- 776 forward
figures byte-identical -- and the reason is worth stating, because it is a
precondition rather than a general result: both templates state exactly P&I plus
an escrow that is CONSTANT across the whole horizon, so ``stated price - escrow``
equals the contractual P&I at every installment.  A future-dated escrow version
would break that equality, and there is none to measure against.

**Why this replaces the schedule walk (finding B-9).**  The retired forward walk
(``account_projection.forward_balance_at_date``, deleted at step C6b) amortized
one contractual installment per month whether or not any payment was recorded, so
an overdue installment nobody paid still paid the loan down.  Here an installment
pays the loan down only where a payment RECORD stands behind it (PLANNED), where
the owner's definitions say the loan will be paid (ESTIMATED), or, for a loan
with no definition, where its contract bills it; an occurrence the
owner UN-PLANNED -- cancelled, or deleted -- pays nothing, and since R16-b-2
its month is CHARGED anyway (rulings **R-R37**, **R-R71**; finding **D53**), so
a delinquent balance grows in the projection rather than holding flat.  A
contract installment missed before the read is billed the day after it, as a
definition's missed occurrence is (**ruling#3983**, **ruling#4029**).  What
B-9 keeps is the narrower claim: the fold never invents a payment nothing
stands behind -- and never one the write door would refuse: an occurrence at or
before the loan's origination (ruling R-C, the door's
:func:`~app.services.loan_loaders.precedes_origination`) is dropped with every
other payment at or before the loan's latest assertion, of which the
origination is the first (:func:`loan_plan`, ruling **R-R72**), because
generation cannot write it and the fold would erase it if it could.

**The CHARGE calendar is the contract's, and it is not built here** (plan
step **R16-b-2**, rulings **R-R68** and **R-R71**, findings **D53** and
**D54**; since plan step **recurrence:R16-c-2**, rulings **R-R72**, **R-R89**
and **R-R100**).  A loan is charged on EVERY contractual installment from
origination, whether or not a payment lands in it, in the settled walk and the
forward plan alike: the plan carries the loan's contract terms
(:attr:`LoanForwardPlan.calendar`) and the leaf charges the whole timeline
through its last event (:func:`~app.services.loan_ledger.with_contract_charges`),
so no month can be charged by two calendars (D54's double charge) or by none
(D53's past half: a skipped month the posted ledger never charged).  Until
R16-c-2 this module built a second calendar -- the installments after the
loan's latest assertion, minus the ``(year, month)`` slots the settled walk had
charged -- and that set of slots was the partition the step deleted.  Deriving
the calendar from the payments was exact only while every month held one: a
quarterly definition would have charged 40 months where the contract owes 120.
**The loan's latest assertion bounds the PAYMENTS** (ruling **R-R72**): a
planned row or an estimated occurrence whose installment is due at or before it
is not folded, because the settled walk will not fold it either once it
settles -- it walks the payment and then resets at the anchor
(:func:`~app.services.loan_ledger.replay_loan_events`), so its cash never
reaches the post-assertion balance; an adversarial review of R16-b-2 measured
the plan folding projected rows a true-up had already subsumed, money that
vanished the day they settled.  The same assertion clears every charge
standing before it (R-R72 part (2); the loan's first balance, when that
balance is a tracking start, charges the installment it lands in again, on
its own figure, when that installment's own payment walks after it and no
Record balance shares its day, ruling **R-R118**), which is what lets the
calendar run from origination: a loan configured mid-life has its
pre-tracking months charged and cleared by the balance stated at setup,
which plan step ``R20`` records as
the assertion it is (a ``tracking_start``, finding **REC-519**).  A loan
configured before R20 without one reads as unpaid since origination -- which
is what its records say, and not a bound this module guesses around.

**Why in the seam, not the ``loan_ledger`` leaf.**  The plan composes the loan's
projected records, its live D3 cash, and its definitions' occurrences -- all
above the pure leaf -- so it is a SEAM responsibility, exactly as
:func:`app.services.balance_at.positions` composes the past fold with the forward
projection.  What :mod:`._plan_fold` does NOT own is the arithmetic: since plan
step X-au-g-2c-3b-2 it maps this model onto
:func:`app.services.loan_ledger.replay_loan_events`, the ONE replay the settled
walk runs, so a PLANNED / ESTIMATED payment is charged and allocated
byte-identically to an ACTUAL settled one.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services import loan_loaders
from app.services.loan_ledger import (
    LoanCalendar,
    LoanCashEvent,
    LoanEventStream,
    contract_projections,
)
from app.services.cash_ledger import AmountBasis, amounts_by_key
from app.services.installment_calendar import (
    final_installment_date,
    installment_of,
)
from app.services.loan_loaders import loan_payment_due_date
from app.services.rate_period_engine import due_after_anchor
from app.services.transfer_legs import TransferLeg, cell_key
from app.utils.dates import add_months
from app.utils.plan_landing import landing_day

from ._memoize import _memoize_once, require_scenario
from ._plan_definitions import estimated_from_definitions
from ._plan_records import LoanForwardPlan, PlannedPayment
from ._resolution import resolved_loan

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext

# How far past the contract's last installment the DEFINITIONS' walk runs
# (finding N-16), in installments.  A loan whose recurring payment pays below
# its contract leaves a balance behind the contractual schedule, so its fold
# does not reach zero at the contract's last installment; walking the
# definitions' occurrences this far past it lets the loan clear a few months
# later -- a real (slightly-later) payoff instead of "no payoff".  The cap
# bounds a SEVERE underpayment (never clears within five years past contract)
# back to the ``None`` the fold reports for genuine non-amortization -- the
# drift that far past contract is what C7's payment-drift warning exists to
# surface.  A loan with NO definition has no such window: it is planned as its
# contract line, whose last installment closes it at maturity
# (**ruling#3982**), and until that ruling its contract-priced estimate carried
# this many level payments past the term instead.
_PAYOFF_EXTENSION_MONTHS = 60


@dataclass(frozen=True)
class _ForwardInputs:
    """The resolved, record-free context a forward plan is built and folded from.

    Bundles the loan facts both tiers of :func:`loan_plan` read -- its contract
    terms (each installment's rate and P&I, its escrow, its due day) and the
    read pass's as-of clamp -- so the builders take one cohesive value instead
    of loose arguments, and the loan is resolved once.  The terms are the
    plan's own :class:`~app.services.loan_ledger.LoanCalendar` since plan step
    recurrence:R16-c-2 (ruling **R-R100**), the ONE value the leaf charges the
    timeline from, rather than three loose fields beside a copy of them.

    **It carried the loan's STANDING payment until plan step R16-b-2**, the one
    definition ``active_recurring_transfer_template`` picks by lowest id, which
    priced every ESTIMATED installment.  The tier sums EVERY definition now
    (:func:`._plan_definitions.estimated_from_definitions`) and prices each occurrence through
    the amount model's own arm, so no definition rides here: the PLANNED tier
    prices its rows through the amount model and the ESTIMATED tier prices its
    occurrences through the same arms, and a standing extra lands in each
    exactly once because both read it off the definition's settings row.

    Attributes:
        calendar: The loan's contract terms -- its rate periods
            (:func:`app.services.loan_ledger.resolve_periods`), its escrow
            lines with their full version history, and its contractual due day
            (the due-date fallback) -- as the plan carries them.
        as_of: The read pass's as-of; the clamp floor is ``as_of + 1d``
            (:func:`app.utils.plan_landing.landing_day`) and the past/future boundary is
            ``as_of`` itself.
    """

    calendar: LoanCalendar
    as_of: date


def _planned_from_legs(
    legs: list[TransferLeg],
    basis: AmountBasis,
    fwd: _ForwardInputs,
) -> list[PlannedPayment]:
    """Build the PLANNED tier: one record per projected transfer into the loan.

    Each still-projected transfer into the loan -- as the
    :class:`~app.services.transfer_legs.TransferLeg` of its parent row
    (plan step **balance:X-bi-6a**, ruling **R-BAL13**) -- becomes a
    :class:`PlannedPayment` at what a SCREEN would show for it, which is what
    the amount model prices the parent at
    (:func:`~app.services.cash_ledger.amounts_by_key`, keyed by the leg and
    valued by its parent).  It was
    ``_planned_from_shadows`` until that step, taking the projected shadow rows
    and a map priced over their ids; a shadow's answer was its parent's (rule
    5), so the figure is the same and the walk is one row shorter.

    **The legs are priced as ONE set** (step#4093,
    ruling#4123: pricing one parent is private to the amount model), and the
    door loads what pricing them reads before it prices, so the loan's
    loader states no pricing load: what this reads of a leg beside its price
    -- its due date and its parent's period -- is a column and the period
    :func:`~app.services.loan_loaders.projected_income_legs` loads to sort
    on.  It asked the one-row form of each leg's parent until then.

    **It read ``settled_contribution`` with the live map laid over it by hand
    until plan step X-au-g-2c-1**, and that was the SECOND unrouted reader of a
    projected loan-side shadow -- the same row class, the same accessor, the
    same refusal.  The first was
    ``loan_payment_service.get_payment_history``; routing only that one would
    have left this to 500 the moment the cutover emptied the column, on
    ``/savings`` and every surface that folds a loan's forward plan.  An
    adversarial review found it by censusing the accessor's callers rather than
    trusting the finding's own count of them, which is the lesson: **"one
    unrouted reader" was itself an unmeasured claim.**

    The two-line merge it replaced -- a resolved figure with a live override on
    top -- was ``display_amounts_by_id``, extracted at X-au-c2b so one
    composition lived in one place rather than at two call sites (finding
    **N-224**'s shape).  Both cutovers have since deleted the override term
    itself, so that function collapsed onto ``amounts_by_key`` and the merge has
    no second half left to get wrong.

    **The cycle a much older draft blamed is DELETED and was never the
    reason.**  It read: asking the resolver here would ask the loan to price
    the rows its own price is derived from, because pricing routed
    ``resolve_transaction_amount`` -> ``LoanPricing.derive_cash`` ->
    ``_resolve_loan_basis`` -> ``load_loan_context`` ->
    ``get_payment_history``.  Pricing reads the loan's TERMS and nothing else
    -- the pass's :class:`~app.services.loan_ledger.LoanCalendar` since plan
    step recurrence:R25 deleted ``_resolve_loan_basis`` -- so it loads no
    payment history at all.

    **Finding N-266 (a) is CLOSED at plan step X-au-g-2c-1, and its DIAGNOSIS
    was wrong twice before its remedy was right.**  It first recorded an
    irreducible CYCLE: the rule that priced a loan payment routed back through
    the payment feed.  Plan step X-au-g-1 deleted that path, leaving the
    conclusion standing on something smaller -- ``get_payment_history`` priced
    each row through
    :func:`~app.services.row_valuation.settled_contribution`, which refused a row
    whose plan was derived (since plan step X-bx it refuses any row that has not
    settled, whatever prices it) -- and the row was restated as **"ONE unrouted
    reader"**.  That count was itself unmeasured, and an adversarial review of
    X-au-g-2c-1 censused the accessor: there were **TWO**, and the second is
    this function.  Both are routed now, so the loan-side INCOME leg is
    declarable; had only the named one moved, the cutover would have 500'd
    every surface that folds a loan's forward plan.

    **The other six callers of that accessor really were settled-only** at
    that step, which is what made "two" a census rather than a second guess (a
    seventh, ``cash_ledger.settled_cash_leg``, is deleted at plan step
    ``balance:X-bi-4a``): ``loan_ledger._events.loan_event_stream``
    (``._split.split_one_payment`` until plan step X-au-g-2c-3b-2),
    ``loan_posting_service._sync`` (deleted at task#3133) and
    ``._display`` (``loan_walk_reads`` since that task),
    ``savings_dashboard_service._metrics`` (until task#4940), and
    the spending report's ``_window`` and ``_breakdown`` (until step#6232) --
    each loading rows filtered to the settled statuses in SQL.

    **What has NOT changed is the DATA, and that is a fact about production
    rather than about the loan.**  ``ck_transactions_amount_ownership`` is a
    biconditional -- ``(amount_source_id IS NULL) = (estimated_amount IS NOT
    NULL)`` -- so a row states EITHER what prices it or its own figure, never
    both.  Every loan-payment shadow is still on the second side of it:
    re-measured against production 2026-09-01 (stamp ``a4c6f1d92b73``), all 58
    shadows and all 175 transfers carry ``amount_source_id IS NULL``, so the
    resolver classifies them ``AmountRule.OWN`` and answers from the very
    column the old fallback read.  **This routing therefore moves ``$0.00``**;
    what it removes is the interval in which stamping that column would have
    broken this surface.

    **Until then a projected row's figure is a stored copy of its definition's
    price and nothing keeps the two equal** (finding **N-401**, owned by
    ``X-au-f``).  They are equal today -- all 48
    projected loan shadows match their definition to the cent on the same clone
    -- but an edit to a generator-written row moves the derived payoff with no
    signal: halving the Van Loan's 24 future rows while the definition sat at
    ``$531.94`` moved it ``2029-02-22`` -> ``2030-04-22``.

    **Reading the DEFINITION here instead is not the remedy, and it is a money
    defect in its own right.**  It was built and reverted: an ad-hoc
    ``$2,100.00`` payment into a loan whose contractual installment is
    ``$2,035.15`` was repriced to ``$2,035.15``, discarding ``$64.85`` of
    principal the owner is actually paying
    (``test_loan_plan_assembly.test_a_projected_record_makes_its_slot_planned_not_estimated``
    is what caught it), and the underpayment direction is worse -- a ``$500.00``
    payment would project as ``$2,035.15`` and claim a payoff the owner never
    reaches.  BOTH directions of this column are wrong, which is the whole
    argument for the cutover: ``estimated_amount`` carries two facts, the plan's
    price and what the OWNER said, and no reading rule can tell them apart.
    ``amount_source_id`` is what distinguishes them.  **Stamping it used to
    FORCE this call site to move, and that is why it moved FIRST**: the old
    fallback raised on a NULL column, so the cutover that empties it would have
    taken this surface down in the interval before the move.  Routing ahead of
    the stamp is byte-identical -- every one of these rows carries
    ``amount_source_id IS NULL`` today, so the resolver dispatches to
    ``AmountRule.OWN`` and answers from the same column -- which is what makes
    it safe to do early rather than late.

    **It resolves NO rate and NO escrow since plan step R16-a**: those belong to
    the period, not to the payment, and the leaf's calendar resolves them on
    the installment's own date
    (:func:`~app.services.loan_ledger.with_contract_charges`, plan step
    recurrence:R16-c-2), which for a record due on the contractual day IS this
    record's due date, so ruling D5's contract time is unchanged.  What this
    builds is cash and its two dates.

    Args:
        legs: The loan's projected payments as legs of their parents
            (:func:`app.services.loan_loaders.projected_income_legs`).
        basis: The pass's own :class:`~app.services.cash_ledger.AmountBasis`,
            which a derive-mode loan payment's parent prices through.
        fwd: The resolved :class:`_ForwardInputs`.

    Returns:
        One :class:`PlannedPayment` per projected leg (``is_estimated=False``).
    """
    # ONE producer, no fallback.  The ``is None`` dance this replaced existed
    # because a live cash of ``Decimal("0")`` is a real answer (a waived
    # payment) and truthiness would have priced the shadow off the column the
    # loan superseded.  There is no column left to fall back to and no
    # override left to choose between: the parent's priced amount is the
    # leg's only answer.
    cash = amounts_by_key(legs, basis)
    planned: list[PlannedPayment] = []
    for leg in legs:
        due = loan_payment_due_date(leg, fwd.calendar.payment_day)
        planned.append(PlannedPayment(
            due_date=due,
            effective_date=landing_day(due, fwd.as_of),
            cash=cash[cell_key(leg)],
            is_estimated=False,
        ))
    return planned


def _planned_from_record(
    unseen: Sequence[LoanCashEvent], as_of: date,
) -> list[PlannedPayment]:
    """Build the PLANNED tier's other half: the payments settled after the read's day.

    Finding **REC-529**.  A read pinned to an earlier day than a payment's
    visible day has not seen it settle, so to that read it is a payment still
    to come, as its row was on that day: dated at its installment, counted
    from its due date or the day after the read, whichever is later (ruling
    D1).  Its cash is the figure it moved, which its event carries; what the
    plan priced it at before it settled is not stored, and the figure it moved
    is the one the loan's balance reaches.  Until plan step recurrence:R16-f
    the plan held the rows still Projected alone, so such a payment was in
    neither half of the loan's timeline.

    A read made today holds at most one kind of them: a ``$0.00`` close of an
    installment still ahead, which counts from that installment (ruling
    **R-BAL139**).  It is planned as a payment of nothing, so the installment
    is charged, unpaid, and its interest joins the debt on its day, as the
    walk books it once the day arrives; and for a loan planned as its
    contract line, the contract bills no payment beside it, save on the
    term's last installment, whose closing payment no planned one covers.

    Args:
        unseen: The loan's settled payments the read has not seen
            (:attr:`~app.services.loan_ledger.LoanRecordAsOf.unseen_payments`).
        as_of: The read pass's as-of.

    Returns:
        One :class:`PlannedPayment` per payment (``is_estimated=False``).
    """
    return [
        PlannedPayment(
            due_date=event.on_date,
            effective_date=landing_day(event.on_date, as_of),
            cash=event.cash,
            is_estimated=False,
        )
        for event in unseen
    ]


def _estimated_from_contract(
    facts: LoanEventStream,
    planned: list[PlannedPayment],
    fwd: _ForwardInputs,
) -> list[PlannedPayment]:
    """Build the ESTIMATED tier for a loan with NO definition: its contract line's installments.

    **ruling#3982**: a loan nothing recurring pays into is planned as its
    CONTRACT line.  Nothing else is known about how such a loan will be paid,
    so the plan's estimate is the contract's own cash source
    (:func:`~app.services.loan_ledger.contract_projections`): every
    installment from the first due after the record's last event through the
    term's last, each at ``round_money(period_pi + escrow)`` as its charge
    states them, the last a closing payment
    (:attr:`~app.services.loan_ledger.ClosingCash.WHAT_CLOSES_THE_LOAN`) the
    replay resolves to whatever closes the loan.  Each counts from ``max(due,
    as_of + 1d)``, so an installment missed before the read is billed the day
    after it and splits as if paid on its due date (**ruling#3983**,
    **ruling#4029**).  With no planned record, the plan's timeline IS the
    contract line (``loan_ledger.contract_line``): one projection, closing at
    maturity with the balloon.

    Made-up figures (ruling#3982's): $12,000.00 at 6% over 12 months from
    Jan 1, 2026, paid $500.00 short in February.  Every later installment
    bills the level $1,032.80, and the $500.00 left behind grows by each
    month's interest, so Jan 1, 2027 closes the loan with $1,560.98 where the
    level $1,032.80 would leave it owing.  Until the ruling the plan billed the
    from-origination schedule's last row ($1,032.78) there and carried sixty
    more level payments past the term, which cleared it on Feb 1, 2027.

    **An installment a PLANNED record covers is not billed** -- one with a
    record due inside its interval, from its own due date up to the next
    installment's (:func:`~app.services.installment_calendar.installment_of`;
    ruling **R-R89**, "B: contract interval"; finding **D55**), the interval a
    payment's charge is read from and, since ruling **R-R104**, its cash is
    priced on.  The record's own cash pays that installment, and billing the
    contract's beside it would pay it twice.  A payment the pass has SEEN
    settle needs no such test: the contract bills nothing at or before the
    record's last event, and every such payment is at or before it
    (ruling#3382's start), so a month skipped behind a later settled payment is a
    recorded month that payment clears.  One settled after the pass's day is
    a planned record, and covers its installment as one.

    **The closing payment is never covered** (ruling#3982, "paid off on
    the contract's date with the balloon").  Its cash is what is LEFT of the
    loan rather than the installment's bill, so a payment planned on the
    term's last installment is not paid twice beside it: the planned one is
    listed first and pays first (:func:`loan_plan`), the closing one pays the
    rest, and it is not walked at all when nothing is left (the replay stops
    at a loan that owes nothing, finding **REC-539**).  Made-up figures:
    $1,023.10 closes a loan on Jul 1, and $500.00 planned that day leaves the
    closing payment $523.10.  A payment planned for a later day than that
    installment meets a loan already closed.  *Until task#4953 the
    planned record replaced the closing payment, and what it left owing the
    plan never paid: that loan read as having no payoff.*

    Args:
        facts: The pass's recorded stream for the loan
            (:attr:`~app.services.loan_ledger.LoanLedgerWalk.stream` of its
            memoized walk), charged on ``fwd.calendar``; its latest recorded
            fact is where the contract's remaining installments begin.
        planned: The PLANNED tier's records (:func:`_planned_from_legs` and
            :func:`_planned_from_record`).
        fwd: The resolved :class:`_ForwardInputs` -- its calendar states the
            installments, their charges and the term, and its ``as_of`` is the
            day before which no installment counts.

    Returns:
        One :class:`PlannedPayment` per installment the contract still bills
        that no planned record covers, and the term's last whatever covers it
        (``is_estimated=True``), in installment order; empty for a record
        already past the term.
    """
    calendar = fwd.calendar
    covered = {
        installment_of(
            calendar.origination_date, calendar.payment_day, payment.due_date,
        )
        for payment in planned
    }
    return [
        PlannedPayment(
            due_date=event.on_date,
            effective_date=event.visible_on,
            cash=event.cash,
            is_estimated=True,
        )
        for event in contract_projections(facts, calendar, fwd.as_of)
        if event.closes or event.on_date not in covered
    ]


def _window_end(calendar: LoanCalendar) -> date:
    """Return the installment :data:`_PAYOFF_EXTENSION_MONTHS` past the contract's last.

    Where the definitions' walk ends for a loan the read has not outlived
    (finding N-16: an underpaying loan clears late, and a walk that stopped at
    the contract would read as no payoff): installment number ``term_months
    + _PAYOFF_EXTENSION_MONTHS`` of the loan's own rule, landed by the one
    producer of an installment's date by its number
    (:func:`~app.services.installment_calendar.final_installment_date`, whose
    ``term_months``-th installment is the contract's last).  It was the last
    of sixty dates listed past the from-origination schedule's last row
    (``_extension_dates``) until plan step recurrence:R16-f deleted that
    schedule (**ruling#4107**); counting installments rather than
    stepping a date keeps the meant day, so a contract ending on a clamped
    February 28th for a loan due on the 31st ends its window on the 31st, or
    on the 29th of a leap February.

    Made-up figures: a 13-month note from Jan 31, 2026, due the 31st, ends on
    Feb 28, 2027, and its window on Feb 29, 2032, installment 73.

    Args:
        calendar: The loan's contract terms -- its origination, due day and
            term.

    Returns:
        The window's last installment date.
    """
    return final_installment_date(
        calendar.origination_date, calendar.payment_day,
        calendar.term_months + _PAYOFF_EXTENSION_MONTHS,
    )


def loan_plan(account: Account, ctx: BalanceContext) -> LoanForwardPlan:
    """Return *account*'s forward model -- what it will PAY, and the terms it is charged on.

    The unified forward record stream a loan's projected balance folds (see the
    module docstring): every projected transfer into the loan at its resolved cash
    and every payment settled after the read's day at the cash it moved,
    plus what every definition paying into the loan would generate that no row
    answers yet, out to payoff and its window past the contract -- or, for a
    loan with no definition, every installment its contract still bills that
    no planned payment covers, and the term's last closing whatever is left
    (**ruling#3982**) -- LESS
    every payment due at or before the loan's latest balance assertion (the
    assertion subsumes it, ruling R-R72); and, beside them, the loan's contract
    terms (:class:`~app.services.loan_ledger.LoanCalendar`), from which the
    leaf charges the whole timeline (ruling **R-R100**).  The value carries NO
    balance and no charge; the seam appends its payments to the loan's recorded
    stream as the projection and replays the whole timeline once
    (:func:`._loan_stream.loan_timeline`, plan step recurrence:R16-c-1).

    Args:
        account: The amortizing loan account (the caller owns the ownership
            check).
        ctx: The read pass's :class:`~app.services.balance_at.BalanceContext`
            -- its scenario scopes the projected transfers and the resolution, its
            calendar places the definitions' occurrences, and its ``as_of`` is
            the clamp floor and the past/future boundary.

    Returns:
        The loan's :class:`LoanForwardPlan` -- its payments ascending by
        ``(effective_date, due_date)``.  No payment and no calendar when
        *account* is not a configured loan (no
        :class:`~app.models.loan_params.LoanParams`).

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is None.  A ``ValueError``
            subclass; ONE application-level handler answers it (plan step
            X-v2, ruling R-BW), so no caller pre-checks.
        AmountUnresolvable: When a definition states no price for an
            occurrence it names (see :func:`._plan_definitions.estimated_from_definitions`).
    """
    require_scenario(ctx)
    resolved = resolved_loan(account, ctx)
    if resolved is None:
        return LoanForwardPlan(payments=[], calendar=None)
    # What the pass's recorded stream already accounts for, read off the
    # pass's OWN record (the stream its walk replays and this plan is appended
    # to, parted once at its load, ruling R-R91) rather than derived again
    # from the rows: its settled payments, its latest balance assertion, and
    # the contract terms it was charged on.  The payments settled after the
    # pass's day are the same record's other half, and this plan's (finding
    # REC-529).  The terms are the RECORD's, not built here a second
    # time (plan step recurrence:R16-c-2, rule 14): the plan carries the one
    # calendar the facts were charged on (ruling R-R100), so the timeline the
    # seam composes charges both on one object.  The opening is always in
    # that stream, so a loan not yet originated answers its origination date
    # with no default spelled here.
    record = ctx.loan_record(account)
    facts = record.seen
    calendar = facts.calendar
    fwd = _ForwardInputs(calendar=calendar, as_of=ctx.as_of)

    # The pass's OWN loan derivation, not a second one built here: this line
    # called ``live_loan_transfer_amounts`` directly while the cash fold built a
    # basis that called it again, so one request resolved the same loan twice
    # (finding **N-268**'s shape).  Plan step X-au-c2b made the derivation a
    # read-pass value, so both readers ask the same one.
    planned = _planned_from_legs(
        loan_loaders.projected_income_legs(account.id, ctx.scenario_id),
        ctx.amounts(),
        fwd,
    ) + _planned_from_record(record.unseen_payments, ctx.as_of)

    last_anchor = max(reset.on_date for reset in facts.resets)
    estimated: list[PlannedPayment] = []
    if resolved.definitions or resolved.left:
        # The walk's window: past the contract's last installment, or the
        # same span past the READ when the loan has outlived it -- a matured
        # loan still owing, with a live definition, is paid by that
        # definition's occurrences beyond the contract's window (an
        # adversarial review of R16-b-2 found the window ending in 2025 for a
        # loan read in 2026, so the plan held only the saved horizon's rows
        # and the payoff read ``None`` where the definition cleared it).
        estimated = estimated_from_definitions(
            account, resolved, ctx, fwd.as_of,
            through=max(
                _window_end(calendar),
                add_months(fwd.as_of, _PAYOFF_EXTENSION_MONTHS),
            ),
        )
    if not resolved.definitions:
        # Nothing recurring pays it from here on: the plan is the contract line
        # (ruling#3982), less what a planned payment pays and what a definition
        # that has left the loan still does.  Listed AFTER both, whose sort
        # below is stable, so one planned on the
        # term's last installment pays before the closing payment sweeps up.
        estimated += _estimated_from_contract(facts, planned + estimated, fwd)

    # An installment due at or before the loan's latest assertion is INSIDE
    # that assertion, planned or estimated (ruling R-R72): the settled walk
    # resets at the anchor after walking the day's payments, so a row due
    # before it contributes nothing to the post-assertion balance once it
    # settles -- and a plan that folded it would move by its whole cash the
    # day it did.  The same assertion clears every charge standing before it
    # in the replay (R-R72 part (2)), save the loan's first tracking start's
    # re-charge of the installment it lands in (ruling R-R118; the replay
    # states when it applies).
    payments = sorted(
        (
            payment for payment in planned + estimated
            if due_after_anchor(last_anchor, payment.due_date)
        ),
        key=lambda payment: (payment.effective_date, payment.due_date),
    )
    return LoanForwardPlan(payments=payments, calendar=calendar)


def memoized_plan(account: Account, ctx: BalanceContext) -> LoanForwardPlan:
    """Return *account*'s forward plan for this read pass, built at most once.

    The seam's ONE funnel for the plan: it fills the read pass's per-loan plan
    cache (:attr:`~app.services.balance_at.BalanceContext.plans`) from
    :func:`loan_plan` through the shared store-once primitive
    (``_memoize._memoize_once``), so a build happens at most once per account per
    pass and every later read replays it.  Every seam reader that folds a loan's
    future -- the balance (:func:`~app.services.balance_at.positions`), the derived
    payoff, the required-extra search, the projected interest, the equity chart's
    axis -- goes through here, so one ``/savings`` or property render builds a
    loan's plan exactly once.

    **The context receives no builder (plan step D-ctx-b).**  The earlier design
    INJECTED the builder into a context method; this funnel fills a PUBLIC
    pass-through cache instead -- the seam owns the derivation, the context owns the
    storage -- so there is no builder argument a caller could get wrong (the Section
    8 lesson the injection conceded).  *It also read that the context could not
    import this module back without closing an import cycle (finding N-25), which
    held until task#4520 reversed the seam's import arrow.*

    Args:
        account: The loan account to plan.  Must belong to ``ctx.user_id`` (the
            caller owns the ownership check).
        ctx: The read pass's
            :class:`~app.services.balance_at.BalanceContext`.

    Returns:
        The pass's memoized :class:`LoanForwardPlan` for this loan.

    Raises:
        BaselineMissingError: When ``ctx.scenario`` is None -- on EVERY call, not just the
            first.  A build that raises is never cached (the cache assigns only on
            a returned value), and ``ctx.scenario`` is frozen for the pass, so the
            guard cannot be worn down by retrying: there is no state in which a
            no-baseline context starts answering.  That is the property that makes
            the fail-loud trustworthy rather than first-call-only.
    """
    return _memoize_once(
        ctx, ctx.plans, account, lambda: loan_plan(account, ctx),
    )
