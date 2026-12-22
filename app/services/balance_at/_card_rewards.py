"""Balance-at-T seam -- a card's cash back: what it has earned and not yet redeemed.

step#1038, task#5576.  The rulings of 2026-12-21 state the walk, and this module
is its one producer:

* **Each purchase earns on its own** (ruling#5566): ``round_money(rate x amount)``,
  rounded half-up to the cent purchase by purchase, the issuer's arithmetic as
  measured on the owner's statements, where rounding the sum once over the
  history came to the issuer's figure less 3 cents.  A refund under an expense
  row takes back its own rounded figure.  A payment into the card (a transfer
  leg), money in under an income row and a redemption earn nothing.  An interest
  or fee charge earns until it has an identity of its own (finding#5582,
  step#1247's).
* **The rate is the purchase day's; the cash back is earned on the posting day**
  (ruling#5571): the ``cashback_rate`` of the terms version in force on the day
  the purchase was made (:func:`app.services.card_statement.terms_in_effect`),
  joining the balance, and counting toward an automatic redemption, the day it
  posts.
* **The walk starts from the cash back held when the books opened** (ruling#5567):
  ``budget.account_openings.opening_rewards``, at the close of the opening day,
  so whatever posts by that day is inside it, as it is inside the money fold's
  seed (:func:`app.utils.books_boundary.books_hold`).  Not stated, the walk
  starts from $0.00 and says so (:attr:`CardRewards.opening`).
* **A redemption is an entry under the card's Cash back item** (ruling#5568,
  ruling#5812, :mod:`app.models.card_cash_back_item`): stored as a refund is,
  below zero under an expense row, and told from one by the item its row is
  of, never by a type or a name.  Cash back the card TOOK BACK is an entry
  above zero there (task#5679): it puts that much back, and earns nothing.
* **Automatic redemptions are worked out, never stored** (ruling#5569):
  :func:`_automatic`.

**Where each figure and its days come from.**  Recorded, a movement on the card's
walk: earned on the day it posted (``settled_on``) at the rate of the day it was
made (``purchased_on``); a recorded redemption on the day the card credited it.
A redemption recorded by hand that no statement has shown yet is in flight, and
counts on the day it was made, the day the card's own balance counts it from.
Planned, the items the card's fold holds (:class:`~._cash_plan._CashPlan`), each
at the plan's one price for it (``deltas``, ruling#4568) and on the day the fold
holds it, rated by the day it is dated (:func:`~._cash_plan.dated_on_a_card`);
but **a purchase in flight earns no earlier than the pass's tomorrow**.  The card
owes it from the day it was made (ruling#2926), and the issuer pays its cash
back when it posts, which nobody has seen it do, so its posting is still to
happen, and a plan cannot have already happened (ruling R-G,
:func:`app.utils.plan_landing.landing_day`).  Past the last saved paycheck, each
occurrence a definition spends on the card (the fold's estimated tier,
:meth:`~._cash_estimate.EstimatedCashTier.flows_through`): earned the day that
tier lands it, at the rate of the day its row would be due.

**It reads no balance of the card, so the card's balance reads it** (task#5579).
What a purchase earns, and when, is the purchase's alone, so the walk reads the
card's walk, plan and estimated tier, never its running total, and never its
own worked-out payments, which are priced off that total and earn nothing.  The
order is therefore one way: the card's fold builds this walk
(:class:`RewardsWalk`) from its walk, plan and estimated tier before it prices
the card's payments (:func:`~._cash_fold._fold_walk`), and the automatic
redemptions worked out here are credits that are no payment on the card's
running total (ruling#4258): its balance, and so every payment worked out
from it, reads them by construction.  In the plan, through the last saved
paycheck, the fold steps them onto its running total and its payment rule
reads them (:attr:`~._card_payment.CardPayments.redeemed`); past it, the
fold's estimate does (:meth:`~._cash_fold.AssembledCashFold.through`,
:class:`~._card_estimate.CardEstimate`).  A recorded redemption lowers the
walk's cash back on its day, so the automatic redemption it answers is not
worked out again: the two are never matched, the walk simply holds less.
None is a row (ruling#5802): the grid's Period timing row reads rows
(:func:`~._cash_periods._cash_sums`), so a card's column moves by one that no
row explains.  This module imports nothing of the fold, and the door that
reads a card's cash back off its fold is :mod:`._card_rewards_door`.

**A redemption by hand is judged by the same walk** (task#5577,
:meth:`CardRewards.short_after`): walked again with it counted, it is refused
where the cash back would end its own day below zero, or the day of a
redemption after it, which it would then leave too little for.  Only a
redemption's day is asked after its own: a refund may take back more than is
left (the issuer then holds a negative balance), so a day the cash back ends
below zero for a refund is no reason to refuse a redemption before it.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE: the seam's face re-exports the door.
"""

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property
from itertools import chain
from typing import NamedTuple

