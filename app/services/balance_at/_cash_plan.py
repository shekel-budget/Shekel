"""Balance-at-T seam -- the cash fold's PLANNED tier: what is still to happen.

The still-Projected rows of one account, loaded once and keyed onto the day each
lands on and priced once (:func:`_cash_plan`), and what each landing day is
worth (:func:`planned_steps`).  :mod:`._cash_fold` merges those steps into
its one running total and :mod:`._cash_periods` regroups the same rows by the
period each was budgeted to, so both read one load and one price per item.

**A module of its own since plan step credit_card:CC-6** (task#2677), a pure
move: :mod:`._cash_fold` stood at 997 lines against the 1,000-line ceiling, and
the card's worked-out payment is priced beside this tier.  A plan is a job of
its own, sharing one record with the fold's readers, and the dependency runs
one way: :mod:`._cash_fold` imports this and this imports nothing of it.

**A bill on a card counts from its date, marked or not** (ruling#2926).  The
standing rule R-G lands an overdue row tomorrow because a plan cannot have already
happened, which is right for checking, where the owner still has to pay it, and
wrong for a card that pays the bill by itself.  So on an account whose type is
revolving (:func:`~app.services.account_projection.is_revolving`) a row counts from
its own date, whichever day the reader looks, and :func:`own_day_on_a_card` names
what keeps R-G and why.  Checking and every other account land exactly as they did.

**Counting from a date and being inside a balance typed after it are two answers**
(ruling#5060).  A bill is inside the first balance typed from its date; a
purchase the bank has not been seen to take is inside none until it is ticked or
its posting day recorded (:attr:`OwnDatedItem.counts_on_top`).

**A purchase the owner is trying is money spent on its own day**
(:mod:`app.services.tried_purchase`, step#7085), so the plan of the account it would be
bought from holds it as a kind of its own.  On a card it counts as one nobody has seen
post.  On checking it is the one item ruling R-G does not move to tomorrow: bought today,
it is gone today, as a bill marked paid today is, and a day the account would be short is
not hidden by it.

**A payment into the card is inside no balance until it is marked paid**
(ruling#6503, ruling#6516).  Whether the card had it when a balance was typed is a
thing only the owner knows, so the save that types the balance asks him, and one he
has not marked is still to leave on both accounts.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.cash_ledger import (
    AmountRule,
    CashLedgerWalk,
    AmountBasis,
    account_opening_fact,
    planned_deltas,
    transfer_amount_rule,
)
from app.services.money_moved import Share, on_its_way, own_date_on_a_card
from app.services.pay_calendar import DerivedPeriod, FiledRow, PayCalendar
from app.services.saved_money_day import money_day_of
from app.services.transfer_legs import PlanItem, PlanParent, TransferLeg, parent_of
from app.services.tried_purchase import TriedPurchase
from app.services.unpaid_item import UnpaidSide
from app.utils.books_boundary import books_hold, first_movement_day
from app.utils.plan_landing import landing_day

from ._assertions import CardLine
from ._balance_steps import BalanceStep
from ._unpaid import unpaid

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext

#: One plan item: the account's side of something unpaid, money on its way, or the purchase
#: the owner is trying.  A reader that asks which kind it holds answers for all three: read as
#: a bill, a purchase being tried would be inside a balance typed today and so cost nothing.
_PlanItem = UnpaidSide | Share | TriedPurchase

#: What the day rules are asked of: a plan item, or a stored row whatever its status.
_DatedItem = _PlanItem | PlanItem


def is_a_transfers_side(item: _DatedItem) -> bool:
    """Return whether *item* is one side of a transfer, and not a bill, an income or a purchase."""
    if isinstance(item, UnpaidSide):
        return item.item.is_transfer
    return isinstance(item, TransferLeg)


def _bought_on(item: _DatedItem) -> "date | None":
    """Return the day *item* was bought where it is a purchase nobody has seen post.

    One on its way (ruling **R-BAL77**), or the one the owner is trying, which is dated and
    counted as one on its way is.  ``None`` for everything else a plan holds, which its own
    row dates.
    """
    if isinstance(item, Share):
        return item.happened.day
    return item.day if isinstance(item, TriedPurchase) else None


@dataclass(frozen=True)
class _WorkedOutRow:
    """A card's worked-out payment still in the plan, and its two days.

    Attributes:
        side: The card's side of it.
        dated_on: The day the payment is dated (:func:`dated_on_a_card`).
        lands_on: The day its money joins the card's running total: *dated_on*
            clamped up to the reader's tomorrow (ruling R-G).
    """

    side: UnpaidSide
    dated_on: date
    lands_on: date


@dataclass(frozen=True)
class OwnDatedItem:
    """A plan item a card counts from its own date, with that day and its price.

    One element of the ONE priced list (:attr:`_CashPlan.priced_on_their_dates`)
    every reader of such an item reads, and what the seam hands the worked-out
    ledger (:func:`~._card_books.card_books`).

    Attributes:
        item: An unpaid bill or income, a purchase in flight, or one being tried.
        day: The day the card counts it from (:func:`own_day_on_a_card`).
        net: What it moves the card by, signed into the account: negative for
            a purchase, positive for a refund.
    """

    item: _PlanItem
    day: date
    net: Decimal

    @property
    def booked_under(self) -> PlanItem:
        """The plan item the ledger books it under: itself, or a purchase's envelope.

        What a recorded movement's ledger lines take as their parent
        (``ledger_lines.purchase_target``), so the item's counter is the one its
        movement takes once recorded: a row's category, or a purchase's envelope's
        (task#4583).  A purchase being tried is booked under nothing, so asking this of
        one fails: no ledger may be read off a pass that holds one.
        """
        return self.item.plan

    @property
    def parent(self) -> PlanParent:
        """The row the item is filed as: itself, or a purchase's envelope."""
        return parent_of(self.booked_under)

    def counted_in(self, calendar: PayCalendar) -> DerivedPeriod:
        """Return the paycheck it counts in: the one it is in, or its money's.

        Args:
            calendar: The owner's pay calendar.

        Raises:
            RuntimeError: As :meth:`~app.services.money_moved.Share.counted_in`.
        """
        if isinstance(self.item, Share):
            return self.item.counted_in(calendar)
        return self.item.item.paychecks.now_in

    @property
    def counts_on_top(self) -> bool:
        """Whether it counts on top of a balance typed after its day (ruling#5060).

        True for a purchase or a refund the bank has not been seen to take, which no
        balance typed for the card is taken to hold until it is ticked or its
        posting day recorded; it is then a recorded movement and no plan item.
        True for one the owner is trying, which no balance typed can hold yet.
        False for a bill on the card, which a balance typed on or after its day
        holds, marked or not (ruling#2926).
        """
        return _bought_on(self.item) is not None

    def as_line(self) -> CardLine:
        """Return it as the line of the card's books it is (:class:`~._assertions.CardLine`)."""
        return CardLine(
            day=self.day, net=self.net, counts_on_top=self.counts_on_top,
            movement_id=self.item.side.id if isinstance(self.item, Share) else None,
            name=self.item.name, of=self.item,
        )


@dataclass(frozen=True)
class HeldItem:
    """A priced plan item and the day the account's running total takes it in.

    One element of :attr:`_CashPlan.held`.

    Attributes:
        item: The account's side of something unpaid, a purchase in flight, or one
            being tried; never a card's worked-out payment, which is priced off this
            very running total.
        held_from: The day the running total takes it in: the day it lands
            (ruling R-G, :attr:`_CashPlan.by_day`), or on a card the day it
            counts from by its own date (:attr:`OwnDatedItem.day`).
        net: What it moves the account by, signed into the account: the plan's
            one price for it (:attr:`_CashPlan.deltas`).
    """

    item: _PlanItem
    held_from: date
    net: Decimal


@dataclass(frozen=True)
class _CashPlan:
    """The account's still-Projected rows, loaded and dated once.

    The PLANNED tier's inputs, shared by the fold's readers so a
    plan is loaded (and its live override map built) ONCE per call whichever
    reader is asking.  Splitting the LOAD from the reduction is what lets the
    period view group the same rows on the budget clock without a second query
    -- redundant derivation being where a divergence hides (the lesson the read
    pass's context was built on).

    Attributes:
        rows: The account's side of everything unpaid (:func:`~._unpaid.unpaid`), its
            own bills and income by row id and then its transfers, and after them one
            :class:`~app.services.money_moved.Share` per un-dated
            purchase on the account (ruling **R-BAL77**), and last the purchase
            the owner is trying from it, on a pass that holds one.
        by_day: The same items keyed by the day each LANDS on (ruling R-G's
            clamp; a movement in flight's floor is the day it happened, and a
            purchase being tried is on its own day) -- the cash clock.  Empty when
            the account has no plan.  **A card's
            worked-out payments are NOT here** (plan step ``credit_card:CC-6``):
            their price is worked out off this very running total, so valuing
            them with the rest would have the assembly ask itself.  **Nor are
            the rows in** :attr:`on_their_dates`.
        on_their_dates: A card's rows that count from their own dates, keyed by
            that date (ruling#2926; :func:`own_day_on_a_card`).  Apart
            from :attr:`by_day` because they are what the books hold rather than
            what is still to happen: they are lines of the card's books
            (:func:`~._cash_steps.card_lines`), and a true-up includes them
            (:func:`~._assertions.assertion_corrections`), all but a purchase
            nobody has seen post (:attr:`OwnDatedItem.counts_on_top`).  Empty on
            every other account.
        worked_out: Those payments, on the card that holds them, each with its
            two days (:mod:`._card_payment` prices them).  They stay in
            :attr:`rows`, because the period view reads rows after the fold
            is assembled, when asking for a price is safe
            (:attr:`worked_out_deltas`).
        deltas: What each item moves the account by, keyed by the item: the
            amount model's answer for the whole plan
            (:func:`~app.services.cash_ledger.planned_deltas`), asked ONCE
            here so each item is priced once and every grouping -- by landing
            day (:func:`planned_steps`), by own date
            (:attr:`priced_on_their_dates`), by pay period
            (:func:`~._item_cash.item_moves`) and the card's credits
            (:func:`~._card_credits._planned_credits`) -- adds up the same
            figures (ruling#4568).  Every item of :attr:`rows` but the
            card's worked-out payments, whose price is worked out off this
            very running total.
        card_opened_on: The day the card's books opened, read off this account's
            walk once, or ``None`` off a card.  Carried so a reader drawing a
            card's item, settled or not, asks by the same day the fold asked
            (:func:`~._plan_item_day.plan_item_day`, task#2959) rather than deriving
            it a second time.
        basis: The READ PASS's
            :class:`~app.services.cash_ledger.AmountBasis` -- what every row is
            priced through -- carried here and threaded into every reduction so
            no reduction reaches for one of its own.  It was BUILT here, over
            this plan's rows, until plan step X-au-c2b: a basis is pinned to an
            owner and a scenario now rather than to a row set, so the pass hands
            one down instead and a second reader of the same request stops
            paying for a second paycheck-engine run (findings **N-268**,
            **N-269**).  It was a
            ``ProjectedBasis`` carrying the account's clearing rule beside this
            until plan step X-f3b: the entry reservation was what asked, and
            ruling **R-FM** made a purchase's posted-ness a fact about the
            PURCHASE, so the reservation reads the row in front of it and the
            clearing rule stayed with the WALK, which is the only thing that
            needs it.
    """

    rows: "list[_PlanItem]"
    by_day: "dict[date, list[_PlanItem]]"
    basis: AmountBasis
    worked_out: "list[_WorkedOutRow]"
    on_their_dates: "dict[date, list[_PlanItem]]"
    card_opened_on: "date | None"
    deltas: "dict[_PlanItem, Decimal]"

    @cached_property
    def on_their_way(self) -> "tuple[Share, ...]":
        """The account's purchases its bank has not been seen to take, whatever their day."""
        return tuple(item for item in self.rows if isinstance(item, Share))

    @cached_property
    def priced_on_their_dates(self) -> "tuple[OwnDatedItem, ...]":
        """Each of :attr:`on_their_dates` with its day and its price, worked out once per plan.

        **What each is worth on its own date, stated once**
        (task#4582): the lines the card's books hold
        (:func:`~._cash_steps.card_lines`), which a day nets and lists, the
        money they bring into the card
        (:func:`~._card_credits._planned_credits`) and the card's books
        (:func:`~._card_books.card_books`) all read this.  A day's net priced the
        day's group and the next two readers each item again until then, agreeing
        only because ``sum_projected`` was additive over groups.  Each price is the
        plan's one answer for the item (:attr:`deltas`, ruling#4568), which
        the budget clock files by paycheck instead
        (:func:`~._item_cash.item_moves`).
        """
        return tuple(
            OwnDatedItem(item=item, day=day, net=self.deltas[item])
            for day, items in self.on_their_dates.items()
            for item in items
        )

    @cached_property
    def landing(self) -> "tuple[HeldItem, ...]":
        """Every item of :attr:`by_day`, priced, on the day it lands."""
        return tuple(
            HeldItem(item=item, held_from=lands_on, net=self.deltas[item])
            for lands_on, items in self.by_day.items()
            for item in items
        )

    @cached_property
    def held(self) -> "tuple[HeldItem, ...]":
        """Every priced item and the day the running total takes it in, listed once per plan.

        The items the running total steps on, one at a time: those of
        :attr:`by_day` on the day each lands, then those of
        :attr:`priced_on_their_dates` on the day each counts from, each at the
        plan's one price (:attr:`deltas`), so a reader listing the plan's
        money by the day the balance holds it reads the days and figures the
        balance does.  The money into a card its payment rule reads
        (:func:`~._card_credits._planned_credits`) and the charges on it
        (:func:`~._card_cycle_doors.card_charges_in`) are this list, each by its
        sign.  A card's worked-out payments are not here, as they are not in
        :attr:`by_day`.
        """
        own_dated = (
            HeldItem(item=priced.item, held_from=priced.day, net=priced.net)
            for priced in self.priced_on_their_dates
        )
        return (*self.landing, *own_dated)

    @cached_property
    def worked_out_deltas(self) -> "dict[_PlanItem, Decimal]":
        """What each of the card's worked-out payments moves it by, asked after assembly.

        The figures :attr:`deltas` leaves out, through the same door: each
        to-side leg's price is the read pass's card payments
        (``AmountBasis.card_payments``), worked out off the card's assembled
        fold.  Asked only by a reader of the assembled fold (the period view,
        :func:`~._item_cash.item_moves`), never during the assembly, which would
        have the card's fold ask itself.  ``{}`` off a card.

        Raises:
            AmountUnresolvable: From the amount model, as :attr:`deltas`.
        """
        return planned_deltas([row.side for row in self.worked_out], self.basis)

    @cached_property
    def assembled_deltas(self) -> "dict[_PlanItem, Decimal]":
        """What every item of :attr:`rows` moves the account by, read after the assembly.

        :attr:`deltas` with :attr:`worked_out_deltas`, so the period view
        (:func:`~._item_cash.item_moves`) reads every item of the plan from one
        map.  Asked only after the assembly, as :attr:`worked_out_deltas` is.

        Raises:
            AmountUnresolvable: From the amount model, as :attr:`deltas`.
        """
        return {**self.deltas, **self.worked_out_deltas}


def _cash_plan(
    account: Account, ctx: "BalanceContext", walk: CashLedgerWalk,
) -> _CashPlan:
    """Load the account's plan and key each row onto the day it lands on.

    The PLANNED tier's load, and the reason it lives in this READER rather than
    in the clock-free leaf: a plan's effective date is a function of the pass's day
    (ruling R-G), exactly as the loan plan's is (plan step C6a).

    **Where a planned row lands.**  Its nominal day is :func:`counted_day`'s, the
    day the analytics calendar draws it on too (task#2959): the shared
    :meth:`~app.services.pay_calendar.DerivedPeriod.attribution_day` -- the day
    its money moves (:mod:`app.utils.money_day`), falling back to its pay period's
    ``start_date``, clamped into that period's span -- or, on a card, the item's
    own date, which can fall outside its paycheck
    (:func:`dated_on_a_card`).  Unless a card counts the
    item from that day whatever day is read (:func:`own_day_on_a_card`), the
    day is then clamped UP to ``as_of + 1``
    (:func:`app.utils.plan_landing.landing_day`, the one statement of the rule
    every reader placing a plan calls): a plan cannot have already happened, so
    an overdue bill moves forward rather than being absorbed by the next
    assertion's reset.
    Rejected at the ruling: landing it on its nominal date, which on real data
    (one re-anchor every 2.3 days on Checking) silently deletes nearly every
    unpaid past-due bill within days of its being entered.  ruling#2926 takes
    that landing for a card, where a true-up is taken to hold what is dated by it.

    **A movement IN FLIGHT lands on ``max(the day it happened, as_of + 1)``**
    (ruling **R-BAL77**): money already spent and not yet seen to leave, with
    no due date and no period to clamp into, held from tomorrow and never
    from before it was made.  Its BUDGET column stays its parent's.

    **A purchase being tried lands on its own day, today too** (step#7085).  R-G moves
    a plan because it has not happened; this is what the account holds if it had.  With
    $40.00 in checking today and pay coming tomorrow, $60.00 spent today moved to
    tomorrow read as fine on both days, where checking is $20.00 short today.

    **What is unpaid is the read pass's one answer** (:func:`~._unpaid.unpaid`,
    step#5219): the account's side of each item, which says its due date and the
    paycheck it was planned for, on the pass's derived calendar.  A transfer is one
    item with a side on each account, so both land where it is filed.  Until then this
    loaded the account's own rows and its transfers by a query of its own.

    **This is the EXPOSED order for balance finding N-358, and saying which
    order a caller has is the whole of its exposure.**  The calendar is derived
    before the rows are loaded, so under ``READ COMMITTED`` a payday appended
    between the two leaves rows filed in a period the calendar never saw -- and
    the rolling top-up appends exactly that way, mid-render, on ``/grid`` and
    ``/dashboard``.  What holds today is a MEASUREMENT rather than a
    guarantee: recording the request behind every :func:`~._cash_fold.assembled_fold` across
    the whole suite on 2026-08-27 gave **2,206 dispatched-request assemblies
    over 22 distinct endpoints, every one of them a GET**, and a GET holds one
    snapshot between :func:`~app.db_transaction.write_transaction` blocks.  Two
    limits on that, both real.  It is a census of what RAN, so it cannot say
    what does not run.  And it counted assemblies REACHED THROUGH A REQUEST --
    the suite calls this door directly too, and those are not in the figure --
    so the supporting fact for "no other caller" is a different one:
    ``grep -rl balance_at scripts/`` is empty, so no CLI door reaches the seam
    at all.  ``balance:X-i5`` is what turns the measurement into a guarantee.

    **The load is separate from the reduction, and that is plan step X-c1's
    doing.**  The rows are kept, not just their per-day totals, because the
    period view reduces the SAME rows a second way -- by the budget column they
    were attributed to -- and re-loading them for that would be two answers to
    "what is in this account's plan" a day apart from each other.

    **What it reads of the WALK is one date, and only on a card.**  The walk was
    an argument once before, for a projected envelope's reservation, which had to
    know which of its purchases a declared balance already contained.  Ruling
    **R-FM** dissolved that (plan step X-f3b): a purchase carrying a recorded
    posting day is a cash movement of its OWN in the walk, so the reservation asks
    the purchase, and no row's WORTH reads the walk.  What a card's row needs is
    WHEN: the day the books opened, because a row dated by then is already inside
    the opening equity (ruling **R-HG**) and moves nothing, or for a purchase nobody
    has seen post counts from the day after (:meth:`OwnDay.on_books_from`).  The plan
    carries it (:attr:`_CashPlan.card_opened_on`).

    Args:
        account: The account whose plan to load.
        ctx: The read pass: what is unpaid, the basis it is priced through, and
            the day ruling R-G clamps a landing day up from.
        walk: The account's walk, the same one the fold replays.

    Returns:
        The account's :class:`_CashPlan`; its ``rows`` and ``by_day`` are empty
        for an account with no plan, and it carries the pass's basis either way
        so the record is self-describing.

    Raises:
        RuntimeError: One of the owner's unpaid rows names a pay period the pass's
            calendar does not hold
            (:meth:`~app.services.pay_calendar.PayCalendar.require_period`).
    """
    basis, as_of, calendar = ctx.amounts(), ctx.as_of, ctx.calendar()
    card_opened_on = walk.opening.opened_on if is_revolving(account) else None
    rows = [
        *unpaid(ctx).on(account.id), *on_its_way(account.id, basis.scenario_id),
    ]
    if ctx.tried is not None and ctx.tried.account.id == account.id:
        rows.append(ctx.tried)
    if not rows:
        return _CashPlan(
            rows=[], by_day={}, basis=basis, worked_out=[], on_their_dates={},
            card_opened_on=card_opened_on, deltas={},
        )

    by_day: "dict[date, list[_PlanItem]]" = defaultdict(list)
    on_their_dates: "dict[date, list[_PlanItem]]" = defaultdict(list)
    worked_out: "list[_WorkedOutRow]" = []
    priced: "list[_PlanItem]" = []
    for item in rows:
        counted = counted_day(item, calendar, card_opened_on)
        if _is_worked_out(item):
            worked_out.append(_WorkedOutRow(
                item, counted.day, landing_day(counted.day, as_of),
            ))
            continue
        priced.append(item)
        if counted.own is not None:
            if counted.own.moves:
                on_their_dates[counted.own.day].append(item)
            continue
        spent = isinstance(item, TriedPurchase)
        by_day[counted.day if spent else landing_day(counted.day, as_of)].append(item)
    return _CashPlan(
        rows=rows, by_day=dict(by_day), basis=basis, worked_out=worked_out,
        on_their_dates=dict(on_their_dates), card_opened_on=card_opened_on,
        deltas=planned_deltas(priced, basis),
    )


@dataclass(frozen=True)
class CountedDay:
    """The day a plan item counts from on its own account, before ruling R-G's floor.

    Attributes:
        day: On a card, the day the item is dated (:func:`dated_on_a_card`,
            ruling#2926 and ruling#4823); off a card, its paycheck's
            attribution day (:func:`_planned_day`).
        own: The :class:`OwnDay` where a card counts the item from its own date
            whatever day is read, which ruling R-G never floors, and whose day is
            :attr:`day` but for a purchase dated by the books' opening, else ``None``:
            the fold then floors :attr:`day` to the reader's tomorrow
            (:func:`app.utils.plan_landing.landing_day`).
    """

    day: date
    own: "OwnDay | None"


def counted_day(
    item: _DatedItem, calendar: PayCalendar, card_opened_on: "date | None",
) -> CountedDay:
    """Return the day *item* counts from on its own account, before ruling R-G's floor.

    **The one answer to "which day is this item on"** (task#2959), for
    the fold's plan load (:func:`_cash_plan`), which steps the balance there, and
    the analytics calendar (:func:`~._plan_item_day.plan_item_day`), which draws
    the item there.  The calendar placed every item on its paycheck's clamp, so a
    row on a card dated outside its paycheck was drawn on one day while the card
    stepped on another: $800.00 bought Jan 14 with its row in the Jan 16
    paycheck was drawn Jan 16 with the card owing it from Jan 14.

    On a card (*card_opened_on* given) every item is on the day it is dated
    (:func:`dated_on_a_card`), the card's worked-out payment among them
    (ruling#4823), and the card counts some from that day whatever day is read
    (:func:`own_day_on_a_card`); every item off a card is on its paycheck's
    attribution day.  So a transfer into the card dated outside its paycheck is on
    its own date on the card and inside its paycheck on checking, whose clamp is
    its rule for every row: $200 dated Feb 6 in the Jan 16 to Jan 29 paycheck,
    read on Jan 20, lands on the card on Feb 6, where its paycheck's clamp landed
    it on Jan 29 and put it inside the Feb 5 statement it is dated after.

    **Marked or not**: the rule reads the item's dates, never its status, so a
    reader drawing a settled row asks it too.  A settled row's money is replayed
    on the day it was recorded, which can differ (a bill on the card marked
    before its date records today); the calendar draws it on this day
    nonetheless (ruling#4575), and that gap is finding N-58's, as it is on
    every account.

    Args:
        item: A plan item, or a settled row the calendar draws.
        calendar: The owner's pay calendar.
        card_opened_on: The day the item's card's books opened, or ``None`` off a card.

    Returns:
        The :class:`CountedDay`.

    Raises:
        RuntimeError: An item on its paycheck's day names a pay period
            *calendar* does not hold (:func:`_planned_day`).
    """
    if card_opened_on is None:
        return CountedDay(day=_planned_day(item, calendar), own=None)
    return CountedDay(
        day=dated_on_a_card(item, calendar),
        own=own_day_on_a_card(item, card_opened_on),
    )


def _own_date(item: _DatedItem) -> "date | None":
    """Return the date a plan item on a card carries as its own, or ``None``.

    The DATE half of :func:`own_day_on_a_card`, whose bullets say why each kind
    has the date it has: a row and a dated transfer their ``due_date``, a swipe or
    a refund in flight the day it happened, a purchase being tried the day it would be
    bought, and an envelope's unspent budget and an
    undated transfer none.  A row or transfer of a definition always shows a day
    (:attr:`~app.models._due_date.DueDatedMixin.due_date`), so the ``None`` date is an
    ad-hoc transfer's.
    What the fold adds is that a transfer not marked paid is not counted from it; the
    reconcile tick asks only the date (:func:`tick_day_on_a_card`).

    Args:
        item: A plan item on a card.

    Returns:
        That date, or ``None`` where the item has none of its own.
    """
    bought_on = _bought_on(item)
    if bought_on is not None:
        return bought_on
    due_date, tracks_purchases = (
        (item.item.days.due_date, item.item.tracks_purchases)
        if isinstance(item, UnpaidSide) else (item.due_date, item.tracks_purchases)
    )
    return None if tracks_purchases else due_date


def dated_on_a_card(item: _DatedItem, calendar: PayCalendar) -> date:
    """Return the day a plan item on a card is dated: its own date, or its paycheck's.

    **The one answer to which day money on a card counts from by its row**
    (task#4588, ruling#4823: one date, read everywhere, planned or
    marked): the fold's plan load and the analytics calendar
    (:func:`counted_day`), the card rule's planned credits
    (:func:`~._card_credits._planned_credits`) and its worked-out payments, in
    the plan or outside it, and the Recurring page's next payment
    (:class:`~._card_payment.CardPayments`).  The date the row carries
    (:func:`_own_date`), unclamped, so money dated outside its paycheck is dated
    there; only an item with no date of its own, an undated transfer or an
    envelope's unspent budget, takes its paycheck's day (:func:`_planned_day`).
    A recorded credit is dated by the earlier of its row's date and the day it
    moved (:func:`~._card_credits._recorded_credit_date`), so marking a payment
    on the day it was dated moves nothing.

    The rule read its worked-out payments, and a recorded credit, at its
    paycheck's clamp until task#4588, and its other planned credits at
    their own dates: $800 bought Jan 3, closed Jan 5, due Jan 27, the minimum on each due
    date, and $200 into the card dated Jan 3 in the Jan 16 paycheck.
    Unmarked, the Jan 5 statement held $600.00 and Jan 27's row asked $25.00;
    marked as moved Jan 6, it counted from Jan 6, after the close, and they
    read $800.00 and $0.00.

    Args:
        item: A plan item on a card, or a settled row a reader draws there.
        calendar: The owner's pay calendar.

    Returns:
        The day.

    Raises:
        RuntimeError: An item with no date of its own names a pay period
            *calendar* does not hold (:func:`_planned_day`).
    """
    own = _own_date(item)
    return own if own is not None else _planned_day(item, calendar)


@dataclass(frozen=True)
class OwnDay:
    """The day a card dates a plan item by itself (ruling#2926).

    Attributes:
        day: That day (:func:`own_day_on_a_card`).
        moves: Whether the card's books hold it (``books_hold``).  ``False`` for
            a day by the books' opening, which already holds the money, so the
            item moves nothing.
    """

    day: date
    moves: bool

    @classmethod
    def on_books_from(
        cls, item: _DatedItem, day: "date | None", opened_on: date,
    ) -> "OwnDay | None":
        """Return *day* as books opening on *opened_on* count *item* from it, or ``None``.

        **A purchase nobody has seen post counts from the books' first day where it
        was made by their opening** (ruling#5060): the opening balance is one
        its owner typed, so it is taken to leave the purchase out as every later one
        is, and the day after is the first the books can hold it.  A card added Jan
        20 owing $250 with $55 bought that day owes $250 on Jan 20 and $305 from Jan
        21.  Anything else dated by then is inside the opening and moves nothing.

        Args:
            item: The item on the card.
            day: The day it is dated, or ``None`` where it has none.
            opened_on: The day the card's books opened.

        Returns:
            The :class:`OwnDay`, or ``None`` for no day.
        """
        if day is None:
            return None
        if _bought_on(item) is not None:
            return cls(purchase_day_on_a_card(day, opened_on), moves=True)
        return cls(day, books_hold(opened_on, day))


def purchase_day_on_a_card(made_on: date, opened_on: date) -> date:
    """Return the day a card counts a purchase made on *made_on* from.

    The day it was made, or the books' first day where it was made by their opening
    (ruling#5060, :meth:`OwnDay.on_books_from`).  A tick records it (task#2958), so the
    edit that puts a ticked purchase's date right asks it again
    (``entry_service._details.day_with_a_new_date``).

    Args:
        made_on: The day it was made.
        opened_on: The day the card's books opened (:func:`card_books_open_on`).

    Returns:
        That day.
    """
    return max(made_on, first_movement_day(opened_on))


def own_day_on_a_card(item: _DatedItem, opened_on: date) -> "OwnDay | None":
    """Return the day a card counts *item* from by itself, or ``None`` for R-G's.

    The fold's answer (:func:`counted_day`), ruling#2926, item by item:

    * **A dated row counts from its own date**, never its paycheck's clamp
      (:meth:`~app.services.pay_calendar.DerivedPeriod.attribution_day`), because
      the date decides the statement, the due date and the interest
      (ruling#2910).  Bought Jan 14 with the row in Jan 16's paycheck, the clamp would
      read Jan 16 and pay it a paycheck late.  The grid's two clocks already carry
      a row whose money falls outside its column (``period_timing``).
    * **A swipe or a refund in flight counts from the day it happened**
      (ruling#2910 and ruling#5044), and no balance typed since is taken to hold it
      (ruling#5060; :attr:`OwnDatedItem.counts_on_top`): a card company's
      balance leaves a pending charge out.  $250 typed Jan 20 and $55 bought by
      then owes $305 from Jan 20.  A tick on the card's reconcile panel puts it
      inside the balance ticked, that one alone, and keeps this day
      (:func:`tick_day_on_a_card`); a posting day typed or matched puts it where
      every recorded movement of that day is (ruling R-FL).  The cost: a purchase
      the typed balance did hold is counted twice until it is ticked.
      Bought by the day the card's books opened, it counts from the day after
      (:meth:`OwnDay.on_books_from`).  A purchase being tried is counted the same way.
    * **An envelope's unspent budget keeps R-G**, decided under R-BAL207: money not
      yet spent has no day it was spent on, so a true-up cannot hold it.  Its swipes
      are the in-flight items above.  The cost: left open past its paycheck, the
      unspent budget lands tomorrow on each read, so it moves to a later statement
      and a later payment row until the envelope is closed.
    * **A payment into the card keeps R-G until it is marked paid** (ruling#6503,
      ruling#6516), so it is inside no balance typed for the card, whatever its date.
      It lands on its own date floored to tomorrow (:func:`dated_on_a_card`,
      ruling#4823), and checking's leg on its paycheck's clamp of that date floored
      to tomorrow, checking's rule for every row: so the two land together where it
      is dated inside its paycheck, and apart where it is dated outside it, until
      both days have passed.  $200 dated Jan 3 in the Jan 16 paycheck, read Jan 7,
      reaches the card on Jan 8 and leaves checking on Jan 16.  *Until step#6528 a
      balance typed on or after its date was taken to hold it, unasked*
      (ruling#2963): checking $1,000, the card owing $800, $300 planned Jan 16 and
      never sent, $800 typed Jan 17, and the card forgot the $300 while checking
      still had it to leave, so checking ended at -$100 where $200 is right.  Whether
      the balance holds it is the owner's to say as he types it, and a payment it
      holds is marked paid in the same save.

    A tick on the card's reconcile panel records the same day for a row or a
    purchase (:func:`tick_day_on_a_card`), so ticking one moves nothing (ruling#2926,
    "marked or not").  It recorded the statement's day before, which moved $800
    dated Jan 3 off the Jan 5 statement once it was ticked on the Jan 20 one.

    Args:
        item: A plan item on a card, or a purchase in flight as it is stored.
        opened_on: The day the card's books opened.

    Returns:
        The :class:`OwnDay`, or ``None`` where the card lands it by ruling R-G.
    """
    if is_a_transfers_side(item):
        return None
    return OwnDay.on_books_from(item, _own_date(item), opened_on)


def card_books_open_on(account: Account) -> "date | None":
    """Return the day *account*'s books opened where it is a card, or ``None`` off a card.

    What :func:`tick_day_on_a_card` grades a date by.  Read apart from it so a
    reader dating many items on one card reads the opening once.

    Args:
        account: The account an item is on.

    Returns:
        The card's opening day, or ``None`` where *account* is no card.
    """
    if not is_revolving(account):
        return None
    return account_opening_fact(account.id).opened_on


def tick_day_on_a_card(
    item: PlanItem | Share, *, opened_on: date,
) -> "date | None":
    """Return the day a card dates *item* by itself, or ``None`` where it has none.

    What the card's reconcile panel offers *item* by and a tick on it records
    (task#2958; ruling#3046 for a payment into the card, on both accounts),
    and the day a payment into the card marked from its paying account keeps on
    the card (ruling#4906; ``money_moved.own_date_on_a_card``, asked here for one).
    The item's own date (:func:`_own_date`), so the panel offers nothing a
    statement before that date could not show, and records for each item the
    fold counts from its own date the day it counts it from, ticked or not.  A
    payment into the card is the one kind its tick moves: still to leave until then
    (:func:`own_day_on_a_card`), it is recorded on its own date.  A transfer dated
    Jan 20 in a paycheck ending Jan 15 is not offered on a Jan 18 true-up, where its
    paycheck's last day offered it and the tick recorded Jan 18.

    **A worked-out payment is dated by its own date too** (:func:`dated_on_a_card`,
    ruling#4823), the day that prices it: its repeat gives its row one.  Its tick
    moves the card, as the statement's day did: $800 owed from Jan 3, the
    bank taking $500 of the Jan 16 payoff row, the card trued up to $300 on Jan
    20; ticked with $500 typed, the card owes $300 from Jan 16, where the
    statement's day left it owing $800 Jan 16-19.  It was dated by its paycheck's
    clamp of that date until task#4588, which a tick then recorded, so a row
    dated outside its paycheck moved when ticked.

    Args:
        item: A plan item on a card, a worked-out payment's leg and a purchase
            on its way among them.
        opened_on: The day the card's books opened (:func:`card_books_open_on`).

    Returns:
        That day, or ``None`` where the card has no date of the item's own (an
        envelope's unspent budget and an undated transfer), and where its date is by
        the card's books' opening, on which nothing can be recorded, but for a
        purchase, which counts from the day after it.
    """
    if isinstance(item, TransferLeg):
        return own_date_on_a_card(item.due_date, opened_on)
    own = OwnDay.on_books_from(item, _own_date(item), opened_on)
    return own.day if own is not None and own.moves else None


def _paycheck_of(item: PlanItem | UnpaidSide, calendar: PayCalendar) -> DerivedPeriod:
    """Return the paycheck *item* was planned for, which is where a row is filed.

    Never the one an unpaid item is in (``now_in``): an item that waits past its
    paycheck keeps the day its own paycheck gives it (step#6533).
    """
    if isinstance(item, UnpaidSide):
        return item.item.paychecks.planned_for
    return calendar.require_period(FiledRow.for_row(parent_of(item)))


def _planned_day(item: _DatedItem, calendar: PayCalendar) -> date:
    """Return the day *item* is dated, before ruling R-G's clamp.

    The day its money moves (:mod:`app.utils.money_day`), held inside the paycheck it was
    planned for: a bill due on Saturday, May 1 comes out on Monday, May 3
    (ruling#7743), and the balance falls that day.  A movement in
    flight, and a purchase being tried, has no due date and no attribution clamp, so it
    is dated the day it was bought (ruling **R-BAL77**).  **One statement**, for the
    clamp above and, on a card, for an item with no date of its own
    (:func:`dated_on_a_card`):
    every other item on a card is dated by its own date, which can fall outside
    its paycheck.

    Args:
        item: A plan item.
        calendar: The owner's pay calendar.

    Returns:
        The day it is dated.

    Raises:
        RuntimeError: Its parent names a pay period *calendar* does not hold.
    """
    bought_on = _bought_on(item)
    if bought_on is not None:
        return bought_on
    money_day = (
        item.item.days.money_day if isinstance(item, UnpaidSide)
        else money_day_of(parent_of(item))
    )
    return _paycheck_of(item, calendar).attribution_day(money_day)


def _is_worked_out(item: _PlanItem) -> bool:
    """Return whether *item* is the card's side of its worked-out payment.

    Only the to-side: checking's leg is an ordinary plan item that asks the
    amount model, which asks the card's fold, so the one answer is the card's
    and the assembly of the card never asks itself.

    Args:
        item: A plan item.

    Returns:
        ``True`` for the to-side leg of a transfer the card rule prices.
    """
    return (
        is_a_transfers_side(item)
        and item.is_income
        and transfer_amount_rule(item.plan.transfer) is AmountRule.CARD_PAYMENT
    )


def planned_steps(plan: _CashPlan) -> "list[BalanceStep]":
    """Return the plan as steps of the running total, each item on the day it LANDS.

    The PLANNED tier, split from its load (:func:`_cash_plan`) so its readers share one
    valuation.

    **What a planned item is WORTH is not re-implemented here.**  Each step is the amount
    model's one answer for the item (:attr:`_CashPlan.deltas`,
    :func:`~app.services.cash_ledger.planned_deltas`), which carries the entries-aware
    reservation for an envelope expense.  The same figures are what
    :func:`~._item_cash.item_moves` adds up by pay period, so the two groupings reconcile to
    the cent by construction: each item is priced once (ruling#4568), where
    ``sum_projected`` priced every group apart, once per day here and again per period
    there, until task#4541.

    **The reservation reads no clock, and that is the whole of finding N-39's
    resolution.**  This tier once passed *as_of* as the reservation's
    entry-date window, so an entry dated after the reader's now could not reduce
    the reservation early -- a deliberate pick between the two answers the three
    shipping producers gave (the scalar windowed, the grid and the daily ramp did
    not).  Ruling R-M closed the fork at the SOURCE rather than picking a winner:
    plan step X-c0 refuses ``entry_date > display_today()`` at both write doors,
    after which the window could drop nothing, and plan step X-c2c1 deleted it.
    So a planned row's WORTH is now a function of the row alone and *as_of*
    survives in this tier for exactly one job -- ruling R-G's clamp, which
    :func:`_cash_plan` applied when it keyed the items by day.

    Args:
        plan: The account's :class:`_CashPlan`, already keyed onto the day each
            row lands on (ruling R-G's clamp, applied at load).

    Returns:
        One step per item of :attr:`_CashPlan.by_day`, valued as signed
        income-minus-expense, a :attr:`~_CashPlan.deltas` figure of ``$0.00`` among them.
        ``[]`` for an account with no plan.  A card's rows on their own dates are
        not in them (:attr:`_CashPlan.priced_on_their_dates`), nor are its worked-out
        payments (:meth:`~._card_payment.CardPayments.steps`).
    """
    return [
        BalanceStep(held.held_from, held.net, held.item) for held in plan.landing
    ]
