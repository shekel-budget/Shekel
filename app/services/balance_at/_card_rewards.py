"""Balance-at-T seam -- a card's cash back: what it has earned and not yet redeemed.

step#1038, task#5576.  The rulings of 2026-12-21 state the walk, and this module
is its one producer:

* **Each purchase earns on its own** (ruling#5566): ``round_money(rate x amount)``,
  rounded half-up to the cent purchase by purchase, the issuer's arithmetic as
  measured on the owner's statements, where rounding the sum once over the
  history came to the issuer's figure less 3 cents.  A refund under an expense
  row takes back its own rounded figure.  A payment into the card (a transfer
  leg) and money in under an income row (a redemption, any other credit) earn
  nothing.  An interest or fee charge earns until it has an identity of its own
  (finding#5582, step#1247's).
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
* **A redemption is a row of the card's Cash back item** (ruling#5568,
  :mod:`app.models.card_cash_back_item`), told from any other credit by its
  definition, never by a name.
* **Automatic redemptions are worked out, never stored** (ruling#5569):
  :func:`_automatic`.

**Where each figure and its days come from.**  Recorded, a movement on the card's
walk: earned on the day it posted (``settled_on``) at the rate of the day it was
made (``purchased_on``); a recorded redemption on the day the card credited it.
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

**It reads no balance of the card.**  What a purchase earns, and when, is the
purchase's alone, so the walk reads the card's walk, plan and estimated tier,
never its running total, and never its own worked-out payments, which are priced
off that total and earn nothing.  So the card's balance can come to read the
automatic redemptions worked out here (task#5579) without reading itself.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE: the seam's face re-exports the door.
"""

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import chain
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.account import Account
from app.models.card_cash_back_item import CardCashBackItem
from app.models.credit_card_params import CreditCardParams
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.account_projection import is_revolving
from app.services.card_statement import terms_in_effect
from app.services.cash_ledger import CashLedgerWalk, InFlightMovement
from app.services.pay_calendar import PayCalendar
from app.services.transfer_legs import TransferLeg
from app.utils.books_boundary import books_hold
from app.utils.money import ZERO, round_money
from app.utils.plan_landing import landing_day

from ._cash_estimate import EstimatedCashTier
from ._cash_fold import AssembledCashFold, assembled_fold
from ._cash_plan import _CashPlan, dated_on_a_card

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext

_ONE_DAY = timedelta(days=1)

#: One step of the walk: the day it moves the cash back, and by how much.
_Step = tuple[date, Decimal]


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


@dataclass(frozen=True)
class CardRewards:
    """A card's cash back on a read pass's day, and the automatic redemptions after it.

    Attributes:
        opening: The cash back the card held at the close of its books' opening
            day, as stated on its opening record, or ``None`` where nobody
            stated one: the walk then starts from $0.00, which a page says.
        opened_on: The books' opening day.
        balance: Earned and not yet redeemed at the end of the pass's day:
            the opening, plus what each purchase posted after the opening day
            earned, less each redemption, through that day.  Negative where
            more was redeemed than the walk knows was earned (an opening not
            stated, above all).
        threshold: The ``auto_redeem_threshold`` of the terms in force on the
            pass's day; ``None`` where they say redeem by hand.
        automatic: Each automatic redemption worked out after the pass's day
            through :attr:`through`, in date order.
        through: The last day the walk worked them out to.
    """

    opening: "Decimal | None"
    opened_on: date
    balance: Decimal
    threshold: "Decimal | None"
    automatic: "tuple[AutomaticRedemption, ...]"
    through: date

    @property
    def next_automatic(self) -> "AutomaticRedemption | None":
        """The first of :attr:`automatic`, or ``None`` with none by :attr:`through`."""
        return next(iter(self.automatic), None)


def card_rewards(account: Account, ctx: "BalanceContext") -> "CardRewards | None":
    """Return *account*'s cash back on the pass's day, and its automatic redemptions after.

    The automatic redemptions are worked out to the saved horizon
    (:meth:`~app.services.pay_calendar.PayCalendar.horizon`), as far as the plan
    a page shows goes, and the card's statements still to fall due are listed
    to (:meth:`~._card_payment.CardPayments.statements_to_fall_due`); to the
    pass's day for an owner with no saved paycheck, which works out none.

    **Only a configured card has cash back**: a revolving account (asked first,
    as every reader of a card's terms asks it: the terms outlive a re-type) with
    a terms version, which states the rate; a dormant card derives none
    (design 3.4).

    Args:
        account: The account to read.  Must belong to ``ctx.user_id``.
        ctx: The read pass, whose day the balance is taken at.

    Returns:
        The :class:`CardRewards`, or ``None`` for an account that is no card
        and for a card with no terms.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario: a card's
            plan is one scenario's rows.
        AmountUnresolvable: A planned or estimated item states no price.
    """
    if not is_revolving(account):
        return None
    folded = assembled_fold(account, ctx)
    versions = folded.card_payments.terms
    if not versions:
        return None
    horizon = folded.calendar.horizon()
    return _walked(
        folded, versions, _redemption_rows(account.id, ctx.user_id), ctx.as_of,
        through=ctx.as_of if horizon is None else horizon,
    )