from app.extensions import db
from app.models.card_cash_back_item import CardCashBackItem
from app.models.credit_card_params import CreditCardParams
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.card_statement import terms_in_effect
from app.services.cash_ledger import CashLedgerWalk, InFlightMovement
from app.services.pay_calendar import PayCalendar
from app.services.transfer_legs import TransferLeg
from app.utils.books_boundary import books_hold
from app.utils.money import ZERO, round_money
from app.utils.plan_landing import landing_day

from ._card_credits import _Credit
from ._card_payment_rule import _CardTerms
from ._cash_estimate import EstimatedCashTier
from ._cash_plan import _CashPlan, dated_on_a_card

_ONE_DAY = timedelta(days=1)


class _Step(NamedTuple):
    """One step of the walk: the day it moves the cash back, by how much, and why.

    Attributes:
        on: The day it moves the cash back.
        amount: By how much: positive earned, negative taken back by a refund
            or redeemed.
        redeems: Whether it is a redemption, an entry below zero under the
            card's Cash back item, which :meth:`CardRewards.short_after` asks
            the cash back to cover; one the card took back only puts cash back
            back, so it asks for none.
    """

    on: date
    amount: Decimal
    redeems: bool


@dataclass(frozen=True)
class CashBackShort:
    """Where a redemption by hand would leave a card's cash back short (task#5577).

    Attributes:
        on: The first day the cash back would end below zero with the
            redemption counted: its own day, or the day of a later
            redemption it would leave too little for.
        closes_at: What the cash back would end that day at, below zero.
    """

    on: date
    closes_at: Decimal


@dataclass(frozen=True)
class AutomaticRedemption:
    """One redemption the card makes by itself, worked out and never stored (ruling#5569).

    Attributes:
        on: The day the card credits it: the day after one whose cash back
            closed at or above the threshold.
        amount: Exactly the threshold in force on the day before :attr:`on`.
    """

    on: date
    amount: Decimal

    def as_credit(self) -> _Credit:
        """Return it as the money into the card the payment rule reads.

        A credit that is no payment (ruling#4258), as a recorded redemption
        is: it lowers what is owed, but a minimum counts payments alone.
        Dated by and held from :attr:`on`, the day the card credits it, as a
        movement into the card with no row of its own counts from the day it
        moves (:mod:`._card_payment`'s module docstring); no transfer is its
        own, so it is never a payment's own money.

        Returns:
            The :class:`~._card_credits._Credit`.
        """
        return _Credit(
            dated_on=self.on, held_from=self.on, amount=self.amount,
            transfer_id=None, is_payment=False,
        )


