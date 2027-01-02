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

from collections.abc import Iterator
from decimal import Decimal

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import cash_ledger, entry_service
from app.services.balance_at import BalanceContext
from app.services.movement_account import owner_accounts
from app.services.plan_parts import plan_parts
from app.services.planned_and_spent import PlannedAndSpent, planned_amounts
from app.services.row_valuation import fixed_contribution
from app.services.transfer_legs import PlanItem, cell_key, parent_of, side_legs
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
    yield from _envelopes(entry_service.build_entry_sums_dict(
        plan_parts(rows, ctx), money, owner_accounts(owner.user_id),
    ), money)


def _envelopes(
    sums: "dict", money: "dict[int | tuple[int, int], PlannedAndSpent]",
) -> "Iterator[tuple[tuple[str, str], Decimal]]":
    """Yield what each envelope that holds purchases spent, on cards and in all, and has left.

    *sums* are each part's, keyed by it; a plan paid in two paychecks has two, added up here.
    """
    on_cards: "dict[int | tuple[int, int], Decimal]" = {}
    for part, purchases in sums.items():
        on_cards[part.plan] = on_cards.get(part.plan, Decimal("0")) + purchases["credit"]
    for key, charged in on_cards.items():
        for figure, amount in (
            ("spent", money[key].spent), ("spent-on-cards", charged),
            ("left", -money[key].variance),
        ):
            yield (plan_name(key), figure), amount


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
