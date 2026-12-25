"""
Shekel Budget App -- the records oracle: an account's settled money, by query

The suite's own independent statement of what an account's settled records
moved, which the worked-out ledger's tests pit the read against.  Two terms:

* :func:`settled_transfer_effect` -- an account's side of each transfer that
  moved, at the transfer's figure, signed by side;
* :func:`posted_purchase_effect` -- every payment on the account and every purchase
  its bank has taken, each signed by its plan's type.

Their sum is what the account's own line in the worked-out ledger holds once
its anchor corrections are set aside, which is the per-account invariant the
reconciliation suites grade.

Both start from the money.  Two more start from the PLANS, so a suite can hold
the one to the other: :func:`paid_transfer_sides`, a side of each transfer that
is Paid, and :func:`counted_moves`, what one row's payment and posted purchases
moved.  All four read the stored rows by the one package, so holding a plans'
sum to a money's sum checks WHICH plans count and not how the money is read: the
ledger, which is the app's own read, and the figures worked by hand check that.

**They read what moved by the tests' own reader and restate the posting rule
rather than share it** (:mod:`tests._events`) -- the deliberate independence
every oracle here keeps.  An oracle that imported
``cash_ledger.movement_cash_leg`` or the ledger's loader could not grade them: a
wrong rule would move both sides together.

*They lived in ``app/services/posting_reads.py`` (re-exported by
``posting_service``) until task#3132 moved them here: only tests
called them, and the stored ledger's writers that module served went after
it, at task#3133.*
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.utils.balance_predicates import settled_status_ids
from tests._events import Kind, all_events, events_of


def settled_transfer_effect(account_id: int, scenario_id: int) -> Decimal:
    """Return an account's net effect from its settled transfer legs.

    Over every transfer in *scenario_id* that moved money, the transfer's one
    figure, ``+`` on the side it reached (money in) and ``-`` on the side it
    left (money out), for the side ON the account (ruling **R-BAL75**).  A
    transfer closed at ``$0.00`` moved nothing and adds nothing (ruling
    **R-BAL82**).

    **This is the posting rule, restated** (leaf ``X-bi-6-4a``): the worked-out
    ledger books money that moved whatever became of its plan (ruling
    **R-BAL101**, step#6230), so "settled" here is the money's, not the status's
    (rulings **R-BAL79** / **R-BAL80**).

    Args:
        account_id: The real account whose settled transfer legs to sum.
        scenario_id: The scenario to scope to.

    Returns:
        The signed net effect of the account's settled transfer legs.

    Raises:
        ValueError: If *scenario_id* is ``None``: the filter would then match
            no transfer and the oracle would answer a vacuous ``$0.00``.
    """
    if scenario_id is None:
        raise ValueError(
            "settled_transfer_effect requires a scenario_id (transfers are "
            "scenario-scoped); got None."
        )
    in_scenario = set(db.session.scalars(
        db.select(Transfer.id).where(Transfer.scenario_id == scenario_id)
    ))
    effect = Decimal("0")
    for moved in all_events():
        if moved.kind is not Kind.TRANSFER or moved.shares[0].plan.id not in in_scenario:
            continue
        left, reached = moved.sides
        effect += moved.amount if reached.account_id == account_id else Decimal("0")
        effect -= moved.amount if left.account_id == account_id else Decimal("0")
    return effect


def posted_purchase_effect(account_id: int, scenario_id: int) -> Decimal:
    """Return an account's net effect from its payments and its posted purchases.

    Over every payment through THIS ACCOUNT, and every purchase through it that
    its bank has taken (the account the money moved through, ruling
    **R-BAL75**), for a plan in *scenario_id*, sum each amount signed by the
    PLAN's type -- ``+amount`` under an income row, ``-amount`` under an
    expense -- whatever the plan's state, cancelled and deleted included
    (step#6230).  **Money's direction is its plan's** (plan step
    ``balance:X-bi-3b``, ruling **R-BAL35**), and a plan row books nothing of
    its own (ruling **R-BAL80**), so this is the whole of an ordinary
    transaction family's cash.

    **SIGNED**: ruling **bank_import:R-II** made a merchant credit a NEGATIVE
    purchase, whose cash leg is POSITIVE because the money arrived.  The sign
    rule is arithmetic over the figure, total over both directions.

    Args:
        account_id: The real account whose dated movements to sum.
        scenario_id: The scenario to scope to.

    Returns:
        The signed net effect of the account's payments and posted purchases.

    Raises:
        ValueError: If *scenario_id* is ``None``, as
            :func:`settled_transfer_effect` says.
    """
    if scenario_id is None:
        raise ValueError(
            "posted_purchase_effect requires a scenario_id (transactions are "
            "scenario-scoped); got None."
        )
    income_type_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
    is_income = {
        row.id: row.transaction_type_id == income_type_id
        for row in db.session.execute(
            db.select(Transaction.id, Transaction.transaction_type_id)
            .where(Transaction.scenario_id == scenario_id)
        )
    }
    effect = Decimal("0")
    for moved in all_events():
        if moved.kind is Kind.TRANSFER or moved.side.account_id != account_id:
            continue
        if moved.kind is Kind.PURCHASE and moved.side.bank_day is None:
            continue
        for share in moved.shares:
            if share.plan.id in is_income:
                effect += share.amount if is_income[share.plan.id] else -share.amount
    return effect


def paid_transfer_sides(account_id: int, scenario_id: int) -> list[tuple[date, Decimal]]:
    """Return ``(bank day, signed effect)`` for each Paid transfer's side on an account.

    The transfers in *scenario_id* that are Paid and not deleted, each side at
    the transfer's one figure: ``+`` where the money reached the account, ``-``
    where it left.  A transfer closed at ``$0.00`` moved nothing and has no side
    here (ruling **R-BAL82**).

    Args:
        account_id: The account.
        scenario_id: The scenario to scope to.

    Returns:
        One pair a side.
    """
    effects = []
    for transfer in db.session.query(Transfer).filter(
        Transfer.scenario_id == scenario_id,
        Transfer.is_deleted.is_(False),
        Transfer.status_id.in_(settled_status_ids()),
    ):
        for moved in events_of(transfer):
            left, reached = moved.sides
            effects += [
                (side.bank_day.day, effect)
                for side, effect in ((left, -moved.amount), (reached, moved.amount))
                if side.account_id == account_id
            ]
    return effects


def paid_transfers_effect(account_id: int, scenario_id: int) -> Decimal:
    """Return an account's net effect from its Paid transfers: :func:`paid_transfer_sides`'."""
    return sum(
        (effect for _day, effect in paid_transfer_sides(account_id, scenario_id)),
        Decimal("0"),
    )


def counted_moves(txn: Transaction) -> list[tuple[int, date, Decimal]]:
    """Return ``(account, day, signed cash)`` for all of *txn*'s money the ledger books.

    Its payment, on the day it happened, and each purchase its bank has taken, on
    the bank's day; one the bank has not taken books nothing yet.  Signed ``+``
    for an income row and ``-`` for an expense, whatever the row's state: a plan
    row books nothing of its own (ruling **R-BAL80**), and what became of the
    plan changes none of it (step#6230).

    Args:
        txn: The bill, paycheck or envelope.  A payment a bank line dated is not
            read here, and fails by name.

    Returns:
        One entry a payment or purchase.
    """
    moves = []
    for moved in events_of(txn):
        if moved.kind is Kind.PAYMENT:
            day = moved.happened_on
        elif moved.side.bank_day is not None:
            day = moved.side.bank_day.day
        else:
            continue
        moves.append((
            moved.side.account_id, day, moved.amount if txn.is_income else -moved.amount,
        ))
    return moves