@dataclass(frozen=True)
class CardRewards:
    """A card's cash back on a read pass's day, and the automatic redemptions after it.

    Attributes:
        opening: The cash back the card held at the close of its books' opening
            day, as stated on its opening record, or ``None`` where nobody
            stated one: the walk then starts from $0.00, which a page says.
        opened_on: The books' opening day.
        as_of: The pass's day, which :attr:`balance` is taken at.
        automatic: Each automatic redemption worked out after the pass's day
            through :attr:`through`, in date order.
        through: The last day the walk worked them out to.
        steps: Every step the books hold, ascending by day: what each
            purchase earned or a refund took back, and each redemption
            recorded or in flight.  With :attr:`opening` and :attr:`automatic`,
            the walk's whole path, which :meth:`balance_on` reads.
        versions: The card's terms versions, which
            :meth:`short_after` works the automatic redemptions out again
            from.
    """

    opening: "Decimal | None"
    opened_on: date
    as_of: date
    automatic: "tuple[AutomaticRedemption, ...]"
    through: date
    steps: "tuple[_Step, ...]" = field(repr=False)
    versions: "tuple[CreditCardParams, ...]" = field(repr=False)

    @property
    def next_automatic(self) -> "AutomaticRedemption | None":
        """The first of :attr:`automatic`, or ``None`` with none by :attr:`through`."""
        return next(iter(self.automatic), None)

    @property
    def threshold(self) -> "Decimal | None":
        """The ``auto_redeem_threshold`` of the terms in force on the pass's day.

        ``None`` where they say redeem by hand.  Read off :attr:`versions`, the
        series the automatic redemptions were worked out from, so the page's
        sentence and the redemptions it lists cannot part.
        """
        return terms_in_effect(list(self.versions), self.as_of).auto_redeem_threshold

    @property
    def balance(self) -> Decimal:
        """Earned and not yet redeemed at the end of the pass's day.

        The opening, plus what each purchase posted after the opening day
        earned, less each redemption, through :attr:`as_of`
        (:meth:`balance_on`, so the two cannot part).  Negative where more
        was redeemed than the walk knows was earned (an opening not stated,
        above all).
        """
        return self.balance_on(self.as_of)

    def balance_on(self, day: date) -> Decimal:
        """Return the cash back at the end of *day*, as the walk works it out.

        ``opening + steps through day - automatic redemptions through day``:
        recorded where *day* has passed, and planned, estimated and worked out
        after the pass's day.

        Args:
            day: Any day after the books' opening, through :attr:`through`.

        Returns:
            The figure, negative where more was redeemed than earned.
        """
        return _closing(self.opening, self.steps, self.automatic, day)

    def short_after(self, on: date, amount: Decimal) -> "CashBackShort | None":
        """Return where redeeming *amount* by hand on *on* leaves the cash back short.

        task#5577.  The walk again with the redemption counted, the automatic
        redemptions worked out again over it (one the card would make that
        day or later may then not be made), asked about the end of *on* and
        of each later day a redemption is recorded or in flight, the first that
        ends below zero answered.  So a redemption the card cannot cover is
        refused, and so is one recorded by hand before a redemption the
        statement already brought in, which would count it twice.

        Args:
            on: The day the card credits it, one the books hold (after
                :attr:`opened_on`: the caller refuses an earlier one, whose
                cash back the opening figure already holds) and a pay period
                covers.
            amount: What it redeems, above zero.

        Returns:
            The :class:`CashBackShort`, or ``None`` where the cash back covers
            it and every redemption after it.
        """
        steps = tuple(sorted((*self.steps, _Step(on, -amount, redeems=True))))
        automatic = _automatic(
            _closing(self.opening, steps, (), self.as_of),
            [step for step in steps if step.on > self.as_of],
            list(self.versions), self.as_of, self.through,
        )
        asked = sorted(
            {on} | {step.on for step in steps if step.redeems and step.on > on},
        )
        for day in asked:
            closes_at = _closing(self.opening, steps, automatic, day)
            if closes_at < ZERO:
                return CashBackShort(on=day, closes_at=closes_at)
        return None


class _Redeemed(NamedTuple):
    """The automatic redemptions a walk worked out, and how far.

    Attributes:
        through: The last day they were worked out to.
        automatic: Each one through it, in date order.
    """

    through: date
    automatic: "tuple[AutomaticRedemption, ...]"


