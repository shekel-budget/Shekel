"""What was recorded for one plan already in hand: how much, and which events.

The loads next door start from an account or an owner.  These start from a PLAN, a bill, an
envelope or a transfer, and answer what a screen or a forecast asks of it: what was spent on
it (:func:`spent_on`, or :func:`spent_from` the accounts asked about alone), which purchases it
holds (:func:`purchases_of`), which payments (:func:`payments_of`, and
:func:`payments_of_each` for many plans at once; :func:`payment_of` for one side of a
transfer, which holds one at most), the two together (:func:`recorded_for`, and
:func:`recorded_for_each` for many), which plans hold any (:func:`holds_money`), and which
could hold money counted in a paycheck (:func:`may_count_in`).

**None of them asks the plan's state** (step#6230) **or whether the bank has taken the
money.**  An open envelope's purchases are spent though the envelope is not paid, and a
purchase the bank has not shown is spent though no balance at the bank counts it (ruling
**R-BAL77**).

**What a plan holds, by its kind.**  An envelope open or closed from its purchases holds
those.  A bill holds each payment made toward it, paid or not (step#6239), and an envelope
closed at one amount holds that payment.  A transfer holds one event until step#7733, with one
figure and a side on each of its two accounts that says when (rulings **R-BAL365**,
**R-BAL366**).  Which of the two each share is, it says itself
(:attr:`app.models.financial_event.EventShare.is_purchase`).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from decimal import Decimal
from itertools import islice

from sqlalchemy.orm import joinedload, selectinload
from sqlalchemy.orm.interfaces import LoaderOption
from sqlalchemy.sql.expression import ColumnElement

from app.models.financial_event import EventShare, FinancialEvent
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.transfer_legs import (
    PlanItem,
    PlanParent,
    TransferLeg,
    preload_side_records,
)

from ._read import Recorded, shares_for
from ._share import Share

#: The relationship that holds what was recorded for a plan row, by its name on
#: :class:`~app.models.transaction.Transaction`, and a transfer's, by its name on
#: :class:`~app.models.transfer.Transfer`.  Named here alone for a loader: a query
#: takes :func:`recorded_load`, and the amount model's graph, which names its relationships
#: by table and name, takes these.
RECORDED_KEY: str = Transaction.shares.key
TRANSFER_RECORDED_KEY: str = Transfer.event.key


def recorded_load(
    plan: type[Transaction] | type[Transfer] = Transaction,
) -> LoaderOption:
    """Return the option that loads what was recorded for each plan a query selects.

    One statement for the whole set.  Without it every function here fetches it plan by plan.
    A list of transfers still to be paid has nothing recorded, so its query takes none.

    Args:
        plan: The table the query selects, a plan row's or a transfer's.

    Returns:
        A ``selectinload`` option for a query over *plan*.
    """
    if plan is Transfer:
        return selectinload(Transfer.event).options(
            joinedload(FinancialEvent.sides), joinedload(FinancialEvent.shares),
        )
    return (
        selectinload(Transaction.shares)
        .joinedload(EventShare.event)
        .joinedload(FinancialEvent.sides)
    )


def spent_on(plan: PlanParent) -> Decimal:
    """Return what was spent on *plan*: everything recorded for it, a purchase or a payment.

    In the plan's own direction, so a ``$40.00`` purchase is ``40.00`` under an expense and
    a deposit of ``$2,572.78`` is ``2572.78`` under a paycheck.  A refund is a negative
    purchase (ruling **bank_import:R-II**), so ``$80.00`` bought and ``$30.00`` back is
    ``50.00``, and a refund alone is below zero.

    A purchase counts whichever account it moved through: one made on a card is spent from
    the envelope it was recorded under (ruling **R-BAL77**).

    Args:
        plan: The plan row or the transfer (a leg asks its transfer,
            :func:`app.services.transfer_legs.parent_of`).

    Returns:
        The figure, ``Decimal("0")`` where nothing is recorded.
    """
    if isinstance(plan, Transfer):
        return Decimal("0") if plan.settled_figure is None else plan.settled_figure
    return sum((share.moved for share in plan.shares), Decimal("0"))


def spent_from(plan: Transaction, account_ids: Collection[int]) -> Decimal:
    """Return the part of :func:`spent_on` *plan* that moved on one of *account_ids*.

    ``$40.00`` bought on the card and ``$25.00`` from Savings into one envelope is ``65.00``
    spent on it, and ``40.00`` of that from the card.

    Args:
        plan: The plan row.  Never a transfer, which moves one figure on both its accounts.
        account_ids: The accounts asked about (``budget.accounts.id``).

    Returns:
        The figure, in the plan's own direction; ``Decimal("0")`` where nothing recorded for
        it moved on any of them.
    """
    return sum(
        (
            share.moved for share in plan.shares
            if share.event.sides[0].account_id in account_ids
        ),
        Decimal("0"),
    )


def holds_money(
    plan: type[Transaction] | type[Transfer], *, purchases: bool | None = None,
) -> ColumnElement[bool]:
    """Return the clause selecting the plans that money is recorded for.

    A purchase or a payment, dated by the bank or not, whatever became of the plan.  One closed
    at ``$0.00`` holds none (ruling **R-BAL82**), and nor does a hidden one, which the database
    refuses to let hold any (``fk_financial_event_shares_plan_not_deleted`` and its twin for a
    transfer).

    A function, because building a relationship's clause configures the mappers, which an
    import must not.

    Args:
        plan: The table asked, a plan row's or a transfer's.
        purchases: Of a plan row, ``True`` for purchases alone and ``False`` for payments
            alone, where a sentence names which.

    Returns:
        A clause over *plan*, correlated to it.
    """
    if plan is Transfer:
        return Transfer.event.has()
    if purchases is None:
        return Transaction.shares.any()
    return Transaction.shares.any(EventShare.is_purchase.is_(purchases))


def may_count_in(
    plan: type[Transaction] | type[Transfer], period_ids: Collection[int],
) -> ColumnElement[bool]:
    """Return the clause selecting the plans whose money could count in *period_ids*.

    :meth:`~._share.Share.counted_in` asked of the database, for a page that loads one
    paycheck's paid items.  **It may select too many and never too few** (a Decision on
    step#6533): the rule is worked out from days and paycheck ends the database does not store,
    so a page asks it of each plan loaded.  A paid plan holding no money, one closed at
    ``$0.00``, is selected by the paycheck it was planned for.

    Args:
        plan: The table asked, a plan row's or a transfer's.
        period_ids: The saved paychecks.

    Returns:
        A clause over *plan*.
    """
    return plan.pay_period_id.in_(period_ids)


def recorded_for(plan: PlanItem) -> list[Share]:
    """Return everything recorded for *plan*: :func:`recorded_for_each` of one.

    Args:
        plan: As :func:`recorded_for_each`'s.
    """
    (recorded,) = recorded_for_each((plan,))
    return recorded


def recorded_for_each(plans: Iterable[PlanItem]) -> list[list[Share]]:
    """Return everything recorded for each of *plans*: its purchases and its payments.

    What dates a payment is read once for them all (:func:`~._read.shares_for`), and so are the
    records of every transfer among them, so a page asks this of its whole list and never
    :func:`recorded_for` of each.

    Args:
        plans: Each a plan row, what was recorded for it loaded (:func:`recorded_load`) or
            loadable, or one leg of a transfer, which holds its own side's payment alone.

    Returns:
        One list for each plan, in the order given: its shares in the order a list shows
        (:func:`_as_listed`), none where nothing is recorded.
    """
    plans = list(plans)
    preload_side_records(plan.transfer for plan in plans if isinstance(plan, TransferLeg))
    held = [_stored(plan) for plan in plans]
    shares = iter(shares_for([stored for each in held for stored in each]))
    return [_as_listed(list(islice(shares, len(each)))) for each in held]


def _stored(plan: PlanItem) -> list[Recorded]:
    """Return what is stored for *plan*: a row's shares, or its own side of a transfer.

    Args:
        plan: As :func:`recorded_for_each`'s.
    """
    if isinstance(plan, TransferLeg):
        return [] if plan.record is None else [Recorded.for_leg(plan)]
    return [Recorded.for_row(share, plan) for share in plan.shares]


def purchases_of(plan: PlanItem | PlanParent) -> list[Share]:
    """Return the purchases recorded for *plan*, dated by the bank or not.

    Args:
        plan: A plan row; a transfer or one of its legs, which holds none.

    Returns:
        One :class:`~._share.Share` per purchase, in the order a list shows
        (:func:`_as_listed`).
    """
    return _as_listed(
        shares_for([Recorded.for_row(share, plan) for share in plan.purchases])
    )


def _as_listed(shares: list[Share]) -> list[Share]:
    """Return what was recorded for one plan in the order a person reads it.

    By the day each was BOUGHT, not the day the bank took it: the list is read back as "what
    I spent on this envelope".  The day shown, so one its bank line dates earlier stands there
    (step#7252), which no column could be sorted by.  Then in the order they were entered: the
    day alone leaves one day's purchases in no order (step#2289).

    Args:
        shares: What is recorded for one plan, or a part of it.
    """
    return sorted(shares, key=lambda share: (share.happened.day, share.side.id))


def payment_of(leg: TransferLeg) -> Share | None:
    """Return the payment one side of a transfer holds, or ``None``.

    A transfer takes one payment until step#7733, which left one account and reached another,
    so each side has its own.  A bill can hold several and is asked :func:`payments_of`.

    Args:
        leg: One side of a transfer.

    Returns:
        The payment; ``None`` for a transfer that is not paid, or was closed at ``$0.00``
        (ruling **R-BAL82**).
    """
    payments = payments_of(leg)
    return payments[0] if payments else None


def refund_estimated(plan: Transaction) -> Decimal | None:
    """Return what *plan*'s tax return was estimated to come to when its money was recorded.

    One paid in parts kept one with each, and answers the first recorded.

    Args:
        plan: A plan row.

    Returns:
        The estimate, below zero where tax was owed
        (:class:`~app.models.tax_return_estimate.TaxReturnEstimate`); ``None`` where none was
        kept: the year was not worked out that day, or *plan* is no tax return's.
    """
    for share in plan.shares:
        if share.tax_return_estimate is not None:
            return share.tax_return_estimate.refund
    return None


def payments_of(plan: PlanItem) -> list[Share]:
    """Return the payments recorded for *plan*: :func:`payments_of_each` of one.

    Args:
        plan: As :func:`payments_of_each`'s.
    """
    (payments,) = payments_of_each((plan,))
    return payments


def payments_of_each(plans: Iterable[PlanItem]) -> list[list[Share]]:
    """Return the payments recorded for each of *plans*, paid or not.

    What dates a payment is read once for them all (:func:`~._read.shares_for`), so a page
    asks this of its whole list and never :func:`payments_of` of each.

    Args:
        plans: Each a plan row, or one leg of a transfer, which holds one at most.

    Returns:
        One list for each plan, in the order given: its payments by the day each was made
        (:func:`_as_listed`), so the one that finished a paid bill is last.  None for a plan
        nothing is paid toward, one closed at ``$0.00`` (ruling **R-BAL82**) and an envelope
        closed from its purchases.
    """
    held = [
        _stored(plan) if isinstance(plan, TransferLeg)
        else [Recorded.for_row(share, plan) for share in plan.payments]
        for plan in plans
    ]
    shares = iter(shares_for([stored for each in held for stored in each]))
    return [_as_listed(list(islice(shares, len(each)))) for each in held]
