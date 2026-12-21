"""Shekel Budget App -- what a calendar SPAN holds, loaded once per build.

The analytics calendar builds a month card, or twelve of them for the year
overview, from one span's items: the plan rows and transfer legs that can be
drawn inside it, each one's two figures, the day each is drawn on, and, past the
owner's last saved paycheck, the occurrences the cash fold estimates there
(plan step ``pay_calendar:C9``, task plan#3945, closing ledger row
**N-394**).  :func:`span_items` loads them once and :class:`SpanItems`
carries them, so every month summary reads one answer.

**Its own module because the ceiling said so** (``calendar_service`` stood at
1,049 lines with the estimated occurrences added, past pylint's 1,000): the
loading of a span's items is the one part of that module that is about WHICH
items a span holds rather than how a month is drawn from them.

Owner scoping is the caller's precondition, stated on
:func:`query_transactions_for_range`.  Pure-function service: no Flask
imports, no database writes.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import joinedload, selectinload

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import balance_at, cash_ledger
from app.services.balance_at import BalanceContext, EstimatedFlow
from app.services.calendar_day_flows import ItemFigures
from app.services.cash_flow_set import (
    CashFlowSet,
    DrawnSpan,
    PlanScope,
    StatusBand,
    leg_accounts_shown,
    load_plan_items,
)
from app.services.grid_view_service import draws_blank, pays_nothing
from app.services.pay_calendar import PeriodWindow
from app.services.status_seam import card_paid_on
from app.services.transaction_service import retained_amounts_by_key
from app.services.transfer_legs import PlanItem, TransferLeg, cell_key


@dataclass(frozen=True)
class SpanItems:
    """Everything one calendar span holds, resolved once for the whole build.

    The year overview builds twelve summaries from one span, and the month
    view one, so these are loaded once and read by every summary.

    **It carried the paychecks the span touches until plan task plan#2959**,
    the window the rows were selected by and placed through (plan step C2-f1,
    which made it one resolution where the rows' load and the period strip had
    each asked, ledger row **P36**'s shape).  The rows are selected by a window
    built from them (:func:`query_transactions_for_range`) and each is placed on
    :attr:`days`, read off the pass's own calendar, so nothing read the field
    after that task and it went.

    Attributes:
        transactions: The plan ITEMS that can be drawn inside the span
            (:func:`query_transactions_for_range`) -- rows and, since leaf
            ``balance:X-bi-6-1b``, transfer legs -- less the card payments
            with nothing to pay (:func:`_with_something_to_pay`).
        figures: Each item's :class:`~app.services.calendar_day_flows
            .ItemFigures`, what it comes to in all and what it moves on the
            balance account, keyed by
            :func:`~app.services.transfer_legs.cell_key` and resolved ONCE
            (plan step X-au-c2).  Beside the rows rather than recomputed per
            month because the salary producer behind it runs the paycheck
            engine over the owner's entire pay-period set (finding **N-228**),
            so a per-month valuation would run it twelve times for one answer;
            in one record with them because the rows and their prices are one
            fact, and two arguments are two things a caller can mismatch
            (:class:`~app.services.cash_ledger.AmountBasis`).
        days: The day each item is drawn on, keyed as :attr:`figures`
            is and resolved ONCE for the build (:func:`_drawn_days`), so the
            twelve months of the year overview read one answer.
        estimated: The ESTIMATED occurrences past the last saved paycheck,
            each drawn from the side the set shows (:func:`_estimated_flows`),
            the items no row exists for there, less the same card payments;
            empty for a span inside the saved schedule.
    """

    transactions: list[PlanItem]
    figures: dict[int | tuple[int, int], ItemFigures]
    days: dict[int | tuple[int, int], date]
    estimated: list[EstimatedFlow]


def span_items(
    cash_flow: CashFlowSet,
    balance_ctx: BalanceContext,
    first_day: date,
    last_day: date,
) -> SpanItems:
    """Load everything the span ``[first_day, last_day]`` holds for *cash_flow*.

    Args:
        cash_flow: The owner's cash-flow set; the CALLER owns its ownership
            check (:func:`query_transactions_for_range`).
        balance_ctx: The read pass for that same owner: its calendar answers
            which paychecks the span touches, its scenario scopes the rows,
            its amount basis prices them, its cash folds date them and hold
            the estimate.
        first_day: Inclusive first day of the span.
        last_day: Inclusive last day of the span.

    Returns:
        The span's :class:`SpanItems`.
    """
    periods = balance_ctx.calendar().overlapping(first_day, last_day)
    loaded = query_transactions_for_range(
        cash_flow, balance_ctx.scenario_id, periods, first_day, last_day,
    )
    figures = _figures(loaded, cash_flow, balance_ctx)
    transactions = _with_something_to_pay(loaded, figures)
    return SpanItems(
        transactions=transactions,
        figures=figures,
        days=_drawn_days(transactions, balance_ctx),
        estimated=_estimated_flows(cash_flow, balance_ctx, first_day, last_day),
    )


def _with_something_to_pay(
    items: list[PlanItem], figures: dict[int | tuple[int, int], ItemFigures],
) -> list[PlanItem]:
    """Return *items* without the unpaid card payments that have nothing to pay.

    **A day draws what will move or has moved** (ruling plan#5174), and a
    card's payment is made for every payday whether or not the card owes
    anything by then, so each paycheck it owed nothing in drew "Transfer to
    Visa $0".  The grid's rule for the cell it leaves blank
    (:func:`~app.services.grid_view_service.draws_blank`), so the payment is
    back the moment it has a figure, and one marked Paid at ``$0.00``, a record
    of paying nothing, is drawn.  Each one left out moved ``$0.00``, so no
    day's, month's or year's figure changes.

    Args:
        items: The span's loaded items.
        figures: Their figures (:func:`_figures`), covering every item.

    Returns:
        The items a day draws, in their order.
    """
    retained = retained_amounts_by_key(items)
    return [
        item for item in items
        if not draws_blank(
            item, figures[cell_key(item)].whole, retained[cell_key(item)],
        )
    ]


def _figures(
    items: list[PlanItem], cash_flow: CashFlowSet, balance_ctx: BalanceContext,
) -> dict[int | tuple[int, int], ItemFigures]:
    """Return ``{cell_key: the item's two figures}`` over a build's items.

    **Two questions, so two producers, and neither is worked out from the
    other** (ruling plan#4938): what an item comes to in all is a fact about
    the item (:func:`~app.services.cash_ledger.whole_amounts_by_key`), and what
    it moves on the balance account is a fact about its movements there
    (:func:`~app.services.balance_at.cash_moved_by_item`, the grid's subtotals
    taken by item).  Both read the pass's ONE basis (plan step X-au-c2b) and
    both key an item by :func:`~app.services.transfer_legs.cell_key` -- an
    ``int`` and a tuple cannot collide, so one dict serves both shapes.

    Args:
        items: The build's plan items, :func:`query_transactions_for_range`'s
            list.
        cash_flow: The set they were loaded for, whose balance account's money
            the totals count.
        balance_ctx: The read pass.

    Returns:
        The map, covering every item.
    """
    moved = balance_at.cash_moved_by_item(items, cash_flow.balance, balance_ctx)
    return {
        key: ItemFigures(whole=whole, on_balance=moved[key])
        for key, whole in cash_ledger.whole_amounts_by_key(
            items, balance_ctx.amounts(),
        ).items()
    }


def _drawn_days(
    items: list[PlanItem], balance_ctx: BalanceContext,
) -> dict[int | tuple[int, int], date]:
    """Return ``{cell_key: the day the item is drawn on}`` over a build's items.

    **The day its own account counts it from** (plan task plan#2959,
    :func:`~app.services.balance_at.plan_item_day`): its paycheck's attribution
    day, or, for an item a card counts from its own date (ruling plan#2926),
    that date, marked or not (ruling plan#4575), on checking's calendar as on
    the card's (ruling plan#4576).  Asked of the account that counts it
    (:func:`_counted_on`: the card a row was put on, else the account it is
    filed on), through the pass whose calendar answered which
    paychecks the span touches, so an item is placed by the same derived spans
    it was selected by (plan step C2-f1, finding **P12**).  It was the
    paycheck's clamp for every item until that task, so $800.00 on the card
    bought Jan 14 with its row in the Jan 16 paycheck was drawn on Jan 16 while
    the card's balance line stepped on Jan 14.

    **Where it stops, and it is an open fork rather than a settled rule**
    (finding **N-58**, plan#1194, the developer's to rule).  The balance line
    under the cells is the cash fold: it steps a SETTLED row on the day its
    money was recorded (``settled_on``, the display-timezone civil day since
    ruling R-DH (b)) and a still-projected one on its paycheck's day no earlier
    than ``as_of + 1`` (ruling R-G).  Neither is always this day, so a chip and
    its own balance step can sit days apart on every account -- median 2, p75 7,
    max 25 over 126 settled Checking rows, re-measured 2026-08-28 (N-42).  A
    card's item counted from its own date is the exception while it is planned:
    ruling R-G never floors it, so its chip and its step are one day, but for
    one dated by the day the card's books opened, which the opening already
    holds and which steps nothing.

    Args:
        items: The build's plan items, :func:`query_transactions_for_range`'s
            list.
        balance_ctx: The read pass.

    Returns:
        The map, covering every item.
    """
    return {
        cell_key(item): balance_at.plan_item_day(
            item, _counted_on(item), balance_ctx,
        )
        for item in items
    }


def _counted_on(item: PlanItem) -> Account:
    """Return the account whose day *item* is drawn on: the card it was put on, else its own.

    **A row Credit put on the card is filed on checking and its money is on the
    card** (plan task plan#5095), so the card counts it, from its own date.
    Asked of the account it is filed on until that task, a checking bill dated
    Jan 14 in the Jan 16 paycheck, Credit pressed, was drawn Jan 16 on both
    calendars while the card owed it from Jan 14, and one dated Jan 31 in the
    Feb 13 paycheck was drawn in February while January's card balance fell.

    Args:
        item: A row, with ``entries`` loaded, or a transfer leg.

    Returns:
        The account: a leg's own side; a row's card where it is Paid on one
        (:func:`~app.services.status_seam.card_paid_on`), else the account it
        is filed on.

    Raises:
        ValueError: From ``status_seam.covering_movement_of``, on a row
            holding two covering movements.
    """
    if isinstance(item, TransferLeg):
        return item.account
    return card_paid_on(item) or item.account


def query_transactions_for_range(
    cash_flow: CashFlowSet,
    scenario_id: int,
    periods: PeriodWindow,
    first_day: date,
    last_day: date,
) -> list[PlanItem]:
    """Load the plan items that can be drawn on a day of ``[first_day, last_day]``.

    **The items are the PAYCHECK's across the owner's cash-flow set --
    checking and its cards -- not one account's** (developer ruling
    ``credit_card:R-CC16``, plan step CC-4-3), and since leaf
    ``balance:X-bi-6-1b`` (ruling **R-BAL86**) they are the set's OWN rows
    plus one LEG per transfer, read off the parent in ``budget.transfers``
    rather than off a shadow row: :func:`~app.services.cash_flow_set
    .own_rows_clause` selects every member's plan rows and no shadow, and
    each transfer the set touches is drawn from the side
    :func:`~app.services.cash_flow_set.leg_accounts_shown` names (ruling
    ``R-CC23``: once, from the balance line's side, when both endpoints are
    members) -- an expense leg on checking's calendar, an income leg on the
    card's, exactly the two shadow rows' types.  It was
    ``Transaction.account_id == account_id``, which dropped the phone bill
    that lives on the card from the month it is due in; then the
    paycheck-rows clause, which carried the near-side shadow in as a row.

    **And a row filed outside the set with money on the balance account**
    (ruling plan#4938): a Savings bill marked Paid from checking, or Savings
    income received into checking.  The day totals count that money, as the
    grid's do, so the row it belongs to is drawn, with its own account's chip;
    neither was until plan task plan#4808.

    **It TAKES the window rather than resolving one** (plan step C2-f1).  Its
    caller (:func:`span_items`) already holds the answer -- the calendar
    renders it as the period strip -- and the calendar's two entries each
    recomputed it here from the same three arguments, so a render carried two
    answers to "which paychecks does this span touch" with nothing holding
    them equal: ledger row **P36**'s shape inside one module, answered as
    ruling R-Q and plan step C2-c answered it for the balance seam.

    **Fetches what can LAND in the span** (:class:`~app.services.cash_flow_set
    .DrawnSpan`, plan task plan#2959): every balance-contributing item filed in
    one of *periods* or dated inside the span.  An item is drawn on the day its
    account counts it from (:func:`_drawn_days`): its paycheck's clamped
    attribution day, inside the paycheck, or, for an item a card counts from its
    own date, that date, which can fall outside it.  Fetched by period
    membership alone until that task, $50.00 on the card dated Jan 31 with its
    row in the Feb 13 paycheck was missing from January, the month the card
    counts it in, and drawn in February.  The day fold then keeps each loaded
    item for the single month its day falls in, so a period straddling two
    months splits its rows across them without double-counting, and an item
    dated in the span whose day is its paycheck's elsewhere is drawn there.

    **The calendar's scope, stated once** (plan step **plan#2130**): the set,
    the scenario, these paychecks, balance-contributing, every type -- which
    :func:`~app.services.cash_flow_set.load_plan_items` turns into the rows'
    query and the transfers' alike, the rows in id order then the sides.  The
    row query carried no ``ORDER BY`` until that step, so two ROWS of one
    type and one magnitude on one day, which
    :func:`~app.services.calendar_day_flows.order_for_display` does not tell
    apart, were listed in whatever order the planner returned them.

    Eager-loads category, status, template -> recurrence_rule, pay_period
    and entries (an item's figure, its drawn status and its chips read them)
    on the rows to prevent N+1 queries downstream.  A leg reads its
    transfer's own columns and ``lazy="joined"`` relationships alone, so the
    transfers take no load (task plan#4569; they took the loader's pricing
    chain until then, which the amount model's door loads).

    Per F-3 / HIGH-02 / W-065, the item set is constrained by
    :func:`~app.utils.balance_predicates.balance_contributing_clause`
    (``is_deleted=False AND status_id NOT IN (Credit, Cancelled)``), the
    :attr:`~app.services.cash_flow_set.StatusBand.BALANCE_CONTRIBUTING` band
    the loader states once over ``Transaction`` for the rows and ``Transfer``
    for the legs' parents, rather than the prior inline
    ``is_deleted=False``-only gate.  This is the locked Choice-2 semantic
    from ``remediation_follow_up_plan.md`` Section 2: calendar day cells
    display realized payments at their settled date, so the predicate
    is "balance-contributing" (Projected + Settled, excludes Credit and
    Cancelled) -- intentionally wider than the grid period subtotal's
    Projected-only predicate.  The two surfaces diverge by design.

    **``user_id`` is gone, so OWNER SCOPING is a precondition on the caller
    rather than a filter here** -- stated because an unstated one is how a
    scoping check goes missing.  Both calendar entries take *cash_flow* from
    ``resolve_analytics_cash_flow_set(user_id, ...)``, whose every member
    passed the owner's admission test, and *periods* off a
    ``BalanceContext`` built for that same owner, so both keys are already
    theirs.

    Args:
        cash_flow: The owner's cash-flow set, whose members' items to load;
            the CALLER owns its ownership check.
        scenario_id: The budget scenario the items live in.
        periods: The pay periods the span touches, resolved once by the caller
            off its own ``BalanceContext``, which is what scopes them.
        first_day: Inclusive first day of the span.
        last_day: Inclusive last day of the span.

    Returns:
        The plan items: the matching
        :class:`~app.models.transaction.Transaction` rows by id, then the
        legs of the matching transfers, their records not pre-loaded
        (ruling **plan#2136**).
    """
    return load_plan_items(
        PlanScope(
            cash_flow=cash_flow,
            scenario_id=scenario_id,
            window=DrawnSpan(
                tuple(p.period_id for p in periods), first_day, last_day,
            ),
            band=StatusBand.BALANCE_CONTRIBUTING,
            expenses_only=False,
            money_on_balance=True,
        ),
        (
            joinedload(Transaction.category),
            joinedload(Transaction.status),
            joinedload(Transaction.template).joinedload(
                TransactionTemplate.recurrence_rule,
            ),
            joinedload(Transaction.pay_period),
            selectinload(Transaction.entries),
        ),
        (),
    )


def _estimated_flows(
    cash_flow: CashFlowSet,
    balance_ctx: BalanceContext,
    first_day: date,
    last_day: date,
) -> list[EstimatedFlow]:
    """Return the set's estimated occurrences in the span, each from the side it shows.

    **The rows' twin past the last saved paycheck** (plan step
    ``pay_calendar:C9``, task plan#3945, closing ledger row **N-394**).  No
    row exists there for :func:`query_transactions_for_range` to load, and
    the balance line under the cells folds each member's ESTIMATED tier, so
    the cells read that same list
    (:func:`~app.services.balance_at.cash_estimated_flows`) and a projected
    month's entries, totals and balance reconcile as a saved month's do.  The
    scope is the rows': a transaction template's occurrence is on the member
    its rows live on, and a transfer template's is drawn from the side
    :func:`~app.services.cash_flow_set.leg_accounts_shown` names for a written
    transfer (ruling ``credit_card:R-CC23``).  A card's payment estimated to
    pay nothing is left out as its row is (:func:`_with_something_to_pay`).

    Args:
        cash_flow: The owner's cash-flow set; the CALLER owns its ownership
            check, as for the rows.
        balance_ctx: The read pass whose cash folds the balance line reads.
        first_day: Inclusive first day of the span.
        last_day: Inclusive last day of the span.

    Returns:
        The flows, member by member in the set's order; empty for a span
        inside the saved schedule.
    """
    shown: list[EstimatedFlow] = []
    for member in cash_flow.members:
        for flow in balance_at.cash_estimated_flows(
            member, balance_ctx, first_day, last_day,
        ):
            if isinstance(flow.template, TransferTemplate) and (
                member.id not in leg_accounts_shown(cash_flow, flow.template)
            ):
                continue
            if pays_nothing(flow.template, flow.priced.cash):
                continue
            shown.append(flow)
    return shown


__all__ = ["SpanItems", "query_transactions_for_range", "span_items"]