class RewardsWalk:
    """One account's cash back walk, worked out as far as a reader asks (task#5579).

    Built by the account's fold before it prices the card's payments
    (:func:`~._cash_fold._fold_walk`), for every account and costing nothing
    until asked, as :class:`~._card_payment.CardPayments` is.  **Only a
    configured card has cash back**: a revolving account, which its plan
    dates as a card (:attr:`~._cash_plan._CashPlan.card`, asked before its
    terms, which outlive a re-type), with a terms version, which states the
    rate.  Any other account, and a dormant card, has no :attr:`versions`, so
    it works out nothing and reads nothing (design 3.4).

    **A walk is a prefix of any longer one**, which is what lets one walk
    answer every shorter ask: a redemption is worked out from the cash back at
    the close of the day before it, which no step dated after that day moves,
    and reading the estimated tier further adds only steps attributed after
    the shorter walk's last day, which land after it too (ruling R-G's floor
    lands none earlier than its day).  So the automatic redemptions are
    worked out at most once a reach, for the farthest day asked, as the card's
    payments past the last saved paycheck are
    (:class:`~._card_estimate.CardEstimate`); and a card whose terms never set
    a threshold, redeeming nothing by itself, is not walked for them at all.

    Attributes:
        terms: The account's terms, shared with its payment's rule
            (:class:`~._card_payment_rule._CardTerms`).
    """

    def __init__(
        self,
        walk: CashLedgerWalk,
        plan: _CashPlan,
        calendar: PayCalendar,
        tier: EstimatedCashTier,
        terms: _CardTerms,
    ) -> None:
        """Bind the walk to the account's facts, its plan, its estimate and its terms.

        Args:
            walk: The account's walk: the fold's, or the what-if's less one
                movement (:func:`~._cash_fold_what_if.fold_without_movement`).
            plan: The account's plan.
            calendar: The owner's pay calendar the plan was keyed by.
            tier: The account's ESTIMATED tier, bound to the read pass whose
                day the cash back is read at.
            terms: The account's terms.
        """
        self._walk = walk
        self._plan = plan
        self._calendar = calendar
        self._tier = tier
        self.terms = terms
        self._held: "_Redeemed | None" = None

    @property
    def versions(self) -> "list[CreditCardParams]":
        """The card's terms versions, earliest first; none off a card and for a dormant card."""
        return [] if self._plan.card is None else self.terms.loaded

    def walked(self, through: date) -> CardRewards:
        """Return the card's cash back walked from its books' opening, through *through*.

        ``balance(T) = opening + earned through T - redeemed through T``, each
        step counted where the books hold its day (the module docstring), and
        the automatic redemptions after the pass's day on top
        (:func:`_automatic`).

        Args:
            through: The last day to work automatic redemptions out to, and
                to read the estimated tier to.

        Returns:
            The :class:`CardRewards`.  Asked of a card with :attr:`versions`
            alone: it has no rate otherwise.
        """
        opening = self._walk.opening
        return CardRewards(
            opening=opening.opening_rewards,
            opened_on=opening.opened_on,
            as_of=self._as_of,
            automatic=self._automatic_through(through),
            through=through,
            steps=self._steps_through(through),
            versions=tuple(self.versions),
        )

    def in_the_plan(self) -> "tuple[AutomaticRedemption, ...]":
        """Return the automatic redemptions through the last saved paycheck.

        What the card's fold steps onto its running total and its payment
        rule reads (:attr:`~._card_payment.CardPayments.redeemed`).

        Returns:
            The redemptions, in date order; none off a card, on a card
            redeemed by hand, and for an owner with no saved paycheck.
        """
        horizon = self._calendar.horizon()
        return () if horizon is None else self._automatic_through(horizon)

    def past_the_plan(self, last_day: date) -> "tuple[AutomaticRedemption, ...]":
        """Return the automatic redemptions after the last saved paycheck, through *last_day*.

        What the card's fold adds to its estimate as far as a reader samples
        (:meth:`~._cash_fold.AssembledCashFold.through`), and its payments
        past the last saved paycheck read
        (:class:`~._card_estimate.CardEstimate`).  With
        :meth:`in_the_plan`, every automatic redemption, each once.

        Args:
            last_day: The last day a reader asks about.

        Returns:
            The redemptions, in date order; none for a *last_day* inside the
            saved schedule, which walks nothing.
        """
        horizon = self._calendar.horizon()
        if horizon is None or last_day <= horizon:
            return ()
        return tuple(
            each for each in self._automatic_through(last_day) if each.on > horizon
        )

    @property
    def _as_of(self) -> date:
        """The read pass's day: the cash back is the walk's at its close."""
        return self._tier.ctx.as_of

    def _automatic_through(self, last_day: date) -> "tuple[AutomaticRedemption, ...]":
        """Return the automatic redemptions through *last_day*, worked out at most once a reach.

        A walk held through a later day answers (the class docstring); one
        asked past it is worked out again to the new day and replaces it.

        Args:
            last_day: The last day a redemption can be worked out on.

        Returns:
            The redemptions, in date order (:func:`_automatic`).

        Raises:
            AmountUnresolvable: A definition spending on the card states no
                price for an occurrence past the last saved paycheck.
        """
        versions = self.versions
        if all(version.auto_redeem_threshold is None for version in versions):
            return ()
        if self._held is None or self._held.through < last_day:
            steps = self._steps_through(last_day)
            self._held = _Redeemed(
                through=last_day,
                automatic=_automatic(
                    _closing(self._walk.opening.opening_rewards, steps, (), self._as_of),
                    [step for step in steps if step.on > self._as_of],
                    versions, self._as_of, last_day,
                ),
            )
        return tuple(each for each in self._held.automatic if each.on <= last_day)

    def _steps_through(self, through: date) -> "tuple[_Step, ...]":
        """Return every step the books hold through *through*, ascending by day.

        What each purchase earned or a refund took back, and each redemption
        recorded or in flight (:attr:`_known`), then what the card's spending
        past the last saved paycheck earns through *through*, each counted
        where the books hold its day (:func:`~app.utils.books_boundary.books_hold`).

        Args:
            through: The last day to read the estimated tier to.

        Returns:
            The steps.
        """
        opened_on = self._walk.opening.opened_on
        return tuple(sorted(
            step
            for step in chain(
                self._known,
                _estimated(self._tier, self.versions, self._as_of, through),
            )
            if books_hold(opened_on, step.on)
        ))

    @cached_property
    def _known(self) -> "tuple[_Step, ...]":
        """The steps the card's walk and plan take, whatever day is asked: recorded, planned."""
        versions = self.versions
        redemptions = _redemption_rows(self.terms.card_id, self._tier.ctx.user_id)
        return (
            *_recorded(self._walk, versions, redemptions),
            *_planned(self._plan, self._calendar, versions, redemptions, self._as_of),
        )


