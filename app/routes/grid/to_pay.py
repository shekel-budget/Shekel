"""
Shekel Budget App -- Grid route package: how many bills are to pay now, on every page.

``GET /grid/to-pay`` answers the number beside Budget in the menu, the one on a phone's menu
button, and, on the grid itself, the words in its corner and above a phone's tabs (step#7066,
ruling#7687).  Which bills those are is
:func:`~app.services.hand_paid_bills.to_pay_now`'s to say, which the marks on the grid agree with.

**Every page asks for it once it is drawn, and again after a change** (``#to-pay-read``,
``base.html``), so no page waits for it and it drops when a bill is paid.  The grid has worked
out what is unpaid by the time it is drawn, so it draws its own two places at once
(:func:`what_is_to_pay`): words that came later would move a phone's bills down, under a finger
on its way to one.
"""

from datetime import date
from typing import NamedTuple

from flask import render_template, request, url_for
from flask_login import current_user

from app.rate_limits import limiter
from app.services.account_resolver import resolve_cash_flow_set
from app.services.balance_at import BalanceContext
from app.services.grid_view_service import box_card_dom_id, cell_dom_id
from app.services.hand_paid_bills import to_pay_now
from app.services.pay_calendar import DerivedPeriod
from app.services.unpaid_item import UnpaidSide
from app.utils.auth_helpers import require_owner
from app.utils.dates import display_today

from app.routes.grid._bp import grid_bp
from app.routes.grid._shared import _resolve_visible_window

#: Asked for by every page and after every change, so as often as all of the app's other
#: addresses together: 30 in the busiest minute and 290 in the busiest hour of production's web
#: log (March to December 2026), about four times which is this.  The default is 30 and 200, and
#: a refused number is an empty one, which reads as nothing to pay.
_AS_OFTEN_AS_EVERY_PAGE = "120 per minute;1200 per hour"

#: The namespace of a card on the phone tab a link to the grid opens (``This Period``).
_PHONE_TAB = "tp"

#: What the address of a link to a bill ends in, which ``to_pay.js`` reads once the page is open.
_THE_BILL = "to-pay"


class _WhereItStands(NamedTuple):
    """Where one bill is drawn on the grid.

    Attributes:
        address: The grid, opened at the bill's paycheck.
        cell_id: Its cell in the table (:func:`~app.services.grid_view_service.cell_dom_id`).
        card_id: Its card on a phone (:func:`~app.services.grid_view_service.box_card_dom_id`).
    """

    address: str
    cell_id: str
    card_id: str


class _ToPay(NamedTuple):
    """What a page says of the bills to pay.

    Attributes:
        count: How many are to pay now.
        bill: Where the one due longest ago stands; ``None`` with none to pay.
        next_day: With none to pay, the day the next is due; ``None`` where nothing is.
    """

    count: int
    bill: _WhereItStands | None
    next_day: date | None


@grid_bp.route("/grid/to-pay")
@limiter.limit(_AS_OFTEN_AS_EVERY_PAGE)
@require_owner
def to_pay():
    """HTMX partial: how many bills the owner has to pay by hand now, wherever a page says so.

    With none to pay the grid says when the next is due; with nothing ticked it says nothing.

    Query parameters: ``on_grid``, ``1`` where the grid's own two places are on the page.  htmx
    raises an error for a place that is not.

    Returns 204 No Content, which leaves the page as it is, when no saved paycheck covers today:
    there is no grid to send the owner to.  A user with no baseline scenario gets the same 204
    from the application-level ``BaselineMissingError`` handler.
    """
    ctx = BalanceContext.build(current_user.id)
    resolved = _resolve_visible_window(ctx, 1, 0)
    if resolved is None:
        return "", 204
    return render_template(
        "grid/_to_pay.html",
        to_pay=what_is_to_pay(ctx, resolved[0]),
        on_grid=request.args.get("on_grid") == "1",
    )


def what_is_to_pay(ctx: BalanceContext, current_period: DerivedPeriod) -> _ToPay:
    """Return what the grid and the menu say of the bills their owner has to pay by hand.

    Args:
        ctx: The request's read pass.
        current_period: Today's paycheck.
    """
    now = to_pay_now(ctx, display_today())
    return _ToPay(
        count=len(now.bills),
        bill=_where_it_stands(now.bills[0], current_period) if now.bills else None,
        next_day=now.next_day,
    )


def _where_it_stands(bill: UnpaidSide, current_period: DerivedPeriod) -> _WhereItStands:
    """Return where *bill* is drawn on the grid, opened at the paycheck it is in.

    The account is named only where the grid's own does not show the bill: naming a card's would
    put the card's balance under the checking account's bills.

    Args:
        bill: The one due longest ago, on the account that pays it.
        current_period: Today's paycheck, which the grid's ``offset`` counts from.
    """
    paycheck, plan = bill.item.paychecks.now_in, bill.plan
    shown = resolve_cash_flow_set(current_user.id, current_user.settings, None)
    is_shown = shown is not None and bill.account_id in shown.member_ids
    return _WhereItStands(
        address=url_for(
            "grid.index",
            offset=paycheck.period_index - current_period.period_index,
            account_id=None if is_shown else bill.account_id,
            _anchor=_THE_BILL,
        ),
        cell_id=cell_dom_id(plan, paycheck.period_id),
        card_id=box_card_dom_id(plan, _PHONE_TAB),
    )
