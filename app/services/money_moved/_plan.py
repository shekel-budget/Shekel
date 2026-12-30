"""What was recorded for one plan already in hand: how much, and which events.

The loads next door start from an account or an owner.  These start from a PLAN, a bill, an
envelope or a transfer, and answer what a screen or a forecast asks of it: what was spent on
it (:func:`spent_on`, or :func:`spent_from` the accounts asked about alone), which purchases it
holds (:func:`purchases_of`), its one payment
(:func:`payment_of`, and :func:`payments_of` for many plans at once), the two together
(:func:`recorded_for`, and :func:`recorded_for_each` for many), which plans hold any
(:func:`holds_money`), and which could hold money counted in a paycheck
(:func:`may_count_in`).

**None of them asks the plan's state** (step#6230) **or whether the bank has taken the
money.**  An open envelope's purchases are spent though the envelope is not paid, and a
purchase the bank has not shown is spent though no balance at the bank counts it (ruling
**R-BAL77**).

**What a plan holds, by its kind.**  An envelope open or closed from its purchases holds
those.  A bill, and an envelope closed on one payment, holds that payment.  A transfer holds
one figure, stored once on itself (rulings **R-BAL365**, **R-BAL366**), and a payment on each
of its two accounts that says where and when.  No plan holds both a purchase and a payment
(ruling **R-BAL78**), and a plan not paid holds no payment.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from decimal import Decimal
from itertools import islice

from sqlalchemy import and_
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import LoaderOption
from sqlalchemy.sql.expression import ColumnElement

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.transfer_legs import (
    PlanItem,
    PlanParent,
    TransferLeg,
    preload_side_records,
)

from ._figure import _moved_figure
from ._read import shares_for
from ._share import Share

#: The relationship that holds what was recorded for a plan row, by its name on
#: :class:`~app.models.transaction.Transaction`.  Named here alone for a loader: a query
#: takes :func:`recorded_load`, and the amount model's graph, which names its relationships
#: by table and name, takes this.
RECORDED_KEY: str = Transaction.entries.key


def recorded_load() -> LoaderOption:
    """Return the option that loads what was recorded for each plan row a query selects.

    One statement for the whole set.  Without it every function here fetches it row by row.
    A transfer needs none for :func:`spent_on`, which reads the transfer's own column.

    Returns:
        A ``selectinload`` option for a query over
        :class:`~app.models.transaction.Transaction`.
    """
    return selectinload(Transaction.entries)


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
        # Off the transfer's own column and never its two records: they hold no figure, and
        # fetching them costs two queries a transfer on the pages that do not load them.
        return Decimal("0") if plan.settled_figure is None else plan.settled_figure
    return sum(
        (_moved_figure(plan, entry) for entry in plan.entries), Decimal("0"),
    )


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
            _moved_figure(plan, entry) for entry in plan.entries
            if entry.account_id in account_ids
        ),
        Decimal("0"),
    )


def holds_money(plan: type[Transaction] | type[Transfer]) -> ColumnElement[bool]:
    """Return the clause selecting the plans that money is recorded for.

    A purchase or a payment, dated by the bank or not, whatever became of the plan.  One closed
    at ``$0.00`` holds none (ruling **R-BAL82**), and nor does a hidden one, which the database
    refuses to let hold any (:mod:`app.deleted_row_infrastructure`).

    **A transfer answers from its stored figure**, as :func:`spent_on` does: it holds its two
    payments exactly while that figure is above zero.  Written so an open transfer, which
    stores none, answers false and not unknown: a reader may negate this.

    A function, because building a relationship's clause configures the mappers, which an
    import must not.

    Args:
        plan: The table asked, a plan row's or a transfer's.

    Returns:
        A clause over *plan*, correlated to it.
    """
    if plan is Transfer:
        return and_(Transfer.settled_figure.isnot(None), Transfer.settled_figure != 0)
    return Transaction.entries.any()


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
    """Return everything recorded for each of *plans*: its purchases, or its one payment.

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
    held = [
        plan.covering_movements if isinstance(plan, TransferLeg) else plan.entries
        for plan in plans
    ]
    shares = iter(shares_for([
        (entry, plan)
        for plan, entries in zip(plans, held, strict=True) for entry in entries
    ]))
    return [_as_listed(list(islice(shares, len(entries)))) for entries in held]


def purchases_of(plan: PlanItem | PlanParent) -> list[Share]:
    """Return the purchases recorded for *plan*, dated by the bank or not.

    Args:
        plan: A plan row; a transfer or one of its legs, which holds none.

    Returns:
        One :class:`~._share.Share` per purchase, in the order a list shows
        (:func:`_as_listed`).
    """
    return _as_listed(shares_for([(entry, plan) for entry in plan.purchases]))


def _as_listed(shares: list[Share]) -> list[Share]:
    """Return what was recorded for one plan in the order a person reads it.

    By the day each was BOUGHT, not the day the bank took it: the list is read back as "what
    I spent on this envelope".  The day shown, so one its bank line dates earlier stands there
    (step#7252), which no column could be sorted by.  Then in the order they were entered: the
    day alone leaves one day's purchases in no order (step#2289).

    Args:
        shares: One plan's purchases, or its payment.
    """
    return sorted(shares, key=lambda share: (share.happened.day, share.side.id))


def payment_of(plan: PlanItem) -> Share | None:
    """Return the one payment recorded for *plan*, or ``None``: :func:`payments_of` one.

    Args:
        plan: As :func:`payments_of`'s.

    Raises:
        ValueError: As :func:`payments_of`.
    """
    (payment,) = payments_of((plan,))
    return payment


def payments_of(plans: Iterable[PlanItem]) -> list[Share | None]:
    """Return the one payment recorded for each of *plans*, or ``None``.

    What dates a payment is read once for them all (:func:`~._read.shares_for`), so a page
    asks this of its whole list and never :func:`payment_of` of each.

    Args:
        plans: Each a plan row, or one leg of a transfer: a transfer's payment left one
            account and reached another, so each leg has its own.

    Returns:
        One answer for each plan, in the order given.  ``None`` for a plan that is not paid,
        one closed at ``$0.00`` (ruling **R-BAL82**) and an envelope closed from its
        purchases.

    Raises:
        ValueError: When a plan holds more than one, which the database refuses to store
            (``uq_transaction_entries_one_settlement_record`` and its two side twins).
    """
    recorded = []
    for plan in plans:
        payments = plan.covering_movements
        if payments:
            (payment,) = payments
            recorded.append((payment, plan))
        else:
            recorded.append(None)
    shares = iter(shares_for([one for one in recorded if one is not None]))
    return [None if one is None else next(shares) for one in recorded]