def _closing(
    opening: "Decimal | None",
    steps: "Iterable[_Step]",
    automatic: "Iterable[AutomaticRedemption]",
    day: date,
) -> Decimal:
    """Return the cash back at the end of *day*: the walk's one sum.

    ``opening + steps through day - automatic redemptions through day``, the
    opening read as $0.00 where nobody stated it (:attr:`CardRewards.opening`).
    Every figure the walk gives is this sum: the pass's balance, the one the
    automatic redemptions are worked out from, and the ones a redemption by
    hand is judged by.

    Args:
        opening: The cash back held at the books' opening, or ``None``.
        steps: The walk's steps.
        automatic: The automatic redemptions worked out.
        day: The day whose end is asked about.

    Returns:
        The figure.
    """
    earned = sum((step.amount for step in steps if step.on <= day), ZERO)
    redeemed = sum(
        (each.amount for each in automatic if each.on <= day), ZERO,
    )
    return (ZERO if opening is None else opening) + earned - redeemed


def _earned(
    versions: "list[CreditCardParams]", bought_on: date, spent: Decimal,
) -> Decimal:
    """Return what one purchase of *spent* earns: its own figure, rounded to the cent.

    ``round_money(rate x |spent|)`` (ruling#5566), *rate* the ``cashback_rate``
    in force on *bought_on* (ruling#5571), negative for a refund (*spent*
    below zero), which takes back exactly what the same purchase would earn.

    Args:
        versions: The card's terms versions, at least one.
        bought_on: The day the purchase was made.
        spent: What it took onto the card: positive for a purchase, negative
            for a refund.

    Returns:
        The cash back it earns, signed as *spent* is.
    """
    rate = terms_in_effect(versions, bought_on).cashback_rate
    earned = round_money(rate * abs(spent))
    return earned if spent > ZERO else -earned


