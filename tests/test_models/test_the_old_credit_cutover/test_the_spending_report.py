"""The Spending report counts each old purchase once, under its own category (finding#5540).

Before the cutover an old envelope's card purchases count twice: in the Paid
envelope, which is worth every purchase it holds (``row_valuation``), and again
as its Paid CC Payback, which the report takes for spending like any expense.
A row in status Credit counts once, but as "Credit Card: Payback", since Credit
is not settled and its payback is.  After the cutover the purchases sit on the
card under their envelope and the row is Paid on the card, so each counts once,
under Groceries (developer ruling#2926: "the Spending report counts a purchase
once, as what was bought").

**The example**, January 2026 on ``seed_periods``' calendar: Groceries dated
Jan 3 at $800.00, pressed Credit, its payback Paid Jan 20; and the Weekly
Groceries envelope holding Kroger $60.00 and Aldi $40.00 ticked CC, Paid at
their $100.00, its payback Paid Jan 20.

**Before the cutover the report is read by the rules it counts by**
(:func:`_counted`): the expenses it lists and what each counts for.  The whole
report also lists the plans that came out at another figure, which asks each
expense's definition whether one-time expenses come out of it (step#6129), and a
payback names none.  No database at head holds such a row
(``fec09e323`` made ``template_id`` NOT NULL).  After it the report itself is read.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services import spending_analysis, transaction_service
from app.services.account_resolver import resolve_cash_flow_set
from app.services.balance_at import BalanceContext
from app.services.cash_flow_set import AttributionSpan, PlanBand
from app.services.spending_report_service import SpendingWindow, compute_spending_report
from tests._cards import add_card
from tests._legacy_credit import pay_old_payback

from ._helpers import envelope, old_credit, old_flagged_purchase, scalar, upgrade

#: The old shapes are planted below step#1034's column drop, which head
#: no longer holds the columns of (``below_the_old_credit_drop``).
pytestmark = pytest.mark.usefixtures("below_the_old_credit_drop")

_JANUARY = SpendingWindow(window_type="month", month=1, year=2026)


def _report(seed_user):
    """January 2026's spent total and breakdown, off a fresh read pass."""
    report = compute_spending_report(
        BalanceContext.build(seed_user["user"].id), _JANUARY, user_settings=None,
    )
    return report.hero.spent_total, sorted(
        (group.group_name, [(item.item_name, item.amount) for item in group.items])
        for group in report.breakdown
    )


def _counted(seed_user):
    """January 2026's spent total and breakdown, off the expenses the report lists.

    In :func:`_report`'s shape, by the report's own loader, count and names.
    """
    ctx = BalanceContext.build(seed_user["user"].id)
    cash_flow = resolve_cash_flow_set(ctx.user_id)
    listed = spending_analysis.query_expenses(
        cash_flow, ctx, AttributionSpan(date(2026, 1, 1), date(2026, 1, 31)),
        PlanBand.HOLDS_MONEY,
    )
    groups = defaultdict(lambda: defaultdict(Decimal))
    for item in listed:
        group_name, item_name = spending_analysis.category_names(item)
        groups[group_name][item_name] += spending_analysis.counted_for(item, cash_flow)
    return sum(sum(items.values()) for items in groups.values()), sorted(
        (group_name, sorted(items.items())) for group_name, items in groups.items()
    )


def _paid_on_jan_20(row_id):
    """Mark the payback *row_id* Paid on Jan 20 at its plan, committed."""
    pay_old_payback(db.session.get(Transaction, row_id), date(2026, 1, 20))
    db.session.commit()


def test_each_old_purchase_counts_once_under_groceries(seed_user, seed_periods):
    """$1,000.00 spent before, $900.00 after, every dollar of it Groceries.

    Before: the envelope's $100.00 as Groceries, and the paybacks' $100.00 +
    $800.00 = $900.00 as Credit Card: Payback, so $1,000.00, the envelope's
    purchases counted twice.  After: the envelope's $100.00 and the row's
    $800.00, both Groceries: 100.00 + 800.00 = $900.00.
    """
    add_card(seed_user)
    owner_id = seed_user["user"].id
    _, row_payback = old_credit(seed_user, seed_periods[0])
    weekly = envelope(seed_user, seed_periods[0])
    old_flagged_purchase(weekly, owner_id, "60.00")
    old_flagged_purchase(weekly, owner_id, "40.00")
    db.session.commit()
    transaction_service.settle_transaction(weekly)
    db.session.commit()
    _paid_on_jan_20(row_payback.id)
    _paid_on_jan_20(scalar(
        "SELECT id FROM budget.transactions WHERE credit_payback_for_id = :id",
        id=weekly.id,
    ))

    assert _counted(seed_user) == (Decimal("1000.00"), [
        ("Credit Card", [("Payback", Decimal("900.00"))]),
        ("Family", [("Groceries", Decimal("100.00"))]),
    ])

    upgrade()

    assert _counted(seed_user) == _report(seed_user) == (Decimal("900.00"), [
        ("Family", [("Groceries", Decimal("900.00"))]),
    ])
