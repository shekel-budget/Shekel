"""What is spent and what is left on each plan: ``plan/<plan>/<figure>``.

A plan is a row of ``budget.transactions`` or one side of a transfer, named as a grid cell names
it.  Each has:

* ``budgeted``: its amount, with what earlier envelopes carried into it;
* ``counts``: what was recorded for it once it is settled, and its amount until then;
* ``held``: what it still moves its account by, signed: an open envelope's unspent budget, and
  nothing once it is settled.

An envelope that holds purchases also has ``spent``, ``spent-on-cards`` and ``left``, below zero
where more was spent than planned, and a row an earlier envelope was carried into has
``carried-from-<that row>``.  All are the whole plan's, however many paychecks it was paid in: what
a cell shows of one is the page's own figure.
"""

from collections.abc import Iterator, Sequence
from decimal import Decimal

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import cash_ledger, entry_service
from app.services.balance_at import BalanceContext
from app.services.money_moved import Share, recorded_for_each
from app.services.movement_account import owner_accounts
from app.services.planned_and_spent import planned_amounts
from app.services.row_valuation import fixed_contribution
from app.services.transfer_legs import PlanItem, cell_key, parent_of, side_legs
from app.utils.balance_predicates import is_projected
from tests.figures.names import plan_name
from tests.figures.owners import Owner


def read(owner: Owner) -> "Iterator[tuple[tuple[str, str], Decimal]]":
    """Yield each figure of each plan of the owner's that is not deleted, a cancelled one too.

    Each is asked of the function that answers it for a whole set, once, on one amount basis.
    """
    ctx = BalanceContext.build(owner.user_id)
    rows, basis = planned(Transaction, ctx), ctx.amounts()
    items: "list[PlanItem]" = [
        *rows, *(side for transfer in planned(Transfer, ctx) for side in side_legs(transfer)),
    ]
    money = cash_ledger.money_by_key(items, basis)
    for figure, amounts in (
        ("budgeted", planned_amounts(money)),
        ("counts", {
            key: money[key].planned if recorded is None else recorded
            for key, recorded in (
                (cell_key(item), fixed_contribution(parent_of(item))) for item in items
            )
        }),
    ):
        for key, amount in amounts.items():
            yield (plan_name(key), figure), amount
    for item, amount in cash_ledger.planned_deltas(items, basis).items():
        yield (plan_name(cell_key(item)), "held"), amount
    yield from _carried(cash_ledger.carries_by_key(items, basis))
    accounts = owner_accounts(owner.user_id)
    for row, recorded in zip(rows, recorded_for_each(rows), strict=True):
        if _says_what_is_left(row, recorded):
            for figure, amount in (
                ("spent", money[row.id].spent),
                ("spent-on-cards", entry_service.spent_on_a_card(recorded, accounts)),
                ("left", -money[row.id].variance),
            ):
                yield (plan_name(row.id), figure), amount


def _says_what_is_left(row: Transaction, recorded: "Sequence[Share]") -> bool:
    """Whether a page says what is left of *row*: one that something was bought for, one unpaid
    that was paid in part, and the money set aside for one-time expenses."""
    return (
        any(share.is_purchase for share in recorded) or row.takes_one_time_expenses
        or bool(recorded) and is_projected(row)
    )


def _carried(carries_by_key: "dict") -> "Iterator[tuple[tuple[str, str], Decimal]]":
    """Yield what each envelope before a plan left it."""
    for key, carries in carries_by_key.items():
        for carry in carries:
            yield (plan_name(key), f"carried-from-{plan_name(carry.source.id)}"), carry.amount


def planned(
    model: "type[Transaction] | type[Transfer]", ctx: BalanceContext,
) -> "list[Transaction] | list[Transfer]":
    """Return the owner's rows of *model* in the scenario *ctx* reads, none deleted, by id."""
    return (
        db.session.query(model)
        .filter(
            model.user_id == ctx.user_id,
            model.scenario_id == ctx.scenario_id,
            model.is_deleted.is_(False),
        )
        .order_by(model.id)
        .all()
    )