def _redemption_step(on: date, cash: Decimal) -> _Step:
    """Return the step an entry under the card's Cash back item takes.

    The card and its cash back trade one figure: what a redemption takes off
    what is owed leaves the cash back, and what the card takes back returns
    to it (task#5679).

    Args:
        on: The day the books hold the entry.
        cash: What it moved the card by: positive for a redemption, below zero
            for one the card took back.

    Returns:
        The :class:`_Step`, *cash* the other way.
    """
    return _Step(on, -cash, redeems=cash > ZERO)


def _recorded(
    walk: CashLedgerWalk,
    versions: "list[CreditCardParams]",
    redemptions: "frozenset[int]",
) -> Iterator[_Step]:
    """Yield the steps the card's recorded movements take: earned, or redeemed.

    An entry under the Cash back item redeems, or puts back what the card took
    back (:func:`_redemption_step`), on the day the card posted it,
    asked first because it is stored as a refund is; any other purchase or
    refund (under an expense row) earns on the day it posted, at its purchase
    day's rate.  A payment into the card, income and a movement that moves
    nothing take no step.

    Args:
        walk: The card's walk.
        versions: The card's terms versions.
        redemptions: The ids of the rows of the card's Cash back item.

    Yields:
        Each :class:`_Step`: positive earned, negative taken back or redeemed.
    """
    for fact in walk.source_facts:
        if fact.transfer_id is not None or fact.delta == ZERO:
            continue
        if fact.transaction_id in redemptions:
            yield _redemption_step(fact.settled_on, fact.delta)
        elif not fact.is_income:
            yield _Step(
                fact.settled_on, _earned(versions, fact.purchased_on, -fact.delta),
                redeems=False,
            )


def _planned(
    plan: _CashPlan,
    calendar: PayCalendar,
    versions: "list[CreditCardParams]",
    redemptions: "frozenset[int]",
    as_of: date,
) -> Iterator[_Step]:
    """Yield the steps the card's plan takes, each on the day the card's fold holds it.

    The items counted from their own dates, then those landing by ruling R-G
    (:class:`~._cash_plan._CashPlan`), each at the plan's one price.  An entry in
    flight under the Cash back item redeems, or puts back what the card took
    back (:func:`_redemption_step`), on the day the fold holds it (the
    item's rows are closed from birth, so a redemption is in the plan only as
    such an entry); any other item under an expense row earns at the rate of the
    day it is dated, and a purchase in flight no earlier than *as_of*'s tomorrow
    (the module docstring).  A payment, income and an item priced at $0.00 take
    no step; the card's worked-out payments are in neither list.

    Args:
        plan: The card's plan.
        calendar: The owner's pay calendar, which dates an item with no date of
            its own.
        versions: The card's terms versions.
        redemptions: The ids of the rows of the card's Cash back item.
        as_of: The pass's day.

    Yields:
        Each :class:`_Step`: positive earned, negative taken back or redeemed.
    """
    held = [(priced.item, priced.day) for priced in plan.priced_on_their_dates]
    held.extend((item, day) for day, items in plan.by_day.items() for item in items)
    for item, day in held:
        net = plan.deltas[item]
        if isinstance(item, TransferLeg) or net == ZERO:
            continue
        in_flight = isinstance(item, InFlightMovement)
        if in_flight and item.transaction_id in redemptions:
            yield _redemption_step(day, net)
        elif not item.is_income:
            yield _Step(
                landing_day(day, as_of) if in_flight else day,
                _earned(versions, dated_on_a_card(item, calendar), -net),
                redeems=False,
            )


def _estimated(
    tier: EstimatedCashTier,
    versions: "list[CreditCardParams]",
    as_of: date,
    through: date,
) -> Iterator[_Step]:
    """Yield what the card's spending past the last saved paycheck earns, through *through*.

    Each occurrence of a transaction definition spending on the card, earned
    the day the tier lands it (ruling R-G's floor on its paycheck's day) at the
    rate of the day its row would be due.  Nothing inside the saved schedule,
    where the plan's rows stand; the Cash back item repeats on nothing, so no
    redemption is estimated.

    Args:
        tier: The card's estimated tier.
        versions: The card's terms versions.
        as_of: The pass's day.
        through: The last day an occurrence can be attributed to.

    Yields:
        Each :class:`_Step`, positive for a purchase; none redeems.

    Raises:
        AmountUnresolvable: A definition states no price for an occurrence.
    """
    for flow in tier.flows_through(through):
        if flow.is_income or not isinstance(flow.template, TransactionTemplate):
            continue
        yield _Step(
            landing_day(flow.attributed_on, as_of),
            _earned(versions, flow.priced.unwritten.due_date, flow.priced.cash),
            redeems=False,
        )


