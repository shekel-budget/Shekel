"""Balance-at-T seam -- the CASH fold: a walk of facts sampled into a balance.

Plan steps **X-b** and **X-c1** (``docs/audits/balance_architecture/README.md``).
"A cash account is an event stream" (Section 3), and this module is the half that
turns that stream into money: the :mod:`app.services.cash_ledger` leaf owns the
WALK (the facts), this owns the FOLD (the balance).  The same split plan step
D-fold made on the loan side, for the same reason -- *a fold is a balance; a walk
is a fact* -- and the same placement: because the prefix-sum lives HERE, a
consumer legitimately holding a
:class:`~app.services.cash_ledger.CashLedgerWalk` (the worked-out ledger's
account corrections; the posting writer from plan step X-d until
task#3133) cannot reach a balance from a public leaf name.

**Four tiers, ONE :func:`~app.services.balance_at._fold.sample_cumulative`, no
branch.**  Every date is answered off a single running total
(:func:`~._cash_steps.running_steps`, then :meth:`AssembledCashFold.through`) assembled
from:

* the **SEED** -- the account's stored OPENING EQUITY: what it held before its
  records begin, read from ``budget.account_openings`` rather than backed out of
  its first assertion (plan step **X-f3c-2a**, ruling **R-GX**, which retires
  ruling R-I's back-projection).  See :mod:`._cash_steps`.
* the **ACTUAL** steps -- X-a's walk re-keyed by the day each event became
  visible (:meth:`app.services.cash_ledger.CashLedgerWalk.counted_from`, the ONE
  statement of that clock).
* the **PLANNED** steps -- the still-Projected rows, each landing at
  ``max(its attribution date, as_of + 1 day)`` (ruling R-G: "a plan cannot have
  already happened"), but for a bill on a card, which counts from its own date
  (ruling#2926).  The cash twin of the loan timeline's projections
  (:mod:`app.services.balance_at._loan_stream`).  See
  :mod:`._cash_plan`.  What a card counts from its own date is a line of its
  books, among the ACTUAL steps, and so are each redemption it makes by itself and
  the interest of each close, worked out and no row
  (:func:`~._cash_steps.card_lines`, task#6167 and step#1247); past the last saved
  paycheck the redemptions join the next tier.
* the **ESTIMATED** steps -- past the owner's last saved paycheck, where no
  row exists, what each recurring definition on the account would generate
  there, priced as its row would be and landing where its row would (plan
  step ``pay_calendar:C9``, ruling#3930 and ruling#3932).  Worked out as
  far as the reader samples (ruling#4036), so it is the one tier the
  assembly does not hold whole: see :mod:`._cash_estimate`.  A card's own
  worked-out payments there are priced off this running total, as its
  saved rows are, and join it with the interest of its closes there
  (:mod:`._card_estimate`, task#4526 and step#1247).

**Three readers of that ONE row set** (plan steps X-c1 / X-c2b2, ruling R-K).
:func:`balances_at` samples the running total at a list of dates -- the
balance a scalar or a daily series asks for.  :func:`period_balances`
samples it at each pay period's end -- the per-period map.  And
:mod:`._cash_periods` samples the same period ends AND groups the very same rows
a second way, by the period each was BUDGETED to, so the grid's balance row and
its subtotal rows reconcile by construction with named remainders for what
neither clock alone can explain.  The assembly is shared rather than duplicated:
one walk, one plan load, one valuation, whichever reader is asking.

**And they READ an assembly they cannot make, which is plan step X-i4.**  Every
reader here took ``(account, basis, as_of[, window])`` and assembled for itself,
so an account and the pass's own derivations were independent arguments that
agreed only because each call site named one ``ctx`` three times -- finding
**N-354**.  Now :func:`assembled_fold` is the ONE door: it memoizes the fold on
the pass and refuses an account the pass does not own
(:func:`~._memoize._memoize_once`), and every reader below takes the assembled
record and carries no account and no clock at all.  There is nothing left to
pair wrongly.

**The third reader lives in its own module since plan step S1-c**, when ruling
R-DH (f) split its remainder in two and this one passed the 1,000-line ceiling.
Assembling a running total and regrouping it into columns are two jobs sharing
exactly one input (:class:`AssembledCashFold`), and the dependency runs one way:
:mod:`._cash_periods` imports this and this imports nothing of it.

Keeping it to one sample is not economy, it is the correctness property: a fold
assembled from a past producer spliced to a future producer needs a rule for the
join, and every such rule in this codebase's history is a place the two sides
disagreed.  There is no join here -- the planned steps are simply later steps on
the same running total.

**What this fixes, and it is measured.**  The shipping projection starts at the
LATEST assertion and sums only the still-Projected rows forward, so:

* a settled row attributed AFTER that assertion is counted by NO producer
  (finding cash D1 -- on production 2026-07-25, ``$2,000.00`` of a Money Market
  transfer and ``$108.15`` on Checking, invisible at that instant, and
  ``$53,880.81`` gross across 130 rows in 45 assertion gaps historically).  Here
  it is an ordinary ACTUAL step that rides on top of the assertion it followed.
* a date before the latest assertion reads TODAY's balance (the scalar) or
  nothing at all (the period map) -- finding B-18 / cash D3.  Here every
  assertion is replayed, so a past date reads the balance in force THEN.
* an overdue-but-still-Projected bill is absorbed by the next re-anchor and
  silently deleted from the projection (on real data, one re-anchor every 2.3
  days).  Here R-G clamps it forward instead, but for a bill on a card, which a
  true-up is taken to hold (ruling#2926).

**TOTAL over every date and every account.**  No date is refused and no account
is: an account with no assertion history folds from its opening over whatever
facts it has, a date before every event reads the seed, and a future date
answers.  That totality is what deletes a partial producer's need to be composed
with a seed, a flag or a fallback -- and every such composition is a new producer
that can disagree with the others (plan Section 3).  A caller that must
distinguish "holds nothing" from "no account" asks the account row, never this
function's number.

**Kind-blind by design (ruling R-J).**  It consults no
:class:`~app.services.account_projection.AccountProjectionKind`: this is the
cash-flow view, whose balance must reconcile with the transaction rows rendered
beside it whatever the account.  What keeps a LOAN out of that view is a gate at
the SOURCE -- ``resolve_grid_account`` (plan step A1) and ``resolve_analytics_cash_flow_set``
(X-a1; ``resolve_analytics_account`` until CC-4-3) -- not a refusal in here, which would
reintroduce exactly the partiality above.  **Two things are asked of an account's
type**: whether it is revolving, and only to date a plan row
(:mod:`._cash_plan`, ruling#2926), since a card still classifies PLAIN and rides this
fold; and what a balance typed for it does, which its walk carries: whether it sets the
account or only checks it (step#1226), and on a card which days go by the bank's own
balance instead (:mod:`._closed_days`, step#7917).

**WIRED since plan step X-c2b2.**  Every cash figure the app renders is one of
these three readings: the seam's three cash-flow entries
(:mod:`app.services.balance_at._cash_flow`), the kernel's PLAIN fall-through and
INTEREST seed (:mod:`app.services.balance_at._kernel`), the kind-correct
scalar's PLAIN and degraded-AMORTIZING branches
(:mod:`app.services.balance_at._kind_correct`), and the grid's whole column set
(:mod:`app.services.balance_at._grid`).  That is the cutover: the settled drop,
the scalar/daily fork and the pre-anchor fabrication close together, because one
total fold subsumes all three.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from functools import cached_property, partial
from typing import TYPE_CHECKING

from app.enums import ItemlessMoneyEnum
from app.models.account import Account
from app.models.transfer_template import TransferTemplate
from app.services.cash_ledger import (
    CashLedgerWalk,
    walk_cash_ledger,
)
from app.services.pay_calendar import PayCalendar, PeriodWindow
from app.services.unpaid_item import ItemKey

from ._assertions import CardLine, CashAnchorCorrection, assertion_corrections
from ._balance_steps import BalanceStep, ItemizedSteps, dated_nets, which_item
from ._card_charges import planned_charges, recorded_charges
from ._card_credits import _planned_credits, _recorded_credits
from ._card_estimate import CardEstimate
from ._card_owed import _CardOwed
from ._card_payment import CardPayments
from ._card_payment_rule import _CardTerms
from ._card_pricing import _CardPricing, planned_payments
from ._card_rewards import AutomaticRedemption, RewardsWalk
from ._card_walk import walk_card
from ._cash_estimate import EstimatedCashTier, EstimatedFlow, PricedOccurrence
from ._cash_plan import _CashPlan, _cash_plan, planned_steps
from ._cash_steps import card_lines, running_steps
from ._closed_days import figures_the_bank_sets
from ._memoize import _memoize_once
from ._fold import sample_cumulative
from ._lowered_payments import LoweredPayment, payments_lowered_by
from ._recorded_transfers import RecordedTransferIn, recorded_transfers_in

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext

_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class FoldThrough:
    """A cash fold's running total through one day, and its estimate's share.

    What :meth:`AssembledCashFold.through` returns, so a reader that needs
    both the balance and the ESTIMATED tier's share of each day's movement
    (:func:`~._cash_day_facts.day_facts`) works the estimate out once.

    Attributes:
        steps: Every tier's dated deltas, ASCENDING by date, covering every
            day through the day asked for -- what
            :func:`~app.services.balance_at._fold.sample_cumulative` samples.
        estimated: The ESTIMATED tier's ``{day: net}`` among them; ``{}``
            when none lands by that day.
    """

    steps: "list[tuple[date, Decimal]]"
    estimated: "dict[date, Decimal]"


@dataclass(frozen=True)
class AssembledCashFold:  # pylint: disable=too-many-instance-attributes
    """One account's whole running total, plus the facts it was built from.

    Pylint: ``too-many-instance-attributes`` (12/7) -- suppressed because the
    count is the POINT rather than an accident.  Three of the twelve are the
    inputs this record was built FROM (:attr:`account_id`, :attr:`scenario_id`,
    :attr:`calendar`), carried so a reader holding both this and one of them
    cannot pair them wrongly; seven (:attr:`seed`, :attr:`_unestimated_steps`,
    :attr:`walk`, :attr:`corrections`, :attr:`plan`, :attr:`planned`,
    :attr:`card_payments`) are one derivation and its groupings, and the last
    two (:attr:`estimate`, :attr:`rewards`) are the walks that derivation is
    extended by as far as a reader samples.  Collapsing the three into a
    nested value would hide exactly
    what each is here to make visible, and dropping one is what findings
    **N-354** and this step's own review re-opened.  Same disposition as
    :class:`~._context.BalanceContext` (23/7) one module over, for the same
    reason.  *The count read (9/7) until plan step* ``pay_calendar:C9``
    *added the estimate and credit_card:CC-6 the card's payments, (10/7)
    on each side until the merge that met them, and the context's read
    (10/7) here from plan step X-i4 until then, six memos behind it;
    (11/7) until task#5579 added the card's cash back.*

    *This said* ``(8/7)`` *and "the other five" until plan step
    balance:X-f3c-3, one short of the nine fields there were then:*
    :attr:`calendar` *arrived at pay-calendar plan step C4-a-1 and the prose
    was never recounted.*  **And the pairing argument above holds for only two
    of the three today**: :attr:`account_id` is read by
    :meth:`require_account` and :attr:`calendar` by
    :func:`~._asset_fold.resolve`, while :attr:`scenario_id` has NO reader at
    all -- a grep over ``app/``, ``tests/``, ``tests/manual/`` and ``scripts/``
    on 2026-09-01 finds it written by :func:`_assemble` and read nowhere, so
    the mis-pairing it is said to prevent is one no caller can perform.  That
    is finding **N-433**, owned by plan step **X-f4**, which is where this
    package's deletions land; it is recorded rather than removed here because
    deleting a field from a shipped value is not X-f3c-3's subject.  What IS
    its subject is that the rationale said something its own code does not.

    The output of :func:`~._cash_fold.assembled_fold`, and the reason the three readers below are
    readings of ONE valued row set rather than three producers a test keeps in
    step (ruling R-K).  It carries the sampling inputs (:attr:`seed` and the
    steps :meth:`through` hands out) AND the groupings the period view
    regroups the same rows by (:attr:`walk` / :attr:`plan` /
    :attr:`planned`), so no reader re-loads or re-values anything a sibling
    reader already has.

    **A reader samples through** :meth:`through` **and never reads the steps
    whole** (plan step ``pay_calendar:C9``, ruling#4036).  The ESTIMATED
    tier past the last saved paycheck has no end of its own, so the steps a
    reader samples are the recorded and planned ones plus the estimate
    through the last day that reader samples.  The recorded and planned
    steps are therefore a private field: a reader sampling them whole would
    read every balance past the last saved paycheck frozen, which is the
    defect that step closes.

    **A fourth reader lives one module over** (plan step X-g1): the modelled
    asset fold (:mod:`app.services.balance_at._asset_fold`) takes this whole
    record and resolves two MORE event kinds onto the same running total --
    CONTRIBUTION and ACCRUAL.  That is why :func:`~._cash_fold.assembled_fold` and this record are
    seam-visible rather than module-private: a modelled asset IS its cash fold
    plus a modelled return (plan Section 3.2), so the two must share ONE
    assembly rather than the modelled side re-deriving a cash basis.  It reads
    :attr:`walk` for the latest ASSERTION, which is where its accrual window
    opens (ruling R-L, generalised at ruling R-Y).

    Attributes:
        account_id: The account these rows belong to, added by plan step
            **X-i4** for the case ruling R-GV did not reach: a reader taking
            BOTH this record and an ``Account`` -- which
            :func:`app.services.balance_at._asset_fold.resolve` does, folding
            the account's own modelled rule, its latest assertion and its
            contribution feed onto these steps -- could be handed the two for
            different accounts.  The pass refuses a foreign account where it
            MEMOIZES (``_memoize._memoize_once``); that reader memoizes nothing,
            so the pairing is bound HERE, on the value, rather than by a rule
            its caller has to keep.  An adversarial review of X-i4's first build
            measured the gap it closes: an account of one owner resolved onto a
            fold assembled for another, seeding the first's HYSA rate with the
            second's `$2,000.00` opening.
        seed: The balance before every step -- what the account held before its
            records (:attr:`~app.services.cash_ledger.CashLedgerWalk.opening_level`;
            plan step X-f3c-2a, ruling R-GX).
        _unestimated_steps: The dated steps, ASCENDING by date, each saying what it is of
            (:func:`~._cash_steps.running_steps`) -- the
            ACTUAL tier and the PLANNED tier merged into one list, a card's
            automatic redemptions and worked-out interest among them.  Sampled only
            by :meth:`through`, which adds the ESTIMATED tier to them.
        walk: The account's :class:`~app.services.cash_ledger.CashLedgerWalk`
            (its settled source facts and its balance assertions).
        corrections: One
            :class:`~._assertions.CashAnchorCorrection` per assertion, replayed
            ONCE here (:func:`~._assertions.assertion_corrections`) rather than
            by each of the FIVE readers that need them -- the step list below,
            :func:`~._cash_day_facts.day_facts`' assertion split, :mod:`._cash_periods`'
            per-period component, and both of :mod:`._cash_flow`'s
            (``records_balance_at`` and ``cash_anchor_history``).  Redundant
            derivation
            is where a divergence hides, which is the lesson
            :class:`~._context.BalanceContext` was built on; and since plan step
            **X-f3c-1** the replay is a POLICY rather than a property of the
            facts (see :mod:`._assertions`), so a second caller of it would be a
            second place the policy could differ.  Empty on checking, where a
            typed balance corrects nothing (step#1226).
        plan: The account's :class:`~._cash_plan._CashPlan` (its still-Projected rows, the
            day each lands on, and the live override map).
        planned: The PLANNED tier's steps, those of :attr:`_unestimated_steps` still to
            happen, a card's worked-out payments among them.  Its automatic redemptions are
            none of them (:attr:`redemptions`), nor is its worked-out interest.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`
            these steps were CLAMPED by, added by pay-calendar plan step
            **C4-a-1** for the reason :attr:`account_id` and
            :attr:`scenario_id` are here.  That step made the calendar a THIRD
            determinant of this record -- it decides the day every planned row
            lands on (:func:`~._cash_plan._cash_plan`) -- and a determinant a reader can
            supply a second, different answer for is the shape those two fields
            exist to close.  Carrying it means the modelled fold one module
            over reads the calendar this record was actually built with rather
            than taking one beside it: :func:`~._asset_fold.resolve` DROPPED
            its own ``calendar`` parameter here, which removes the mis-pairing
            rather than adding a check that catches it.
        card_payments: What this account's worked-out card payments are priced
            at (:class:`~._card_payment.CardPayments`; plan step
            ``credit_card:CC-6``), and what each of its closes charges
            (step#1247).  Priced during assembly, which steps each row's price and
            each charge into the running total (:func:`_fold_walk`); an account
            that is not a card has neither.
        card_estimate: The same card past the last saved paycheck
            (:class:`~._card_estimate.CardEstimate`, task#4526), its
            payments and closes going on over this fold's own running total,
            extended by its ESTIMATED tier.  Excluded from equality and ``repr`` as
            :attr:`estimate` is, whose tier it reads.
        estimate: The account's ESTIMATED tier
            (:class:`~._cash_estimate.EstimatedCashTier`), worked out through
            whatever day a reader asks :meth:`through` for.  Excluded from
            equality and ``repr``: it holds the read pass it was built in.
        rewards: The account's cash back walk
            (:class:`~._card_rewards.RewardsWalk`, task#5579): built for
            every account and answering nothing off a configured card.  Its
            automatic redemptions are credits on the card's running total: in
            its books (:attr:`redemptions`) among :attr:`_unestimated_steps`,
            and past them added by :meth:`through`; never among
            :attr:`row_steps`, which the cash clock groups rows by: none is a row
            (ruling#5802).
            Excluded from equality and ``repr`` as :attr:`estimate` is, whose
            tier it reads.
    """

    account_id: int
    scenario_id: int
    seed: Decimal
    _unestimated_steps: "list[BalanceStep]"
    walk: CashLedgerWalk
    corrections: "list[CashAnchorCorrection]"
    plan: _CashPlan
    planned: "list[BalanceStep]"
    calendar: PayCalendar
    card_payments: CardPayments
    card_estimate: CardEstimate = field(repr=False, compare=False)
    estimate: EstimatedCashTier = field(repr=False, compare=False)
    rewards: RewardsWalk = field(repr=False, compare=False)

    @cached_property
    def lowered_payments(self) -> "dict[ItemKey, LoweredPayment]":
        """The payments the card's automatic redemptions lower, by which item each is (task#5809).

        Held here so a pass prices them the second time once
        (:mod:`._lowered_payments`), and only for a card with a redemption in its
        books.  Empty on every other account.
        """
        if not self.redemptions:
            return {}
        return payments_lowered_by(self.card_payments, _payments_unredeemed(self))

    @property
    def redemptions(self) -> "tuple[AutomaticRedemption, ...]":
        """The automatic redemptions in the card's books, in date order (task#6167).

        The ones its payments were priced with, so the two cannot part; none off a
        card and on a card redeemed by hand.
        """
        return self.card_payments.redemptions

    @cached_property
    def card_lines(self) -> "tuple[CardLine, ...] | None":
        """What a card counts that no dated movement records; ``None`` for no card.

        The lines :attr:`corrections` were measured with and the running total
        steps on (:func:`~._cash_steps.card_lines`), so a reader listing the
        books' lines lists those.
        """
        return card_lines(self.plan, self.redemptions, self.card_payments.charges)

    @cached_property
    def _unestimated_nets(self) -> "list[tuple[date, Decimal]]":
        """:attr:`_unestimated_steps` as what a balance samples, read off once per fold."""
        return dated_nets(self._unestimated_steps)

    @property
    def row_steps(self) -> "list[tuple[date, Decimal]]":
        """What the account's ROWS move, recorded and planned, on their days.

        Every step but the money no item holds
        (:class:`~app.enums.ItemlessMoneyEnum`): a typed balance's correction, a card's
        automatic redemptions (ruling#5802) and its worked-out interest (step#1247) are no
        row.  What a reader grouping rows by the day each moved adds.
        """
        return dated_nets(
            step for step in self._unestimated_steps
            if not isinstance(step.of, ItemlessMoneyEnum)
        )

    @cached_property
    def day_nets(self) -> "dict[date, Decimal]":
        """What :attr:`planned` moves the account by, by the day each step lands."""
        nets: "dict[date, Decimal]" = {}
        for day, net in dated_nets(self.planned):
            nets[day] = nets.get(day, _ZERO_MONEY) + net
        return nets

    def itemized(self) -> ItemizedSteps:
        """Return everything the balance is made of, by item, through the last saved paycheck.

        The very steps every balance is sampled from, each saying which item it is of
        (:func:`~._balance_steps.which_item`), what the account held before its records
        begin first.  **They reach as far as the books do**
        (:attr:`~._card_rewards.RewardsWalk.books_end`), the day after which
        :meth:`through` adds the estimate, so the day they end on is handed out with them.
        """
        opening = BalanceStep(
            self.walk.opening.opened_on, self.seed, ItemlessMoneyEnum.OPENING,
        )
        return ItemizedSteps(
            steps=(opening, *(
                step._replace(of=which_item(step.of)) for step in self._unestimated_steps
            )),
            through=self.rewards.books_end,
        )

    @cached_property
    def recorded_transfers_in(self) -> tuple[RecordedTransferIn, ...]:
        """Every transfer recorded into the account, loaded on first ask.

        The saved paychecks' counterpart of :attr:`estimate`'s transfers in,
        for the contribution tier.  Kept on this record because the pass keeps
        this record once per account: folding one account under many lever sets
        then reads its transfers once (task#4844).  Lazy because only
        an account with a contribution to model asks.

        Raises:
            AmountUnresolvable: When a definition states no price for a
                projected transfer.
        """
        return recorded_transfers_in(self.account_id, self.estimate.ctx)

    def through(self, last_day: date) -> "FoldThrough":
        """Return the running total's steps covering every day through *last_day*.

        The recorded and planned steps, plus the ESTIMATED tier's day nets
        through *last_day* (:meth:`~._cash_estimate.EstimatedCashTier
        .day_nets_through`) and, on a card, its own worked-out payments
        landing by then, which that tier leaves out, and the interest of each
        close past its books (:attr:`card_estimate`,
        task#4526 and step#1247), and its automatic redemptions past them
        (:meth:`~._card_rewards.RewardsWalk.past_the_books`,
        task#5579), merged ascending.  Every reader that samples
        this fold asks here with the LAST day it samples, so the estimate
        runs as far as that reader asks and no further (ruling#4036).
        A step after *last_day* would move no sample at or before it, so
        sampling any day up to *last_day* reads the same balance whichever
        later day was asked for.

        Args:
            last_day: The last day the reader samples.

        Returns:
            The :class:`FoldThrough`: the steps, and the estimated nets that
            went into them.

        Raises:
            AmountUnresolvable: When a definition states no price for an
                occurrence the estimate reaches -- exactly where its written
                row would refuse.
        """
        estimated = self.estimate.day_nets_through(last_day)
        for day, net in self.card_estimate.day_nets_through(last_day).items():
            estimated[day] = estimated.get(day, _ZERO_MONEY) + net
        for redemption in self.rewards.past_the_books(last_day):
            estimated[redemption.on] = (
                estimated.get(redemption.on, _ZERO_MONEY) + redemption.amount
            )
        if not estimated:
            return FoldThrough(steps=self._unestimated_nets, estimated={})
        steps = self._unestimated_nets + list(estimated.items())
        steps.sort(key=lambda step: step[0])
        return FoldThrough(steps=steps, estimated=estimated)

    def estimated_flows_through(self, last_day: date) -> "list[EstimatedFlow]":
        """Return every estimated occurrence attributed to a day on or before *last_day*.

        What :meth:`through` folds past the last saved paycheck, one
        occurrence at a time: the ESTIMATED tier's flows
        (:meth:`~._cash_estimate.EstimatedCashTier.flows_through`), then, on a
        card, its own worked-out payments (:attr:`card_estimate`), which that
        tier leaves out.  So a reader listing the occurrences and the balance
        beside them read one list (:func:`~._cash_flow.cash_estimated_flows`).
        **A card's automatic redemptions and its interest are what it folds that is
        listed nowhere**: none is an occurrence of a definition or a row
        (ruling#5802, step#1247), so the card's balance moves by one with no line.

        Args:
            last_day: The last day the reader asks about.

        Returns:
            The flows; ``[]`` when *last_day* is inside the saved schedule.

        Raises:
            AmountUnresolvable: When a definition states no price for an
                occurrence -- exactly where its written row would refuse.
        """
        return [
            *self.estimate.flows_through(last_day),
            *self.card_estimate.flows_through(last_day),
        ]

    def require_account(self, account: Account) -> None:
        """Refuse an *account* these steps were not assembled for.

        **The pairing check for a reader that takes BOTH this record and an
        ``Account``** -- which :func:`~._asset_fold.resolve` does, folding the
        account's own modelled rule, its latest assertion and its contribution
        feed onto these steps.  The pass refuses a foreign account where it
        MEMOIZES (:func:`~._memoize._memoize_once`); such a reader memoizes
        nothing, so the rule lives on the VALUE instead and every reader that
        needs it asks the same one rather than writing its own.

        Args:
            account: The account the caller is about to fold onto these steps.

        Raises:
            ValueError: When it is not the account this record is for.
        """
        if self.account_id != account.id:
            raise ValueError(
                f"account {account.id} cannot be folded onto a cash fold "
                f"assembled for account {self.account_id}: the running total, "
                f"the walk and the plan are all that account's. Take the fold "
                f"from the pass this account came from (assembled_fold)"
            )


def assembled_fold(
    account: Account, ctx: "BalanceContext",
) -> AssembledCashFold:
    """Return *account*'s assembled cash fold for this pass, assembling it once.

    **The seam's ONE door to a cash fold** (plan step **X-i4**), and the cash
    counterpart of :meth:`~._context.BalanceContext.loan_walk`: one walk of the
    account's facts, one load of its plan and one valuation, however many
    readings ask.  The readings below and :func:`~._cash_day_facts.day_facts`
    take the record this returns, so none of them carries an account or a
    clock and there is nothing left for a caller to pair wrongly.

    **What it replaced.**  :func:`_assemble` and four siblings each took
    ``(account, basis, as_of[, window])``, and every call site spelled
    ``ctx.amounts(), ctx.as_of`` by hand -- values that agreed only because one
    ``ctx`` happened to be named two or three times, with nothing checking the
    account against the ``user_id`` that pass pins (finding **N-354**).  The
    refusal is :func:`~._memoize._memoize_once`'s rather than this function's,
    because creating per-account state on a pass is the thing that must be
    bound and that is the only way to create it.

    **The memo, measured** on the dev database over the six cash entries a
    single-account screen asks: **42 ``walk_cash_ledger`` calls across 8
    accounts before, 8 after** -- and
    :func:`~app.services.balance_at.records_balance_at` walked the same account
    TWICE inside one call, once for its assertion lookup and once through its
    :func:`~app.services.balance_at.cash_balance_at` fall-through.  Redundant
    derivation is where a divergence hides, which is the lesson
    :class:`~._context.BalanceContext` was built on.

    **What a caller must obey**, and it is that object's standing contract
    rather than a new one: a pass is a memo whose lifetime is the ONE read it
    was built for, so a path that writes and then reads again builds a FRESH
    pass.  Nothing in ``app/`` reuses one across a write; four TESTS did and
    were corrected, because the cash fold was the last account-keyed derivation
    a pass did not hold and so the only one that could hide the mistake.

    **The door is HERE and the cache is PRIVATE, which is not an accident of
    layering.**  An :class:`AssembledCashFold` carries ``seed`` and ``steps`` --
    a running total, so five lines of prefix sum over it reproduce
    :func:`~app.services.balance_at.cash_balance_at`'s answer exactly.  X-i4's
    first build put the door on :class:`~._context.BalanceContext` as a public
    method with a public cache beside it, and two adversarial reviews measured
    the same consequence: a consumer importing nothing private, holding only the
    re-exported context, could read a balance the W9910 fence exists to make
    unreachable.  W9910 sees IMPORTS and ``protected-access`` sees underscores,
    so neither saw it -- and W9909, which DOES scope public methods on that
    class, refused the public form outright with "non-producer or move it into a
    private seam module".  This module IS that private seam module.

    Args:
        account: The account to value.  Must belong to ``ctx.user_id``, which is
            REFUSED rather than trusted.  Its ``id`` scopes the walk and the
            plan; its KIND is asked only the two things the module docstring
            names.  Must be attached to ``db.session``.
        ctx: The read pass.  Its
            :meth:`~._context.BalanceContext.amounts` carries the scenario whose
            rows are folded and the derivations they are priced through, and its
            ``as_of`` is ruling R-G's clamp floor.

    Returns:
        The pass's memoized :class:`AssembledCashFold` for this account.

    Raises:
        ForeignAccountError: When *account* belongs to another owner.
        BaselineMissingError: When this pass has no baseline scenario -- a row's
            amount rule resolves against one.
        PayCalendarError: When the owner's paydays cannot define a calendar.
            **New at pay-calendar plan step C4-a-1, and disclosed rather than
            absorbed**: the PLANNED tier now clamps each row against the span
            its paycheck DERIVES
            (:meth:`~app.services.pay_calendar.PayCalendar.require_period`), so a cash fold
            rests on the same derivation every per-period entry beside it
            already did.
            **The route that made this reachable from a PAGE is closed** (plan
            step C4-b-2, ledger rows **P8** / **P35**).  It needed a cadence
            outside 1..365, which ``resolve_cadence``'s fallback could infer
            for an owner with no ``budget.pay_schedule`` row; that owner is
            unstorable under ``fk_pay_periods_schedule`` and the fallback is
            deleted, so the only cadence there is comes from a column bounded
            to the same 1..365 the derivation enforces.  Declared still,
            because ``derive_periods`` refuses payday SETS it cannot derive
            from and this pass does not enumerate its callers' inputs.
        RuntimeError: When a planned row names a pay period this pass's
            calendar does not hold -- see
            :meth:`~app.services.pay_calendar.PayCalendar.require_period`.
    """
    # Pylint: ``protected-access`` -- one of TWO crossings of this boundary in
    # the package (the other: ``_loan_stream.loan_timeline``, its loan twin
    # since recurrence:R16-c-1), and the design rather than a shortcut: this
    # module owns the cash-fold derivation and the context owns per-pass
    # storage (plan step D-ctx-b's rule for the three PUBLIC caches beside it).
    # THIS one is private because it holds a balance-at-T (see above), and
    # Python has no package-private -- so the alternatives are a public cache
    # no gate can see or eight disables at the reading call sites.
    cache = ctx._cash_folds  # pylint: disable=protected-access
    return _memoize_once(
        ctx, cache, account,
        lambda: _assemble(account, ctx),
    )


def _card_payments_past_the_plan(
    template: TransferTemplate, through: date, *, ctx: "BalanceContext",
) -> "list[PricedOccurrence]":
    """Return a card's worked-out payment's occurrences through *through*, off the card's fold.

    The function :func:`assembled_fold` hands each account's ESTIMATED tier
    (task#4526, ruling#4547), so the account paying a card debits
    the figure the card's own running total takes in, read off the card's
    real fold on this pass (:attr:`AssembledCashFold.card_estimate`), as a
    loan payment's is read off the loan's plan.  Here because this module
    owns the door to a fold and imports the tier's module, which therefore
    cannot import it.

    Args:
        template: A worked-out payment's definition.
        through: The last occurrence day to cover.
        ctx: The read pass whose fold of the card answers.

    Returns:
        The priced occurrences, ascending by occurrence.

    Raises:
        ForeignAccountError: The card belongs to another owner.
    """
    return assembled_fold(template.newest_to_account, ctx).card_estimate.occurrences_of(
        template.id, through,
    )


def _assemble(account: Account, ctx: "BalanceContext") -> AssembledCashFold:
    """Walk the account's facts and load its plan -- ONCE, for every reader.

    Private since plan step X-i4: :func:`assembled_fold` above is its only
    caller.  The fold of what it loads is :func:`_fold_walk`, which the what-if read
    (:func:`~._cash_fold_what_if.fold_without_movement`, task#3095) also runs, on the
    same plan and a walk less one movement.

    Args:
        account: The account to value.  Its ``id`` scopes the walk and the plan;
            its KIND is asked only the two things the module docstring names.
            Must be attached to ``db.session``.
        ctx: The read pass.  **One value, so nothing it holds can disagree**: the
            scenario folded and the prices are its basis's, the paychecks its
            calendar's, and its day is the floor a row not yet paid lands at or after
            (ruling R-G), which says WHEN one lands and never what it is worth.  The
            ESTIMATED tier is bound to it here and works nothing out until a reader
            names an end (:meth:`AssembledCashFold.through`).

    Returns:
        The :class:`AssembledCashFold`.

    Raises:
        RuntimeError: One of the owner's unpaid rows names a pay period the pass's
            calendar does not hold
            (:meth:`~app.services.pay_calendar.PayCalendar.require_period`).
    """
    walk = walk_cash_ledger(account, ctx.amounts().scenario_id)
    # Before any replay: a card's books are replayed with its interest and without it,
    # and a day the bank sets is one figure in both (step#7917).
    walk = replace(walk, set_by_bank=figures_the_bank_sets(account, walk))
    # No row's WORTH reads the walk since plan step X-f3b (ruling **R-FM**): a
    # purchase carrying a posting day is a movement in the walk itself, so the
    # reservation reads the purchase and the clearing rule is only ever asked
    # where the money is replayed.  A card's plan reads two of its DATES.
    return _fold_walk(
        account, walk, _cash_plan(account, ctx, walk), ctx.calendar(),
        EstimatedCashTier(
            account, ctx, partial(_card_payments_past_the_plan, ctx=ctx),
        ),
    )


def _fold_walk(
    account: Account,
    walk: CashLedgerWalk,
    plan: _CashPlan,
    calendar: PayCalendar,
    estimate: EstimatedCashTier,
) -> AssembledCashFold:
    """Fold *walk* and *plan* into the account's one running total.

    The fold half of :func:`_assemble` since task#3095, which split the LOAD
    from the fold so the what-if read
    (:func:`~._cash_fold_what_if.fold_without_movement`) folds a walk less
    one movement through the same code the real fold runs.
    The plan is an argument rather than loaded here because the what-if's is
    the real fold's: what a plan reads of a walk is its true-ups and the day
    its books opened (:func:`~._cash_plan._cash_plan`), which leaving a
    movement out does not change.

    Args:
        account: The account to value (see :func:`_assemble`).
        walk: The account's walk: the one :func:`_assemble` loads, or that
            walk less one movement.
        plan: The account's plan (:func:`~._cash_plan._cash_plan`), carrying
            the read pass's basis and so the scenario folded.
        calendar: The owner's pay calendar the plan was keyed by (see
            :func:`_assemble`).
        estimate: The account's ESTIMATED tier (see :func:`_assemble`).

    Returns:
        The :class:`AssembledCashFold`.
    """
    # A card's cash back is walked from its purchases, never its balance, so
    # it is worked out first (task#5579): the redemptions it makes by itself
    # are lines of its books, which its true-ups are measured with and its
    # payments priced over (task#6167).  One read of the card's terms serves
    # the walk and the payment rule.
    terms = _CardTerms(account.id, account.user_id)
    rewards = RewardsWalk(walk, plan, calendar, estimate, terms)
    redemptions = rewards.in_the_books()
    pricing = _pricing_over(terms, walk, plan, calendar, redemptions)
    card_estimate = CardEstimate(
        walk_card(pricing, estimate.ctx.as_of), estimate, rewards,
    )
    card_payments = CardPayments(
        pricing=replace(pricing, owed=replace(
            pricing.owed, charges=card_estimate.charges_in_the_books(),
        )),
        priced_rows=card_estimate.plan.rows, redemptions=redemptions,
    )
    # A card's worked-out payments and closes are priced off the running total
    # WITHOUT them, then join it (plan step credit_card:CC-6 and step#1247): each
    # is a later step on the same total, never a second producer's series.
    planned = [*planned_steps(plan), *card_payments.steps()]
    laid_on = card_lines(plan, redemptions, card_payments.charges)
    corrections = pricing.owed.corrections
    if card_payments.charges:
        corrections = assertion_corrections(walk, laid_on)
    return AssembledCashFold(
        account_id=account.id,
        scenario_id=plan.basis.scenario_id,
        seed=walk.opening_level,
        _unestimated_steps=running_steps(walk, laid_on, corrections, planned),
        walk=walk, corrections=corrections, plan=plan, planned=planned,
        calendar=calendar, card_payments=card_payments,
        card_estimate=card_estimate, estimate=estimate, rewards=rewards,
    )


def _pricing_over(
    terms: _CardTerms,
    walk: CashLedgerWalk,
    plan: _CashPlan,
    calendar: PayCalendar,
    redemptions: "tuple[AutomaticRedemption, ...]",
) -> _CardPricing:
    """Return the payment rule over the account's books holding *redemptions*, no interest in them.

    **The RESET policy** (plan step X-f3c-1): each true-up's correction, measured with
    a card's lines dated by it in (:func:`~._assertions.assertion_corrections`;
    ruling#2926, ruling#5060), then the running total those corrections and lines
    step, which the payments and closes are priced off.

    One function for the real fold and for the same books with no automatic
    redemption (:func:`_payments_unredeemed`): a redemption in the books moves the
    total and the step each true-up makes in it together, so the total without
    one is worked out over again, never by taking the redemption out of it.  The
    interest is laid on what these books say is owed instead, as each worked-out
    payment is, so no close makes them over again (:mod:`._card_owed`).

    Args:
        terms: The card's terms.
        walk: The account's walk.
        plan: The account's plan.
        calendar: The owner's pay calendar.
        redemptions: The automatic redemptions the books hold.

    Returns:
        The :class:`~._card_pricing._CardPricing`.  An account that is not a card has
        no payment to price, so its credits are not listed.
    """
    laid_on = card_lines(plan, redemptions, ())
    corrections = assertion_corrections(walk, laid_on)
    bought = () if plan.card_opened_on is None else (
        *recorded_charges(walk, terms), *planned_charges(plan, terms),
    )
    return _CardPricing(
        terms=terms, plan=plan, calendar=calendar,
        owed=_CardOwed(
            walk=walk,
            steps=dated_nets(
                running_steps(walk, laid_on, corrections, planned_steps(plan)),
            ),
            others=[] if plan.card_opened_on is None else [
                *_recorded_credits(walk, calendar),
                *_planned_credits(plan, calendar),
                *(redemption.as_credit() for redemption in redemptions),
            ],
            corrections=corrections, charges=(),
            recorded=tuple(
                charge for charge in bought if charge.interest_for is not None
            ),
        ),
        payments=planned_payments(plan),
        bought=bought,
    )


def _payments_unredeemed(folded: AssembledCashFold) -> CardPayments:
    """Return the card's payments priced as if it redeemed no cash back by itself.

    What a payment's marker compares its price with (ruling#5805,
    :mod:`._lowered_payments`): the same walk and plan, the books holding no
    automatic redemption and the running total reset to each balance typed all
    the same.  So a redemption a true-up holds lowers no payment priced from that
    balance: the balance typed is typed either way.

    **What the true-ups moved is the real books'** (step#6524's third Decision),
    which what is left of a statement reads
    (:meth:`~._card_owed._CardOwed.left_of_statement`): money nobody recorded, the
    same whether or not the card redeems.  Measured over these books, a true-up
    would show a drop of the redemption it holds, which nobody made.  **So is the
    interest its closes charge** (step#1247): worked out again without a redemption, a
    statement its payments cleared would read $25.00 short, and the marker would say
    the cash back saved a month's interest on top.

    Args:
        folded: The card's fold.

    Returns:
        The :class:`~._card_payment.CardPayments`.
    """
    real = folded.card_payments
    pricing = _pricing_over(
        real.terms, folded.walk, folded.plan, folded.calendar, (),
    )
    pricing = replace(pricing, owed=replace(
        pricing.owed,
        corrections=real.pricing.owed.corrections, charges=real.charges,
    ))
    return CardPayments(
        pricing=pricing,
        priced_rows=tuple(pricing.in_date_order(pricing.payments, [])),
        redemptions=(),
    )


def balances_at(
    folded: AssembledCashFold, dates: list[date],
) -> dict[date, Decimal]:
    """Return the folded cash balance at each of *dates*.

    The cash counterpart of
    :func:`app.services.balance_at._fold.fold_loan_balances`, and the reading
    the seam's cash-flow SCALAR and DAILY SERIES take (plan step X-c2b2).  ONE
    walk of the account's facts plus ONE load of its plan, sampled at every
    requested date -- so N dates cost one pass, not N, which is what lets the
    daily series be a sampling of the period map's own running total rather than
    a second producer that drifts from it (finding cash D2: ``$15.96`` apart on
    the real Checking account the day before the cutover, ``$246.36`` at the
    worst day of the current period).

    **It TAKES the assembled fold since plan step X-i4** and therefore carries
    no account and no clock: it was ``(account, basis, as_of, dates)``, three of
    whose four arguments a caller had to keep in agreement by hand.  The
    reader's NOW is inside *folded* -- ruling R-G's clamp was applied when the
    plan was keyed onto landing days -- so the only date left here is a
    VALUATION date, which may be long before that now (a historical read) or
    long after (a projection).  Two dates that are not the same date used to be
    a contract this docstring stated; it is now a property of the signature.

    **Past the last saved paycheck it reads the ESTIMATED tier through the
    latest of *dates*** (plan step ``pay_calendar:C9``, ruling#4036), so
    a date there counts every recurring item through that day rather than
    reading the balance the saved schedule ended on.

    Args:
        folded: The account's :class:`AssembledCashFold`
            (:func:`~._cash_fold.assembled_fold`).
        dates: The dates to value the account at, in any order.  Duplicates
            collapse.

    Returns:
        ``{date: balance}`` -- one cent-quantized ``Decimal`` per distinct
        requested date.  ``{}`` for an empty *dates*.
    """
    if not dates:
        return {}
    return sample_cumulative(
        folded.seed, folded.through(max(dates)).steps, dates,
    )


def period_balances(
    folded: AssembledCashFold, window: PeriodWindow,
) -> "OrderedDict[int, Decimal]":
    """Sample an assembled fold at each period's ``end_date``, keyed by period id.

    The per-period map (plan step X-c2b2): the seam's ``cash_balance_map``, the
    kernel's PLAIN fall-through, and the INTEREST accrual's SEED all read it, so
    a period column, the scalar sampled at that column's end date, and the daily
    series' last day of it are one running total read at three grains.
    :func:`~._cash_periods.period_view_of` reads it too, for the balance row it
    reconciles its budget-clock subtotals against.

    **TOTAL over the periods it is given**, which is the cutover's whole point:
    the shipping producer carried the anchor forward and OMITTED every
    pre-anchor period, so a past column rendered blank while the account plainly
    held money (finding cash D3 / B-18 -- on the real Checking account, eight
    blank columns).  Every assertion is replayed here, so a past period reads the
    balance in force THEN.

    **One function since plan step X-i4**, where it was two: a private
    ``_period_balances`` taking the assembled fold, and a public
    ``cash_period_balances`` taking ``(account, basis, as_of, window)`` that
    assembled one first.  The second was the mis-pairable spelling -- and every
    caller of it already held the pass the fold now comes out of.

    **The end it samples at is DERIVED, since plan step C2-c.**  It was
    ``PayPeriod.end_date``, a stored copy of ``lead(start_date) - 1`` with
    nothing reconciling it to the paydays it comes from, so a schedule whose
    stored ends had drifted valued a column on a day the calendar does not
    agree is that column's last (``docs/plans/implementation_plan_pay_calendar.md``
    section 1).  Measured on both production-shaped databases the day this
    shipped: 0 of 62 and 0 of 61 stored ends differ from the derivation, so
    the class of defect was latent rather than live, and plan step C4-c
    removed the column that could hold it.

    Args:
        folded: The account's :class:`AssembledCashFold`
            (:func:`~._cash_fold.assembled_fold`).
        window: The pay periods to value, as a slice of the owner's ONE derived
            calendar
            (:meth:`~app.services.balance_at.BalanceContext.reported_periods`).
            It need not start at the account's anchor.

    Returns:
        ``OrderedDict`` period id -> cent-quantized ``Decimal``, in payday
        order.  EVERY period of *window* is present.  A projected period in
        *window* reads the ESTIMATED tier through its end (plan step
        ``pay_calendar:C9``); every caller today passes saved periods, which
        no estimate reaches.
    """
    ends = [period.end_date for period in window]
    if not ends:
        return OrderedDict()
    sampled = sample_cumulative(
        folded.seed, folded.through(max(ends)).steps, ends,
    )
    return OrderedDict(
        (period.period_id, sampled[period.end_date]) for period in window
    )
