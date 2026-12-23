"""Balance-at-T seam -- the cash fold's PLANNED tier: what is still to happen.

The still-Projected rows of one account, loaded once and keyed onto the day each
lands on and priced once (:func:`_cash_plan`), and what each landing day is
worth (:func:`_planned_day_nets`).  :mod:`._cash_fold` merges those nets into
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
its own date, whichever day the reader looks, and :func:`_day_it_counts_from` names
what keeps R-G and why.  Checking and every other account land exactly as they did.

**Counting from a date and being inside a balance typed after it are two answers**
(ruling#5060).  A bill is inside the first balance typed from its date; a
purchase the bank has not been seen to take is inside none until it is ticked or
its posting day recorded (:attr:`OwnDatedItem.counts_on_top`).

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services.account_projection import is_revolving
from app.services.cash_ledger import (
    AmountRule,
    CashLedgerWalk,
    InFlightMovement,
    AmountBasis,
    StatementCoverage,
    account_opening_fact,
    planned_cash_rows,
    planned_deltas,
    transfer_amount_rule,
)
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.transfer_legs import PlanItem, PlanParent, TransferLeg, parent_of
from app.utils.books_boundary import books_hold, first_movement_day
from app.utils.money import ZERO
from app.utils.plan_landing import landing_day

_PlanItem = Transaction | TransferLeg | InFlightMovement  # one plan item


@dataclass(frozen=True)
class _WorkedOutRow:
    """A card's worked-out payment still in the plan, and its two days.

    Attributes:
        leg: The to-side :class:`~app.services.transfer_legs.TransferLeg`, on
            the card.
        dated_on: The day the payment is dated (:func:`dated_on_a_card`).
        lands_on: The day its money joins the card's running total: *dated_on*
            clamped up to the reader's tomorrow (ruling R-G).
    """

    leg: TransferLeg
    dated_on: date
    lands_on: date


@dataclass(frozen=True)
class OwnDatedItem:
    """A plan item a card counts from its own date, with that day and its price.

    One element of the ONE priced list (:attr:`_CashPlan.priced_on_their_dates`)
    every reader of such an item reads, and what the seam hands the worked-out
    ledger (:func:`~._card_books.card_books`).

    Attributes:
        item: A still-Projected row, the card's side of a transfer, or a
            purchase in flight.
        day: The day the card counts it from (:func:`_day_it_counts_from`).
        net: What it moves the card by, signed into the account: negative for
            a purchase, positive for a payment or a refund.
    """

    item: _PlanItem
    day: date
    net: Decimal

    @property
    def booked_under(self) -> PlanItem:
        """The plan item the ledger books it under: itself, or a purchase's envelope.

        What a recorded movement's ledger lines take as their parent
        (``ledger_lines.purchase_target``), so the item's counter is the one its
        movement takes once recorded: a row's category, a leg's Transfers in
        transit, a purchase's envelope's category (task#4583).
        """
        if isinstance(self.item, InFlightMovement):
            return self.item.parent
        return self.item

    @property
    def parent(self) -> PlanParent:
        """The row the item is filed as: itself, a leg's transfer, a purchase's envelope."""
        return parent_of(self.booked_under)

    @property
    def counts_on_top(self) -> bool:
        """Whether it counts on top of a balance typed after its day (ruling#5060).

        True for a purchase or a refund the bank has not been seen to take, which no
        balance typed for the card is taken to hold until it is ticked or its
        posting day recorded; it is then a recorded movement and no plan item.
        False for a bill on the card and a payment into it, which a balance typed
        on or after their day holds, marked or not (ruling#2926, ruling#2963).
        """
        return isinstance(self.item, InFlightMovement)

    @property
    def after_balance_id(self) -> int | None:
        """The last balance typed for the card that the item is not in, or ``None``.

        A payment into the card that came after one
        (:attr:`~app.services.transfer_legs.TransferLeg.after_balance_id`); ``None``
        for everything else.
        """
        if isinstance(self.item, TransferLeg):
            return self.item.after_balance_id
        return None


@dataclass(frozen=True)
class HeldItem:
    """A priced plan item and the day the account's running total takes it in.

    One element of :attr:`_CashPlan.held`.

    Attributes:
        item: A still-Projected row, the account's side of a transfer, or a
            purchase in flight; never a card's worked-out payment, which is
            priced off this very running total.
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
        rows: What :func:`~app.services.cash_ledger.planned_cash_rows` loads,
            unwindowed: every still-Projected contributing row of the
            account's OWN, one
            :class:`~app.services.transfer_legs.TransferLeg` per
            still-projected transfer the account is on (ruling
            **R-BAL13**), and one
            :class:`~app.services.cash_ledger.InFlightMovement` per un-dated
            purchase on the account (ruling **R-BAL77**).
        by_day: The same items keyed by the day each LANDS on (ruling R-G's
            clamp; a movement in flight's floor is the day it happened) --
            the cash clock.  Empty when the account has no plan.  **A card's
            worked-out payments are NOT here** (plan step ``credit_card:CC-6``):
            their price is worked out off this very running total, so valuing
            them with the rest would have the assembly ask itself.  **Nor are
            the rows in** :attr:`on_their_dates`.
        on_their_dates: A card's rows that count from their own dates, keyed by
            that date (ruling#2926; :func:`_day_it_counts_from`).  Apart
            from :attr:`by_day` because they are what the books hold rather than
            what is still to happen: they join the recorded steps
            (:func:`~._cash_fold._recorded_steps`), and a true-up includes them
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
            day (:func:`_planned_day_nets`), by own date
            (:attr:`priced_on_their_dates`), by pay period
            (:func:`~._item_cash.item_cash`) and the card's credits
            (:func:`~._card_credits._planned_credits`) -- adds up the same
            figures (ruling#4568).  Every item of :attr:`rows` but the
            card's worked-out payments, whose price is worked out off this
            very running total.
        card: The two days a card dates its items by (:class:`CardDates`), read
            off this account's walk once, or ``None`` off a card.  Carried so a
            reader drawing a card's item, settled or not, asks the same days the
            fold asked (:func:`~._plan_item_day.plan_item_day`,
            task#2959) rather than deriving them a second time.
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
    card: "CardDates | None"
    deltas: "dict[_PlanItem, Decimal]"

    @cached_property
    def priced_on_their_dates(self) -> "tuple[OwnDatedItem, ...]":
        """Each of :attr:`on_their_dates` with its day and its price, worked out once per plan.

        **What each is worth on its own date, stated once**
        (task#4582): what a day's items net to (:attr:`nets_on_their_dates`),
        what each is on a day (:func:`~._assertions.lines_on`), the
        money they bring into the card
        (:func:`~._card_credits._planned_credits`) and the card's books
        (:func:`~._card_books.card_books`) all read this.  The first priced a
        day's group and the next two each item again until then, agreeing only
        because ``sum_projected`` was additive over groups.  Each price is the
        plan's one answer for the item (:attr:`deltas`, ruling#4568), which
        the budget clock files by paycheck instead
        (:func:`~._item_cash.item_cash`).
        """
        return tuple(
            OwnDatedItem(item=item, day=day, net=self.deltas[item])
            for day, items in self.on_their_dates.items()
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
        (:func:`~._card_charges.card_charges_in`) are this list, each by its
        sign.  A card's worked-out payments are not here, as they are not in
        :attr:`by_day`.
        """
        landing = (
            HeldItem(item=item, held_from=lands_on, net=self.deltas[item])
            for lands_on, items in self.by_day.items()
            for item in items
        )
        own_dated = (
            HeldItem(item=priced.item, held_from=priced.day, net=priced.net)
            for priced in self.priced_on_their_dates
        )
        return (*landing, *own_dated)

    @property
    def card_items(self) -> "tuple[OwnDatedItem, ...] | None":
        """:attr:`priced_on_their_dates` on a card, ``None`` off one: what the replay asks for.

        :func:`~._assertions.assertion_corrections` must be told whether the account
        is a card, which an empty tuple does not say.
        """
        return None if self.card is None else self.priced_on_their_dates

    @cached_property
    def nets_on_their_dates(self) -> "dict[date, Decimal]":
        """``{day: net}`` over :attr:`priced_on_their_dates`, one entry per day holding an item."""
        nets: "dict[date, Decimal]" = {}
        for priced in self.priced_on_their_dates:
            nets[priced.day] = nets.get(priced.day, ZERO) + priced.net
        return nets

    @cached_property
    def worked_out_deltas(self) -> "dict[_PlanItem, Decimal]":
        """What each of the card's worked-out payments moves it by, asked after assembly.

        The figures :attr:`deltas` leaves out, through the same door: each
        to-side leg's price is the read pass's card payments
        (``AmountBasis.card_payments``), worked out off the card's assembled
        fold.  Asked only by a reader of the assembled fold (the period view,
        :func:`~._item_cash.item_cash`), never during the assembly, which would
        have the card's fold ask itself.  ``{}`` off a card.

        Raises:
            AmountUnresolvable: From the amount model, as :attr:`deltas`.
        """
        return planned_deltas([row.leg for row in self.worked_out], self.basis)

    @cached_property
    def assembled_deltas(self) -> "dict[_PlanItem, Decimal]":
        """What every item of :attr:`rows` moves the account by, read after the assembly.

        :attr:`deltas` with :attr:`worked_out_deltas`, so the period view
        (:func:`~._item_cash.item_cash`) reads every item of the plan from one
        map.  Asked only after the assembly, as :attr:`worked_out_deltas` is.

        Raises:
            AmountUnresolvable: From the amount model, as :attr:`deltas`.
        """
        return {**self.deltas, **self.worked_out_deltas}


def _cash_plan(
    account: Account,
    basis: AmountBasis,
    as_of: date,
    calendar: PayCalendar,
    walk: CashLedgerWalk,
) -> _CashPlan:
    """Load the account's plan and key each row onto the day it lands on.

    The PLANNED tier's load, and the reason it lives in this READER rather than
    in the clock-free leaf: a plan's effective date is a function of *as_of*
    (ruling R-G), exactly as the loan plan's is (plan step C6a).

    **Where a planned row lands.**  Its nominal day is :func:`counted_day`'s, the
    day the analytics calendar draws it on too (task#2959): the shared
    :meth:`~app.services.pay_calendar.DerivedPeriod.attribution_day` -- its
    ``due_date``, falling back to its pay period's ``start_date``, clamped into
    that period's span -- or, on a card, the item's own date, which can fall
    outside its paycheck (:func:`dated_on_a_card`).  Unless a card counts the
    item from that day whatever day is read (:func:`_day_it_counts_from`), the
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

    **A transfer LEG lands where its PARENT is filed** (plan step **X-bi-6a**).
    The plan holds one :class:`~app.services.transfer_legs.TransferLeg`
    per still-projected transfer the account is on, and the row the calendar
    is asked to place is the parent ``Transfer`` -- its ``pay_period_id`` and
    ``due_date`` are the leg's, and
    :meth:`~app.services.pay_calendar.FiledRow.for_row` already takes a
    transfer.  Under Transfer Invariant 3 that was the day the shadow row this
    leg replaced landed on; where a pair had drifted, the parent's day won,
    which is ruling **R-JA**'s direction.

    **The SPAN it clamps against is DERIVED, since pay-calendar plan step
    C4-a-1**, which is why this function takes a calendar -- see
    :meth:`~app.services.pay_calendar.PayCalendar.require_period` -- the ONE
    statement of that rule for every caller placing a stored row.  It read
    ``txn.pay_period`` until then, so the fold
    clamped a projected row against a STORED end while :func:`~._cash_fold.period_balances`
    sampled the very same period at its derived one.

    **This is the EXPOSED order for balance finding N-358, and saying which
    order a caller has is the whole of its exposure.**  The calendar is derived
    before these rows are loaded, so under ``READ COMMITTED`` a payday appended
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

    **What it reads of the WALK is two dates, and only on a card.**  The walk was
    an argument once before, for a projected envelope's reservation, which had to
    know which of its purchases a declared balance already contained.  Ruling
    **R-FM** dissolved that (plan step X-f3b): a purchase carrying a recorded
    posting day is a cash movement of its OWN in the walk, so the reservation asks
    the purchase, and no row's WORTH reads the walk.  What a card's row needs is
    WHEN: the day the books opened, because a row dated by then is already inside
    the opening equity (ruling **R-HG**) and moves nothing, or for a purchase nobody
    has seen post counts from the day after (:meth:`OwnDay.on_books_from`), and the
    card's last true-up (:func:`_stated_through`); the plan carries both
    (:class:`CardDates`).

    Args:
        account: The account whose plan to load.
        basis: The read pass's amount basis, carrying the scenario the rows live
            in and the derivations they are priced through.
        as_of: The reader's NOW -- the floor ruling R-G clamps a landing day up
            to.
        calendar: The OWNER's pay calendar, which each row's span is read
            from (:meth:`~app.services.pay_calendar.PayCalendar.require_period`).
        walk: The account's walk, the same one the fold replays.

    Returns:
        The account's :class:`_CashPlan`; its ``rows`` and ``by_day`` are empty
        for an account with no plan, and it carries the pass's basis either way
        so the record is self-describing.

    Raises:
        RuntimeError: A row names a pay period *calendar* does not hold
            (:meth:`~app.services.pay_calendar.PayCalendar.require_period`).
    """
    card = CardDates.of(walk) if is_revolving(account) else None
    rows = planned_cash_rows(account.id, basis.scenario_id)
    if not rows:
        return _CashPlan(
            rows=[], by_day={}, basis=basis, worked_out=[], on_their_dates={},
            card=card, deltas={},
        )

    by_day: "dict[date, list[_PlanItem]]" = defaultdict(list)
    on_their_dates: "dict[date, list[_PlanItem]]" = defaultdict(list)
    worked_out: "list[_WorkedOutRow]" = []
    priced: "list[_PlanItem]" = []
    for item in rows:
        counted = counted_day(item, calendar, card)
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
        by_day[landing_day(counted.day, as_of)].append(item)
    return _CashPlan(
        rows=rows, by_day=dict(by_day), basis=basis, worked_out=worked_out,
        on_their_dates=dict(on_their_dates), card=card,
        deltas=planned_deltas(priced, basis),
    )


def _stated_through(walk: CashLedgerWalk) -> date:
    """Return the last day a card's balance has been stated for.

    Its latest true-up, read off the walk's order
    (:func:`~app.services.cash_ledger.cash_anchor_facts` loads ascending by
    business date), or the day its books opened where it has none.

    Args:
        walk: The card's walk.

    Returns:
        That day.
    """
    if walk.anchor_facts:
        return walk.anchor_facts[-1].observed_on
    return walk.opening.opened_on


@dataclass(frozen=True)
class CardDates:
    """What a card dates its items by, read off its walk.

    Attributes:
        stated_through: The last day its balance was stated for
            (:func:`_stated_through`), which decides whether a transfer into it
            counts from its own date (:func:`_held_by_a_true_up`).
        opened_on: The day its books opened, by which an item moves nothing, or
            for a purchase the bank has not taken counts from the day after
            (:meth:`OwnDay.on_books_from`).
        balances: Its typed balances in order, by which a payment known to have
            come after one counts (:func:`_day_it_counts_from`).
    """

    stated_through: date
    opened_on: date
    balances: StatementCoverage

    @classmethod
    def of(cls, walk: CashLedgerWalk) -> "CardDates":
        """Return what the card dates its items by, read off *walk*.

        Args:
            walk: The card's walk.

        Returns:
            The :class:`CardDates`.
        """
        return cls(
            stated_through=_stated_through(walk), opened_on=walk.opening.opened_on,
            balances=walk.coverage,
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
    item: _PlanItem, calendar: PayCalendar, card: "CardDates | None",
) -> CountedDay:
    """Return the day *item* counts from on its own account, before ruling R-G's floor.

    **The one answer to "which day is this item on"** (task#2959), for
    the fold's plan load (:func:`_cash_plan`), which steps the balance there, and
    the analytics calendar (:func:`~._plan_item_day.plan_item_day`), which draws
    the item there.  The calendar placed every item on its paycheck's clamp, so a
    row on a card dated outside its paycheck was drawn on one day while the card
    stepped on another: $800.00 bought Jan 14 with its row in the Jan 16
    paycheck was drawn Jan 16 with the card owing it from Jan 14.

    On a card (*card* given) every item is on the day it is dated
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
        card: The item's account's :class:`CardDates`, or ``None`` off a card.

    Returns:
        The :class:`CountedDay`.

    Raises:
        RuntimeError: An item on its paycheck's day names a pay period
            *calendar* does not hold (:func:`_planned_day`).
    """
    if card is None:
        return CountedDay(day=_planned_day(item, calendar), own=None)
    own = None if _is_worked_out(item) else own_day_on_a_card(item, card)
    return CountedDay(day=dated_on_a_card(item, calendar), own=own)


def _own_date(item: "_PlanItem | TransactionEntry") -> "date | None":
    """Return the date a plan item on a card carries as its own, or ``None``.

    The DATE half of :func:`_day_it_counts_from`, whose bullets say why each kind
    has the date it has: a row and a dated transfer their ``due_date``, a swipe or
    a refund in flight the day it happened, and an envelope's unspent budget and an
    undated transfer none.  Every row is dated (``Transaction.due_date`` is NOT
    NULL), so the ``None`` date is a transfer's: an ad-hoc one may carry none.
    What the fold adds is WHEN a transfer starts counting from it; the reconcile
    tick asks only the date (:func:`tick_day_on_a_card`).

    Args:
        item: A plan item on a card, or a purchase in flight as it is stored.

    Returns:
        That date, or ``None`` where the item has none of its own.
    """
    if isinstance(item, (InFlightMovement, TransactionEntry)):
        return item.purchased_on
    if item.due_date is None or item.tracks_purchases:
        return None
    return item.due_date


def dated_on_a_card(item: _PlanItem, calendar: PayCalendar) -> date:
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
    their own dates: $800 bought Jan 3, close 5 due 27, the minimum on each due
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


def _day_it_counts_from(
    item: "_PlanItem | TransactionEntry", card: CardDates,
) -> "date | None":
    """Return the day a plan item on a card counts from, or ``None`` for R-G's.

    ruling#2926, item by item:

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
      (:meth:`OwnDay.on_books_from`).
    * **An envelope's unspent budget keeps R-G**, decided under R-BAL207: money not
      yet spent has no day it was spent on, so a true-up cannot hold it.  Its swipes
      are the in-flight items above.  The cost: left open past its paycheck, the
      unspent budget lands tomorrow on each read, so it moves to a later statement
      and a later payment row until the envelope is closed.
    * **An undated transfer keeps R-G**: it has no date to count from, and its
      ``due_date`` of ``None`` says so.  Only an ad-hoc transfer can be undated
      (``ck_transfers_template_row_needs_due_date``).
    * **A transfer keeps R-G until a true-up is dated on or after its own date**,
      then counts from that date, so that true-up holds it (ruling#2963).
      Until then it lands on its own date floored to tomorrow
      (:func:`dated_on_a_card`, ruling#4823), and checking's leg on its
      paycheck's clamp of that date floored to tomorrow, checking's rule for
      every row: so the two land together where it is dated inside its
      paycheck, and apart where it is dated outside it, until both days have
      passed.  $200 dated Jan 3 in the Jan 16 paycheck, read Jan 7, reaches the
      card on Jan 8 and leaves checking on Jan 16.  Once a balance
      read off the card's website is stated, that balance holds money sent by then,
      marked or not (ruling#2887), so landing the leg again would take it off
      twice: $800 owed, $200 sent Jan 5, $600 stated Jan 10, and the next payment is
      $600 rather than $400.  Checking's leg still lands tomorrow.  The cost: if the $200
      had not really gone, the owner states $800, the row reads $800 and checking
      reads $200 low until he marks the transfer with a later day than the true-up;
      a true-up closes its own day, so money moved later that same day is inside it.
      A tick on the card's reconcile panel records that date on both legs
      (ruling#3046), so ticking such a transfer leaves the card as it was.
    * **A transfer known to have come after a balance is held by none up to it**
      (task#5093; :attr:`~app.models.transfer.Transfer.after_balance_id`), so
      it keeps R-G until a later one is typed, and then counts from its own date or
      that balance's day, the later.  Reached by a payment marked paid after the
      balance and then reverted, which keeps what it says.

    Args:
        item: A plan item on a card, not a worked-out payment, or a purchase in
            flight as it is stored.
        card: What the card dates its items by.

    Returns:
        The day it counts from, or ``None`` where it lands by ruling R-G.
    """
    own = _own_date(item)
    if own is None or not isinstance(item, TransferLeg):
        return own
    after = item.after_balance_id
    if after is None:
        return own if _held_by_a_true_up(own, card.stated_through) else None
    if card.balances.first_after(after, own) is None:
        return None
    return max(own, card.balances.day_of(after))


def _held_by_a_true_up(dated_on: date, stated_through: date) -> bool:
    """Return whether a transfer into a card dated *dated_on* is inside its stated balance.

    ruling#2963, the transfer bullet of :func:`_day_it_counts_from`: a
    balance read off the card's website holds money sent by its day, marked or
    not, so a transfer dated by the card's last true-up counts from its own
    date, inside that figure, and one dated later lands by ruling R-G.  The one
    spelling of that line, for the fold and for a payment a card's statement
    asks to be planned (:meth:`~._card_payment.CardPayments.choices_toward`),
    which on a day already stated would be planned inside that figure.

    Args:
        dated_on: The transfer's own date.
        stated_through: The last day the card's balance was stated for
            (:func:`_stated_through`).

    Returns:
        ``True`` when that statement of the balance already holds it.
    """
    return dated_on <= stated_through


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
        cls,
        item: "_PlanItem | TransactionEntry",
        day: "date | None",
        opened_on: date,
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
        if isinstance(item, (InFlightMovement, TransactionEntry)):
            return cls(max(day, first_movement_day(opened_on)), moves=True)
        return cls(day, books_hold(opened_on, day))


def own_day_on_a_card(
    item: "_PlanItem | TransactionEntry", card: CardDates,
) -> "OwnDay | None":
    """Return the day a card counts *item* from by itself, or ``None`` for R-G's.

    The fold's answer (:func:`counted_day`).  A tick on the card's reconcile panel
    records the same day for everything the fold counts so
    (:func:`tick_day_on_a_card`), so ticking it moves nothing (ruling#2926,
    "marked or not").  It recorded the statement's day before, which moved $800
    dated Jan 3 off the Jan 5 statement once it was ticked on the Jan 20 one.

    Args:
        item: A plan item on a card, not a worked-out payment.
        card: What the card dates its items by.

    Returns:
        The :class:`OwnDay`, or ``None`` where the card lands it by ruling R-G.
    """
    return OwnDay.on_books_from(
        item, _day_it_counts_from(item, card), card.opened_on,
    )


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
    item: "_PlanItem | TransactionEntry", *, opened_on: date,
) -> "date | None":
    """Return the day a card dates *item* by itself, or ``None`` where it has none.

    What the card's reconcile panel offers *item* by and a tick on it records
    (task#2958; ruling#3046 for a payment into the card, on both accounts),
    and the day a payment into the card marked from its paying account keeps on
    the card (ruling#4906; ``transfer_service._card_dates``).
    The item's own date (:func:`_own_date`), so the panel offers nothing a
    statement before that date could not show, and records for each item the
    fold counts from its own date the day it counts it from: a payment it offers is
    dated on or before the statement's true-up, the latest, which therefore holds
    it (:func:`_day_it_counts_from`), and a purchase counts from its own day,
    ticked or not.  A transfer dated Jan 20 in a paycheck
    ending Jan 15 is not offered on a Jan 18 true-up, where its paycheck's last day
    offered it and the tick recorded Jan 18.

    **A worked-out payment is dated by its own date too** (:func:`dated_on_a_card`,
    ruling#4823), the day that prices it: its row always has one
    (``ck_transfers_template_row_needs_due_date``).  The fold holds one outside the
    true-up that priced it and lands it by R-G (:mod:`._card_payment`), so its tick
    does move the card, as the statement's day did: $800 owed from Jan 3, the
    bank taking $500 of the Jan 16 payoff row, the card trued up to $300 on Jan
    20; ticked with $500 typed, the card owes $300 from Jan 16, where the
    statement's day left it owing $800 Jan 16-19.  It was dated by its paycheck's
    clamp of that date until task#4588, which a tick then recorded, so a row
    dated outside its paycheck moved when ticked.

    Args:
        item: A plan item on a card, a worked-out payment's leg among them, or a
            purchase in flight as it is stored (the purchase arm's tick).
        opened_on: The day the card's books opened (:func:`card_books_open_on`).

    Returns:
        That day, or ``None`` where the card has no date of the item's own (an
        envelope's unspent budget and an undated transfer), and where its date is by
        the card's books' opening, which already holds the money, but for a
        purchase, which counts from the day after it.
    """
    own = OwnDay.on_books_from(item, _own_date(item), opened_on)
    return own.day if own is not None and own.moves else None


def _planned_day(item: _PlanItem, calendar: PayCalendar) -> date:
    """Return the day *item* is dated, before ruling R-G's clamp.

    The attribution day of the period its parent is filed in; a movement in
    flight has no due date and no attribution clamp, so it is dated the day it
    happened (ruling **R-BAL77**).  **One statement**, for the clamp above and,
    on a card, for an item with no date of its own (:func:`dated_on_a_card`):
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
    if isinstance(item, InFlightMovement):
        return item.purchased_on
    period = calendar.require_period(FiledRow.for_row(parent_of(item)))
    return period.attribution_day(item.due_date)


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
        isinstance(item, TransferLeg)
        and item.is_income
        and transfer_amount_rule(item.transfer) is AmountRule.CARD_PAYMENT
    )


def _planned_day_nets(plan: _CashPlan) -> "dict[date, Decimal]":
    """Return ``{day: net}`` for the plan -- what each landing day is WORTH.

    The PLANNED tier's reduction, split from its load (:func:`_cash_plan`) so the
    two readers share one valuation.

    **What a planned item is WORTH is not re-implemented here.**  Each day adds
    up :attr:`_CashPlan.deltas`, the amount model's one answer for the whole
    plan (:func:`~app.services.cash_ledger.planned_deltas`), which carries
    the entries-aware reservation for an envelope expense.  The same figures
    are what :func:`~._item_cash.item_cash` adds up by pay period, so the two
    groupings reconcile to the cent by construction: each item is priced once
    (ruling#4568), where ``sum_projected`` priced every group apart, once
    per day here and again per period there, until task#4541.

    **The reservation reads no clock, and that is the whole of finding N-39's
    resolution.**  This reduction once passed *as_of* as the reservation's
    entry-date window, so an entry dated after the reader's now could not reduce
    the reservation early -- a deliberate pick between the two answers the three
    shipping producers gave (the scalar windowed, the grid and the daily ramp did
    not).  Ruling R-M closed the fork at the SOURCE rather than picking a winner:
    plan step X-c0 refuses ``entry_date > display_today()`` at both write doors,
    after which the window could drop nothing, and plan step X-c2c1 deleted it.
    So a planned row's WORTH is now a function of the row alone and *as_of*
    survives in this tier for exactly one job -- ruling R-G's clamp, which
    :func:`_cash_plan` applied when it keyed these groups by day.

    Args:
        plan: The account's :class:`_CashPlan`, already keyed onto the day each
            row lands on (ruling R-G's clamp, applied at load).

    Returns:
        ``{day: net}`` -- one entry per day carrying at least one planned row
        in :attr:`_CashPlan.by_day`, valued as signed income-minus-expense.
        ``{}`` for an account with no plan.  A card's rows on their own dates are
        not in them (:attr:`_CashPlan.nets_on_their_dates`), and its worked-out
        payments join afterwards (:func:`~._cash_fold._assemble`).
    """
    return {
        day: sum((plan.deltas[item] for item in items), ZERO)
        for day, items in plan.by_day.items()
    }