def _automatic(
    balance: Decimal,
    later: "list[_Step]",
    versions: "list[CreditCardParams]",
    as_of: date,
    through: date,
) -> "tuple[AutomaticRedemption, ...]":
    """Return the redemptions the card makes by itself after *as_of*, through *through*.

    ruling#5569: from the pass's day on, each day whose cash back closes at or
    above the ``auto_redeem_threshold`` in force that day, a redemption of
    exactly that threshold the next day, repeating while the cash back stays at
    or above it; none on a day whose terms set no threshold (redeem by hand).
    Measured on the owner's statements: exactly the threshold, the calendar day
    after the posting that reaches it, five of five.  **None before the pass's
    day**: there the statement's line is the record, and a crossing nobody has
    recorded yet leaves the cash back at the threshold on the pass's day, so
    the redemption worked out for its tomorrow stands in for it, as a plan
    cannot have already happened (ruling R-G).

    The cash back moves only on a step's day, an automatic redemption's, or a
    day new terms take force (a threshold set or lowered), so those are the
    only days whose close is asked about.

    Args:
        balance: The cash back at the end of *as_of*.
        later: The walk's steps dated after *as_of*, ascending by day.
        versions: The card's terms versions, at least one.
        as_of: The pass's day.
        through: The last day a redemption can be worked out on.

    Returns:
        The redemptions, in date order.
    """
    pending = deque(later)
    changes = sorted(
        version.effective_date for version in versions
        if version.effective_date > as_of
    )
    redeemed: "list[AutomaticRedemption]" = []
    day = as_of
    while day < through:
        threshold = terms_in_effect(versions, day).auto_redeem_threshold
        if threshold is not None and balance >= threshold:
            day += _ONE_DAY
            redeemed.append(AutomaticRedemption(on=day, amount=threshold))
            balance -= threshold
        else:
            following = _next_change(pending, changes, day)
            if following is None:
                break
            day = following
        while pending and pending[0].on <= day:
            balance += pending.popleft().amount
    return tuple(redeemed)


def _next_change(
    pending: "deque[_Step]", changes: "list[date]", day: date,
) -> "date | None":
    """Return the first day after *day* the cash back or its threshold can move.

    Args:
        pending: The steps still to take, ascending, each after *day*.
        changes: The days new terms take force, ascending.
        day: The day just asked about.

    Returns:
        The earlier of the next step's day and the next terms' day after
        *day*, or ``None`` with neither.
    """
    candidates = [change for change in changes if change > day][:1]
    if pending:
        candidates.append(pending[0].on)
    return min(candidates, default=None)


def _redemption_rows(card_id: int, user_id: int) -> "frozenset[int]":
    """Return the ids of the rows of the card's Cash back item, which its redemptions are under.

    In every scenario (an id names one row, so the walk's facts and the plan's
    entries in flight each find their own).  Empty for a card
    whose item has not been made.  One read, joined on
    ``uq_card_cash_back_items_card_account_id``.

    Args:
        card_id: The card, owner-checked by the pass's fold.
        user_id: Its owner, which the item's row is held to.

    Returns:
        The row ids.
    """
    rows = (
        db.session.query(Transaction.id)
        .join(
            CardCashBackItem,
            CardCashBackItem.transaction_template_id == Transaction.template_id,
        )
        .filter(
            CardCashBackItem.card_account_id == card_id,
            CardCashBackItem.user_id == user_id,
        )
        .all()
    )
    return frozenset(row_id for (row_id,) in rows)


__all__ = ["AutomaticRedemption", "CardRewards", "CashBackShort", "RewardsWalk"]
