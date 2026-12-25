"""
Shekel Budget App -- What the Analytics Reports Ask Alike

The rules the Spending report (:mod:`app.services.spending_report_service`) stands on, and
the window rules it shares with the Income Statement
(:mod:`app.services.ledger_report_service`), each stated once:

* :func:`query_expenses` -- the expense items of a window: the owner's plan rows and the
  expense side of each transfer, across checking and its cards, that hold money or that
  are closed, as the caller asks.  What is spending, and what is not, is said there.
* :func:`payment_timeliness_from_txns` -- how many of a window's bills were paid by their
  due date, and how early or late on average.
* :func:`category_names` -- an item's group and category, or "Uncategorized".
* :func:`signed_pct` -- a signed figure as a percent of a base, or none where the base has
  no percent that means anything.
* :func:`validate_window`, :func:`calendar_window_bounds` and :func:`window_label` -- what
  a pay-period, month or year window needs, spans and is called.

**No figure of an item is worked out here** (ruling#1983, step#6232): what was spent on it
is :func:`app.services.money_moved.spent_on`'s, and what it was planned at the amount
model's (:func:`app.services.cash_ledger.amounts_by_key`), both asked of its parent.

No Flask import; the only side effects are :func:`query_expenses`' reads.
"""

import calendar as cal_mod
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import joinedload

from app.models.transaction import Transaction
from app.services.account_projection import pays_a_card
from app.services.cash_flow_set import (
    AttributionSpan,
    CashFlowSet,
    Paychecks,
    PlanBand,
    PlanScope,
    load_plan_items,
)
from app.services.money_moved import recorded_load
from app.services.pay_calendar import DerivedPeriod
from app.services.transfer_legs import PlanItem, TransferLeg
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
    scenario_id: int,
    window: Paychecks | AttributionSpan,
    band: PlanBand,
) -> list[PlanItem]:
    """Load the expense items of *band* across the cash-flow set in *window*.

    **The Spending report's scope, stated once** (**step#2130**, **ruling#2218**): the
    set, the scenario, expenses only and not deleted, over the window and the band its
    caller chooses, which :func:`~app.services.cash_flow_set.load_plan_items` turns into
    the rows' query and the transfers' alike.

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

    **A payment INTO A CARD is not spending, and is left out** (developer ruling#2926,
    2026-11-05: "the Spending report counts a purchase once, as what was bought").  A
    purchase on the card is here at what was bought, in its own category; counting the
    payment that pays it off too read ``$1,600`` for ``$800`` of groceries
    (:func:`_pays_a_card`).  A transfer to any other account reads as spending.  It is
    dropped HERE rather than in the shared loader because the dashboard's bills read the
    same legs and a payment due to the card IS a bill there; and here rather than in the
    reductions below it, because every figure the report states reads this one list.

    **What it pre-loads is what the report reads of an item**: a row's category and what
    was recorded for it (:func:`~app.services.money_moved.recorded_load`), and every
    transfer side's record in ONE statement (``side_records``, **ruling#2136**).  A row's
    ``pay_period`` is not loaded: the report asks no item which paycheck it is in, and what
    pricing reads the amount model's door loads (ruling#4121).

    Args:
        cash_flow: The owner's cash-flow set, whose members' items to load.
        scenario_id: The budget scenario to scope to (the caller's baseline).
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
            scenario_id=scenario_id,
            window=window,
            band=band,
            expenses_only=True,
            money_on_balance=False,
        ),
        (joinedload(Transaction.category), recorded_load()),
        (),
        side_records=True,
    )
    return [item for item in items if not _pays_a_card(item)]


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
    return isinstance(item, TransferLeg) and pays_a_card(item.transfer)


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
    """Compute on-time / late / average-days metrics over settled expenses.

    Examines the subset of *txns* that carry both ``settled_on`` and
    ``due_date`` (the only items whose timing is knowable -- an unsettled
    one has no settle day by construction; a transfer leg's is its covering
    movement's, leaf ``balance:X-bi-6-1b``).  A bill paid on or before its
    due date (``days_paid_before_due >= 0``) is on time; the average is
    signed (positive = paid early on average).  Routes through the
    ``days_paid_before_due`` property both shapes carry, which since plan
    step X-f1 subtracts two civil dates rather than converting an instant
    (ruling R-EC) -- one arithmetic, :func:`app.utils.dates
    .days_paid_before_due`.

    **An item that RECORDS nothing is not a timed bill, for a row as for a
    leg** (ruling **R-BAL90**, finding **BAL-528**, leaf
    ``balance:X-bi-6-4a``): a ``$0.00`` close holds no movement (ruling
    **R-BAL82**), nothing was paid on any day, so "days paid before due"
    has no subject.  A leg says so already -- its day IS its movement's and
    it has none -- while a ``$0.00``-closed ROW keeps a ``settled_on``
    column, so through ``X-bi-6-1b`` the row was timed and the leg was not:
    two shapes, two answers.  The gate reads the RECORD for both
    (:func:`_holds_a_record`), so they answer alike; a row with a record
    keeps its own ``settled_on`` as the day.  Dropping a $0.00 close takes
    one off the count and off whichever of on time / late it fell in, and
    shifts the unrounded average unless its days equal the rest's mean (the
    2-dp figure can round a small shift away); when it was the only timed
    item the answer becomes ``None``.  That is the one declared change (0
    such rows on the 2026-09-22 production dump).

    The caller (the Spending report's hero, the one caller) supplies the
    window's settled expenses already attributed, so this core owns only
    the paid-at/due-date gate and the counting.

    Args:
        txns: Settled expense items attributed to the window, a row's
            ``entries`` loaded (both loaders here load them).

    Returns:
        A dict with ``total_bills_paid``, ``paid_on_time``, ``paid_late``,
        and ``avg_days_before_due`` (a 2-dp ``Decimal``), or ``None`` when
        no item records a payment and carries both ``settled_on`` and
        ``due_date``.
    """
    applicable = [
        txn for txn in txns
        if txn.settled_on is not None and txn.due_date is not None
        and _holds_a_record(txn)
    ]
    if not applicable:
        return None

    paid_on_time = 0
    paid_late = 0
    total_days = 0
    for txn in applicable:
        days_before = txn.days_paid_before_due
        total_days += days_before
        if days_before >= 0:
            paid_on_time += 1
        else:
            paid_late += 1

    avg_days = (
        Decimal(str(total_days)) / Decimal(str(len(applicable)))
    ).quantize(CENTS, rounding=ROUND_HALF_UP)

    return {
        "total_bills_paid": len(applicable),
        "paid_on_time": paid_on_time,
        "paid_late": paid_late,
        "avg_days_before_due": avg_days,
    }


def _holds_a_record(item: PlanItem) -> bool:
    """Return whether *item* RECORDS a payment: a movement, not a ``$0.00`` close.

    The record of a settled item is its movements (ruling **R-BAL80**): a
    leg's is its covering movement (:attr:`~app.services.transfer_legs
    .TransferLeg.record`), a row's its family -- a bill's or a paycheck's
    covering movement, an envelope's purchases.  A ``$0.00`` close is a close
    with NO entries (ruling **R-BAL82**), which is the one settled item that
    answers ``False`` (leaf ``balance:X-bi-6-4a``, ruling **R-BAL90**).

    Args:
        item: A settled row, its ``entries`` loaded, or a leg.

    Returns:
        ``True`` when a movement records what the item paid.
    """
    if isinstance(item, TransferLeg):
        return item.record is not None
    return bool(item.entries)