def _walked(
    folded: AssembledCashFold,
    versions: "list[CreditCardParams]",
    redemptions: "frozenset[int]",
    as_of: date,
    *,
    through: date,
) -> CardRewards:
    """Return the card's cash back walked from its books' opening, worked out through *through*.

    ``balance(T) = opening + earned through T - redeemed through T``, each step
    counted where the books hold its day (the module docstring), and the
    automatic redemptions after *as_of* on top (:func:`_automatic`).

    Args:
        folded: The card's assembled fold on the pass: its walk, plan,
            estimated tier and calendar.
        versions: The card's terms versions, at least one.
        redemptions: The ids of the rows of the card's Cash back item.
        as_of: The pass's day.
        through: The last day to work automatic redemptions out to, and to
            read the estimated tier to.

    Returns:
        The :class:`CardRewards`.
    """
    opening = folded.walk.opening
    stated = opening.opening_rewards
    held = sorted(
        (day, amount)
        for day, amount in chain(
            _recorded(folded.walk, versions, redemptions),
            _planned(folded.plan, folded.calendar, versions, redemptions, as_of),
            _estimated(folded.estimate, versions, as_of, through),
        )
        if books_hold(opening.opened_on, day)
    )
    balance = (ZERO if stated is None else stated) + sum(
        (amount for day, amount in held if day <= as_of), ZERO,
    )
    return CardRewards(
        opening=stated,
        opened_on=opening.opened_on,
        balance=balance,
        threshold=terms_in_effect(versions, as_of).auto_redeem_threshold,
        automatic=_automatic(
            balance, [step for step in held if step[0] > as_of], versions,
            as_of, through,
        ),
        through=through,
    )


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


def _recorded(
    walk: CashLedgerWalk,
    versions: "list[CreditCardParams]",
    redemptions: "frozenset[int]",
) -> Iterator[_Step]:
    """Yield the steps the card's recorded movements take: earned, or redeemed.

    A purchase or a refund (under an expense row) earns on the day it posted, at
    its purchase day's rate; a row of the Cash back item redeems on the day the
    card credited it.  A payment into the card, any other income and a movement
    that moves nothing take no step.

    Args:
        walk: The card's walk.
        versions: The card's terms versions.
        redemptions: The ids of the rows of the card's Cash back item.

    Yields:
        ``(day, signed amount)``: positive earned, negative redeemed.
    """
    for fact in walk.source_facts:
        if fact.transfer_id is not None or fact.delta == ZERO:
            continue
        if fact.transaction_id in redemptions:
            yield fact.settled_on, -fact.delta
        elif not fact.is_income:
            yield fact.settled_on, _earned(versions, fact.purchased_on, -fact.delta)


def _planned(
    plan: _CashPlan,
    calendar: PayCalendar,
    versions: "list[CreditCardParams]",
    redemptions: "frozenset[int]",
    as_of: date,
) -> Iterator[_Step]:
    """Yield the steps the card's plan takes, each on the day the card's fold holds it.

    The items counted from their own dates, then those landing by ruling R-G
    (:class:`~._cash_plan._CashPlan`), each at the plan's one price.  A row of the
    Cash back item redeems; an item under an expense row earns at the rate of the
    day it is dated, and a purchase in flight no earlier than *as_of*'s tomorrow
    (the module docstring).  A payment, any other income and an item priced at
    $0.00 take no step; the card's worked-out payments are in neither list.

    Args:
        plan: The card's plan.
        calendar: The owner's pay calendar, which dates an item with no date of
            its own.
        versions: The card's terms versions.
        redemptions: The ids of the rows of the card's Cash back item.
        as_of: The pass's day.

    Yields:
        ``(day, signed amount)``: positive earned, negative redeemed.
    """
    held = [(priced.item, priced.day) for priced in plan.priced_on_their_dates]
    held.extend((item, day) for day, items in plan.by_day.items() for item in items)
    for item, day in held:
        net = plan.deltas[item]
        if isinstance(item, TransferLeg) or net == ZERO:
            continue
        if isinstance(item, Transaction) and item.id in redemptions:
            yield day, -net
        elif not item.is_income:
            posts_on = (
                landing_day(day, as_of) if isinstance(item, InFlightMovement)
                else day
            )
            yield posts_on, _earned(versions, dated_on_a_card(item, calendar), -net)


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
        ``(day, signed amount)``, positive for a purchase.

    Raises:
        AmountUnresolvable: A definition states no price for an occurrence.
    """
    for flow in tier.flows_through(through):
        if flow.is_income or not isinstance(flow.template, TransactionTemplate):
            continue
        yield (
            landing_day(flow.attributed_on, as_of),
            _earned(versions, flow.priced.unwritten.due_date, flow.priced.cash),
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
        while pending and pending[0][0] <= day:
            balance += pending.popleft()[1]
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
        candidates.append(pending[0][0])
    return min(candidates, default=None)


def _redemption_rows(card_id: int, user_id: int) -> "frozenset[int]":
    """Return the ids of the rows of the card's Cash back item: its redemptions.

    Recorded and planned alike, in every scenario (an id names one row, so the
    walk's facts and the plan's items each find their own).  Empty for a card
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


__all__ = ["AutomaticRedemption", "CardRewards", "card_rewards"]
