"""
Shekel Budget App -- What the Analytics Reports Ask Alike

The rules the Spending report (:mod:`app.services.spending_report_service`) stands on, and
the window rules it shares with the Income Statement
(:mod:`app.services.ledger_report_service`), each stated once:

* :func:`query_expenses` -- the expense items of a window: the owner's plan rows and the
  expense side of each transfer that hold money of checking's or of a card's, or the plans
  filed on those accounts that are closed, as the caller asks.  What is spending, and what
  is not, is said there.
* :func:`counted_for` and :func:`accounts_counted` -- how much of an item is spending, and
  the accounts that part left.
* :func:`payment_timeliness_from_txns` -- how many of a window's bills were paid on time,
  and how early or late on average.
* :func:`category_names` -- an item's group and category, or "Uncategorized".
* :func:`signed_pct` -- a signed figure as a percent of a base, or none where the base has
  no percent that means anything.
* :func:`validate_window`, :func:`calendar_window_bounds` and :func:`window_label` -- what
  a pay-period, month or year window needs, spans and is called.

**No figure of an item is worked out here** (ruling#1983, step#6232): what was spent on it
is :func:`app.services.money_moved.spent_on`'s, or :func:`~app.services.money_moved.spent_from`'s
where part of it counts, and what it was planned at the amount model's
(:func:`app.services.cash_ledger.amounts_by_key`), each asked of its parent.

No Flask import; the only side effects are :func:`query_expenses`' reads.
"""

