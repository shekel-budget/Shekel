"""A plan's part made by hand, for a page test that renders a cell or a card template alone.

A page's own parts come from ``plan_parts``; a test over what a page holds asks
``tests._test_helpers.parts_of``.
"""

from datetime import date

from app.services.grid_box import BoxKey, GridBox
from app.services.grid_view_service import GridRow
from app.services.pay_calendar import DerivedPeriod
from app.services.plan_parts import PlanPart

#: The paycheck a part is in where the test does not say.
_A_PAYCHECK = DerivedPeriod(
    period_id=1, period_index=0, start_date=date(2026, 1, 2),
    end_date=date(2026, 1, 15), end_is_projected=False,
)


def still_unpaid(item, paycheck=_A_PAYCHECK):
    """Return *item*'s part in *paycheck*: still to be paid there, with nothing recorded."""
    return PlanPart(item, paycheck, unpaid_here=True, in_each=((),), at=0, own_at=0)


def boxes_of(row: GridRow, *parts: PlanPart) -> dict[BoxKey, list[GridBox]]:
    """Return a page's map of what each cell holds, where *parts* are all there is.

    Args:
        row: The row they are in.
        parts: What each plan has, all in one paycheck.
    """
    box = GridBox(row, parts[0].paycheck, parts)
    return {box.key: [box]}
