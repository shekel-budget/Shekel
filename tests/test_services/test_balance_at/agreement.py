"""What each unpaid saved row says, beside what its schedule says (step#5219).

**Step#5221 stops saving an unpaid row that nobody touched** and works it out from its schedule
instead, so nothing may move only if the two agree now.  :func:`disagreements` works every
occurrence out as that step would and names each difference, both ways:

* a saved row whose schedule says something else of it, field by field, its price too;
* a saved row at a place its schedule does not name;
* a place its schedule names in a saved paycheck that no row answers.

**Only a row nobody touched is compared** (:func:`app.services.pay_period_discards.regenerable`):
one its owner changed keeps its record at step#5221, and says what they made it say.  A card's
worked-out payment is compared in all but its price, which only the card's running balance gives.

Beside this package's tests because the walk it compares with is private to the package.  The
cases that show each difference is seen are in ``test_what_is_unpaid.py``, and
``tests/manual/verify_unpaid_rows_agree.py`` runs it on a copy of production.
"""

from decimal import Decimal
from typing import NamedTuple

from app.exceptions import AmountUnresolvable
from app.services.balance_at import BalanceContext, unpaid
from app.services.balance_at._cash_estimate import _is_card_payment, _priced_walks
from app.services.balance_at._definition_walk import (
    as_its_item, unwritten_occurrences_each, WalkedPaychecks,
)
from app.services.balance_at._owner_definitions import owner_definitions
from app.services.cash_ledger import amounts_by_key_or_none
from app.services.pay_period_discards import regenerable
from app.services.recurrence import definition_recurs
from app.services.recurring_definition import read_definition
from app.services.transfer_legs import cell_key
from app.services.unpaid_item import ItemKey, UnpaidItem

#: What a :class:`Disagreement` names when there is nothing to compare field by field.
NO_ROW = "no row"
NOT_NAMED = "not named by its schedule"


class Disagreement(NamedTuple):
    """One thing a saved row and its schedule do not agree on.

    Attributes:
        key: The item.
        what: The field, :data:`NO_ROW` or :data:`NOT_NAMED`.
        saved: What its row says; ``None`` where there is none.
        worked_out: What its schedule says; ``None`` where it says nothing.
    """

    key: ItemKey
    what: str
    saved: object = None
    worked_out: object = None


class Compared(NamedTuple):
    """The whole comparison, with how much it compared.

    Attributes:
        disagreements: Every difference, empty where the two agree.
        rows: How many saved rows were compared.
        prices: How many of those had their prices compared.
    """

    disagreements: list[Disagreement]
    rows: int
    prices: int


def disagreements(ctx: BalanceContext) -> Compared:
    """Compare every untouched unpaid row of the pass's owner with its schedule.

    Args:
        ctx: The read pass.

    Returns:
        The :class:`Compared`.
    """
    untouched = [
        item for item in unpaid(ctx).items
        if item.definition is not None and definition_recurs(item.definition)
        and regenerable(item.record)
    ]
    worked_out = _worked_out({
        (item.key.table, item.definition.id): item.definition for item in untouched
    }, ctx)
    found = [Disagreement(item.key, NO_ROW, worked_out=item.days) for item in with_no_row(ctx)]
    prices = 0
    for item in untouched:
        named = worked_out.get(item.key)
        if named is None:
            found.append(Disagreement(item.key, NOT_NAMED, saved=item.days))
            continue
        saved, says = _facts(item), _facts(named)
        if not _is_card_payment(item.definition):
            prices += 1
            saved["price"], says["price"] = _saved_price(item, ctx), _worked_out_price(named, ctx)
        found.extend(
            Disagreement(item.key, field, saved[field], says[field])
            for field in saved if saved[field] != says[field]
        )
    return Compared(found, rows=len(untouched), prices=prices)


def with_no_row(ctx: BalanceContext) -> tuple[UnpaidItem, ...]:
    """Return what the owner's schedules name in the saved paychecks that no row answers.

    The walk a loan's plan counts such a payment by (``_plan_definitions``), over every
    definition.  A row in ANY state answers its place, one its owner deleted too.

    Args:
        ctx: The read pass.

    Returns:
        The items, definition by definition and ascending in each; ``()`` for an owner with no
        saved paycheck.
    """
    horizon = ctx.calendar().horizon()
    if horizon is None:
        return ()
    held = owner_definitions(ctx)
    walked = unwritten_occurrences_each(
        [*held.transactions, *held.transfers], ctx,
        through=horizon, paychecks=WalkedPaychecks.SAVED_OR_PROJECTED,
    )
    return tuple(
        item for items in walked for item in items if not item.paychecks.planned_for.is_projected
    )


def _worked_out(definitions: dict, ctx: BalanceContext) -> dict[ItemKey, UnpaidItem]:
    """Return every item *definitions*' schedules name in a saved paycheck, by its key.

    Read as a generate pass reads them (:func:`read_definition`), a loan's payoff ending the
    payments to it.
    """
    items = [
        as_its_item(definition, reading.resolved, placement)
        for definition in definitions.values()
        for reading in (read_definition(definition, ctx),)
        for placement in reading.placements
        if placement.period is not None and placement.period.period_id is not None
    ]
    return {item.key: item for item in items}


def _facts(item: UnpaidItem) -> dict[str, object]:
    """Return what *item* says of itself but its price, by name."""
    says = item.definition if item.record is None else item.record
    return {
        **item.days._asdict(),
        "paycheck": tuple(period.period_id for period in item.paychecks),
        "accounts": item.accounts,
        "series_number": item.series_number,
        "name": item.name,
        "category_id": says.category_id,
    }


def _saved_price(item: UnpaidItem, ctx: BalanceContext) -> Decimal | None:
    """Return what its row is worth, or ``None`` where nothing prices it."""
    plan = item.sides()[0].plan
    return amounts_by_key_or_none([plan], ctx.amounts())[cell_key(plan)]


def _worked_out_price(item: UnpaidItem, ctx: BalanceContext) -> Decimal | None:
    """Return what its definition gives it with no row, or ``None`` where nothing does."""
    try:
        ((_definition, (priced,)),) = _priced_walks([(item.definition, [item])], ctx)
    except AmountUnresolvable:
        return None
    return priced.cash