import calendar as cal_mod
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import joinedload, selectinload

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import pays_a_card
from app.services.balance_at import BalanceContext
from app.services.cash_flow_set import (
    AttributionSpan,
    CashFlowSet,
    Paychecks,
    PlanBand,
    PlanScope,
    load_plan_items,
)
from app.services.money_moved import (
    payments_of_each,
    recorded_for,
    recorded_load,
    spent_from,
    spent_on,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.saved_money_day import money_day_going
from app.services.transfer_legs import PlanItem, TransferLeg, parent_of
from app.utils.balance_predicates import settled_status_ids
from app.utils.dates import pay_period_range_label
from app.utils.money import CENTS, HUNDRED, ZERO

_WINDOW_TYPES = frozenset({"pay_period", "month", "year"})


def validate_window(
    window_type: str,
    period_id: int | None,
    month: int | None,
    year: int | None,
) -> None:
    """Validate a discriminated pay-period / month / year window selector.

    Shared by the analytics window-based report services (the Spending
    report and the confirmed-ledger Income Statement) so the required-field
    rule and its error messages live in one place rather than a copy per
    surface.

    Args:
        window_type: One of ``"pay_period"`` / ``"month"`` / ``"year"``.
        period_id: The pay period id (required for ``"pay_period"``).
        month: The calendar month 1-12 (required with ``year`` for
            ``"month"``).
        year: The calendar year (required for ``"month"`` and ``"year"``).

    Raises:
        ValueError: If ``window_type`` is unknown, or a required field for
            the type is missing.
    """
    if window_type not in _WINDOW_TYPES:
        raise ValueError(
            f"Invalid window_type {window_type!r}. Must be one of "
            f"{sorted(_WINDOW_TYPES)}."
        )
    if window_type == "pay_period" and period_id is None:
        raise ValueError(
            "period_id is required when window_type is 'pay_period'."
        )
    if window_type == "month" and (month is None or year is None):
        raise ValueError(
            "Both month and year are required when window_type is 'month'."
        )
    if window_type == "year" and year is None:
        raise ValueError("year is required when window_type is 'year'.")


def query_expenses(
    cash_flow: CashFlowSet,
    ctx: BalanceContext,
    window: Paychecks | AttributionSpan,
    band: PlanBand,
) -> list[PlanItem]:
    """Load the expense items of *band* across the cash-flow set in *window*.

    **The Spending report's scope, stated once** (**step#2130**, **ruling#2218**): the
    set, the scenario, expenses only and not deleted, over the window and the band its
    caller chooses, which :func:`~app.services.cash_flow_set.load_plan_items` applies to
    the rows and the transfers alike.

    **The report asks two bands, because it asks two questions** (step#6232).

    * :attr:`~app.services.cash_flow_set.PlanBand.HOLDS_MONEY` is where the money went: an
      envelope still open counts what was bought from it so far (ruling#6876), and a bill
      closed at ``$0.00`` is not listed (ruling#6879).
    * :attr:`~app.services.cash_flow_set.PlanBand.SETTLED` is which plans missed their
      figure, which nobody knows until a plan is closed.

    It loaded the settled items for both until then.

    **The window**:

    * :class:`~app.services.cash_flow_set.Paychecks` selects by period membership, for the
      report's pay-period arm, which no route builds
      (:func:`.spending_report_service._window._series_windows`).
    * :class:`~app.services.cash_flow_set.AttributionSpan` selects the items whose
      ``COALESCE(due_date, owning period start)`` falls inside the span, across ALL the
      owner's pay periods, so an item belongs to exactly one calendar window: a bill due in
      month M is M's even when its funding period does not overlap M.

    **The items are the PAYCHECK's across the set, checking and its cards, not one
    account's** (developer ruling ``credit_card:R-CC16``): the set's own rows, and the
    EXPENSE leg of each transfer it touches, drawn once from the side
    :func:`~app.services.cash_flow_set.leg_accounts_shown` names (ruling ``R-CC23``).  The
    income leg is money arriving, which is not spending.

    **An item filed on an account outside the set is listed where money it holds moved on a
    member** (step#5116, a recorded Decision), and that money is all it counts for
    (:func:`counted_for`): $40.00 bought on the card into a Savings envelope is $40.00 of
    where the money went.  One paid wholly from Savings is not listed.  Only
    :attr:`~app.services.cash_flow_set.PlanBand.HOLDS_MONEY` asks for one: which plans missed
    their figure is asked of the set's own, since part of what was spent on a plan says
    nothing of whether it was met.

    **A payment INTO A CARD is not spending, and is left out** (developer ruling#2926,
    2026-11-05: "the Spending report counts a purchase once, as what was bought").  A
    purchase on the card is here at what was bought, in its own category; counting the
    payment that pays it off too read ``$1,600`` for ``$800`` of groceries
    (:func:`_pays_a_card`).  A transfer to any other account reads as spending.  It is
    dropped HERE rather than in the shared loader because the dashboard's bills read the
    same legs and a payment due to the card IS a bill there; and here rather than in the
    reductions below it, because every figure the report states reads this one list.

    **What it pre-loads is what the report reads of a row**: its category, its definition,
    which says whether a payday dates it, and what was recorded for it
    (:func:`~app.services.money_moved.recorded_load`).  A row's
    ``pay_period`` is not loaded: the report asks no item which paycheck it is in, and what
    pricing reads the amount model's door loads (ruling#4121).

    Args:
        cash_flow: The owner's cash-flow set, whose members' items to load.
        ctx: The report's read pass, whose scenario the items live in.
        window: The :class:`~app.services.cash_flow_set.Paychecks` (an empty one loads
            nothing and issues no statement) or the
            :class:`~app.services.cash_flow_set.AttributionSpan` to load.
        band: Which of the window's plans.

    Returns:
        The expense :class:`Transaction` rows by id, then the transfers' expense legs.
    """
    items = load_plan_items(
        PlanScope(
            cash_flow=cash_flow,
            ctx=ctx,
            window=window,
            band=band,
            expenses_only=True,
            money_on=cash_flow.member_ids if band is PlanBand.HOLDS_MONEY else (),
        ),
        (
            joinedload(Transaction.category), selectinload(Transaction.template),
            recorded_load(),
        ),
        (selectinload(Transfer.template),),
    )
    return [item for item in items if not _pays_a_card(item)]


def counted_for(item: PlanItem, cash_flow: CashFlowSet) -> Decimal:
    """Return how much of what was spent on *item* is the report's spending.

    **All of it on an item filed on a member**, whichever account paid: a $920.00 checking
    bill Savings paid is $920.00, and the page names Savings (ruling#7096).

    **The part a member paid on any other** (step#5116, a recorded Decision).  What Savings
    pays was spending when it was moved to Savings, a transfer out of the set being an item
    of its own here, so counting it again would count it twice.  $60.00 moved to Savings and
    spent from its Vacation envelope, and $40.00 on the card into the same envelope: $60.00
    for the transfer and $40.00 for the envelope.

    Args:
        item: A row or a transfer leg :func:`query_expenses` answered for *cash_flow*.
        cash_flow: The set it was asked of.

    Returns:
        The figure, below zero where refunds are more than what was bought.
    """
    if item.account_id in cash_flow.member_ids:
        return spent_on(parent_of(item))
    return spent_from(item, cash_flow.member_ids)


def accounts_counted(item: PlanItem, cash_flow: CashFlowSet) -> set[int]:
    """Return the accounts the money :func:`counted_for` *item* left.

    Args:
        item: A row or a transfer leg :func:`query_expenses` answered for *cash_flow*.
        cash_flow: The set it was asked of.

    Returns:
        Their ids.  A transfer leg's is the one it is drawn on, a member.
    """
    if isinstance(item, TransferLeg):
        return {item.account_id}
    paid_from = {share.side.account_id for share in recorded_for(item)}
    if item.account_id in cash_flow.member_ids:
        return paid_from
    return paid_from.intersection(cash_flow.member_ids)


def _pays_a_card(item: PlanItem) -> bool:
    """Return True for a transfer leg whose money goes INTO a credit card.

    The Spending report's one test of "this expense item pays a card
    off rather than buying anything" (task#2932;
    :func:`query_expenses` says why).  Decided by the FAR side of the
    transfer, the account the money leaves for: the loader keeps only a
    transfer's expense leg, the side money leaves from, so the far side is
    its ``to_account``, and a transfer out of a card is refused at the
    transfer doors (``transfer_service._validation``).  A row is never a
    payment: a purchase on the card is a row, and it is what was bought.

    Args:
        item: A row or a transfer leg from the expense load.

    The question itself is :func:`~app.services.account_projection
    .pays_a_card`'s, which the Recurring page asks of a definition
    (task#3530); this adds only that a row is never a payment.

    Returns:
        True when *item* is a :class:`~app.services.transfer_legs.TransferLeg`
        whose transfer pays a card
        (:func:`~app.services.account_projection.pays_a_card`).
    """
    return isinstance(item, TransferLeg) and pays_a_card(item.transfer.to_account)


def calendar_window_bounds(
    window_type: str, year: int, month: int | None,
) -> tuple[date, date]:
    """Return the inclusive ``(first_day, last_day)`` of a calendar window.

    Shared by the analytics window services (the Spending report and the
    confirmed-ledger Income Statement) so the month / year date-span rule is
    defined once rather than re-derived per surface.

    Args:
        window_type: ``"month"`` (spans ``month`` within ``year``) or any
            other value, treated as the full ``year``.
        year: The calendar year.
        month: The calendar month 1-12 (required for a ``"month"`` window;
            ignored for a year window).

    Returns:
        The first and last calendar dates of the month or year.
    """
    if window_type == "month":
        last_dom = cal_mod.monthrange(year, month)[1]
        return date(year, month, 1), date(year, month, last_dom)
    return date(year, 1, 1), date(year, 12, 31)


def window_label(
    window_type: str,
    month: "int | None",
    year: "int | None",
    period: DerivedPeriod | None,
) -> str:
    """Return the human label for an analytics window.

    The THIRD shared window rule, beside :func:`validate_window` and
    :func:`calendar_window_bounds`, and it is here for their reason: the
    Spending report and the confirmed-ledger Income Statement each render a
    window heading, and a rule defined per surface is a rule two surfaces can
    come to disagree about.

    **It was written TWICE, and finding that was pylint's** (plan step
    C2-f3a).  Ledger row **P47** recorded three copies of the pay-period
    REGISTER; collapsing those onto
    :func:`~app.utils.dates.pay_period_range_label` left the two enclosing
    ``_window_label`` functions structurally identical, and ``duplicate-code``
    said so.  They were the same three-arm dispatch over two window dataclasses
    that carry the same four fields -- ``StatementWindow`` and
    ``SpendingWindow`` -- and their month arms produced one string from two
    spellings (``date(...).strftime("%B")`` against an f-string format spec).
    So the register was the visible half of a whole duplicated function.

    **It takes the SCALARS rather than a window**, exactly as
    :func:`validate_window` does at the same two call sites, because the two
    dataclasses are per-surface types this module may not choose between --
    and in :func:`validate_window`'s ORDER, ``month`` before ``year``, so two
    functions called side by side at both sites cannot be read as taking their
    arguments in different orders.

    Args:
        window_type: ``"pay_period"``, ``"month"`` or ``"year"``.
        month: The calendar month 1-12, for a ``"month"`` window.
        year: The calendar year, for a ``"month"`` or ``"year"`` window.
        period: The resolved
            :class:`~app.services.pay_calendar.DerivedPeriod` for a
            ``"pay_period"`` window.  ``None`` for the calendar windows, and
            also when a pay-period window's id names none of the owner's
            periods -- which is what makes the empty string below a real
            answer rather than a fallback.

    Returns:
        ``"Feb 21 - Mar 06, 2026"`` (pay period), ``"January 2026"`` (month),
        ``"2026"`` (year), or ``""`` when a pay-period window resolved no
        period.
    """
    if window_type == "pay_period":
        if period is None:
            return ""
        return pay_period_range_label(period.start_date, period.end_date)
    if window_type == "month":
        return f"{date(year, month, 1):%B} {year}"
    return str(year)


def category_names(txn: PlanItem) -> tuple[str, str]:
    """Return the ``(group_name, item_name)`` labels for a row or a leg.

    Reads the item's category (a leg's is its parent's), falling back to
    ``("Uncategorized", "Uncategorized")`` for a row with no category.
    Shared by the year-end spending section and the unified Spending report
    so both bucket an uncategorized row under the same label.

    Args:
        txn: The row or transfer leg whose category labels to resolve.

    Returns:
        The ``(group_name, item_name)`` pair.
    """
    if txn.category is None:
        return ("Uncategorized", "Uncategorized")
    return (txn.category.group_name, txn.category.item_name)


def signed_pct(numerator: Decimal, base: Decimal) -> Decimal | None:
    """Return ``numerator / base`` as a signed 2-dp percent, or ``None``.

    **The base must be POSITIVE, and that is one rule stated HERE** (plan step
    ``bank_import:X-gj-2b-3``).  A zero base has no meaningful percentage, and
    a NEGATIVE one reports the wrong DIRECTION: spend rising from ``-50.00`` to
    ``100.00`` is a rise of ``150.00``, and ``150 / -50`` is ``-300%`` -- a
    fall of three hundred percent printed over a rise, on a chip an owner
    reads.  That is a fact about this OPERATION rather than about any caller,
    so it lives here.

    **It was ``base == ZERO`` here and ``baseline > ZERO`` at the caller**
    (``spending_report_service._types.Comparison.of``), added when ruling
    **bank_import:R-II** made a negative baseline reachable.  Two guards whose
    fail sets NEST -- the caller's strictly subsumed this one -- is the shape
    ``_income._load_line`` deleted eight files away in this same branch, and
    ``CreationBars.bar_for`` before it.  One guard now, and the caller has
    none.

    The percentage is rounded to two decimal places with ``ROUND_HALF_UP``
    (the project's money-rounding convention).

    Args:
        numerator: The signed quantity (a variance, or a vs-prior delta).
        base: The percentage base (an estimate, or a prior spend).

    Returns:
        ``(numerator / base) * 100`` quantized to 0.01, or ``None`` when
        ``base`` is not positive.
    """
    if base <= ZERO:
        return None
    return (numerator / base * HUNDRED).quantize(CENTS, rounding=ROUND_HALF_UP)


def payment_timeliness_from_txns(txns: list[PlanItem]) -> dict | None:
    """Return how many of the paid items holding a payment were paid on time.

    A bill's payment or a transfer's, and an envelope's only where it was closed on one
    (**ruling#6877**): an envelope closed from its purchases was paid on no one day, and the
    day it was closed says nothing about paying on time.  An item closed at ``$0.00`` holds
    no payment (rulings **R-BAL82**, **R-BAL90**), and one with no due date, which a transfer
    may lack, has nothing to be on time for.  Nor has a charge nobody planned
    (:func:`_nobody_planned`): beside a $60.00 bill paid on its day, $15.00 more the bank took
    under its name is no second bill, and was not late.

    **One paid in parts was paid on the day of its last payment** (a Decision on step#6239):
    $70.00 of a $120.00 bill on the 10th and $50.00 on the 20th is a bill due on the 15th paid
    five days late.  Until it is finished it is not paid, so it is counted nowhere.

    An item was paid on the day that payment happened, so the days early are
    ``due date - that day``: three for a bill due on the 15th and paid on the 12th, minus two
    for one paid on the 17th.  Zero or more is on time.  **One the bank could not take on its
    due date is on time through the next day it opens** (**ruling#7859**), and is neither early
    nor late for the wait: due on Saturday, Aug 22 and taken on Monday the 24th is zero, and
    taken on the 25th is minus three.

    Args:
        txns: The window's expense items that hold money, what was recorded for each loaded
            (:func:`query_expenses`).

    Returns:
        A dict with ``total_bills_paid``, ``paid_on_time``, ``paid_late`` and
        ``avg_days_before_due`` (a 2-dp ``Decimal``, positive when early on average), or
        ``None`` when no item holds a payment and a due date.
    """
    days_early = [
        _days_early(item, payments[-1].happened.day)
        for item, payments in zip(txns, payments_of_each(txns), strict=True)
        if item.due_date is not None and payments and not _nobody_planned(item)
        and parent_of(item).status_id in settled_status_ids()
    ]
    if not days_early:
        return None

    paid_on_time = sum(1 for days in days_early if days >= 0)
    return {
        "total_bills_paid": len(days_early),
        "paid_on_time": paid_on_time,
        "paid_late": len(days_early) - paid_on_time,
        "avg_days_before_due": (
            Decimal(sum(days_early)) / Decimal(len(days_early))
        ).quantize(CENTS, rounding=ROUND_HALF_UP),
    }


def _nobody_planned(item: PlanItem) -> bool:
    """Return whether *item* is money that moved with nothing planned for it (step#6532).

    A row no schedule wrote, planned at nothing and given no day, as one made to hold a bank's
    charge is: the payday it reads as its due date is no day anybody was to pay it on.
    """
    return (
        isinstance(item, Transaction)
        and item.is_placed
        and item.stated_due_date is None
        and item.estimated_amount == ZERO
    )


def _days_early(item: PlanItem, paid_on: date) -> int:
    """Return how many days before it was due *item* was paid, below zero where it was late.

    Args:
        item: A row or a transfer leg with a due date.
        paid_on: The day its last payment happened.

    Returns:
        The days, and zero where it was paid after its due date but no later than the next day
        the bank opens.  **Whichever way its definition sends it**: one that goes the business
        day before and was taken after had the same wait, and changing that answer moves no
        month already counted.
    """
    if item.due_date < paid_on <= money_day_going(parent_of(item), before=False):
        return 0
    return (item.due_date - paid_on).days
