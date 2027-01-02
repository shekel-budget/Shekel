"""
Shekel Budget App -- Grid route package: the figures a phone shows, for the page and its read.

``GET /grid`` draws a phone's cards, its totals and its Plan tab, and ``GET /grid/phone`` draws
them again after a change (:func:`~app.routes.grid.partials.phone_figures`).  Both load the
grid through :func:`_read_figures` and take every figure a phone shows from
:func:`_phone_figures`, so each figure a change leaves on the screen is what loading the page
again would show (step#4866).  Until then each place was read on its own, and the Plan tab and
the cards' headings, which had no read, kept what the page was loaded with.
"""

from typing import NamedTuple

from app.extensions import db
from app.models.account import Account
from app.models.category import Category
from app.services.balance_at import BalanceContext, GridBalanceView
from app.services.cash_flow_set import CashFlowSet
from app.services.cash_ledger import AnchorPoint, money_by_key
from app.services.entry_service import build_entry_sums_dict
from app.services.figure_notes import figure_notes_by_key
from app.services.grid_box import grid_boxes, sums_by_box
from app.services.hand_paid_bills import marks_by_part
from app.services.movement_account import OwnerAccounts, owner_accounts
from app.services.pay_calendar import DerivedPeriod
from app.services.plan_parts import PlanPart, plan_parts, planned_by_part
from app.services.planned_and_spent import PlannedAndSpent
from app.services.transfer_legs import PlanItem
from app.utils.dates import display_today

from app.routes._grid_items import load_grid_items
from app.routes._low_balance import low_balance_threshold
from app.routes.grid._rows import _build_plan_view
from app.routes.grid._shared import (
    _accrual_row_label,
    _build_grid_view,
    _opens_how_close,
)


class _GridFigures(NamedTuple):
    """What one request draws the grid's figures from, each loaded once.

    Attributes:
        balance_ctx: The read pass everything here was read in.
        account: The BALANCE line's account, or ``None`` for an owner who has none.
        owner: The OWNER's accounts by the act that names them: what a payment or a purchase
            under any row may be paid from (every account of the owner's that holds cash,
            ruling#3227), the cards Credit and the CC tick may put it on, and every account a
            purchase drawn here was paid from, an archived card among them
            (:class:`~app.services.movement_account.OwnerAccounts`, task#3232).  Read for the
            owner whatever the page's override: an override outside the cash-flow set
            collapses the view to one account, while what a movement may name is the owner's
            whatever page it is recorded from, and the doors test against exactly that.
        items: Every plan item of the owner's saved paychecks, rows then transfer sides.
        parts: What each of them has in each paycheck
            (:func:`~app.services.plan_parts.plan_parts`): what a cell, a card or a list draws.
        view: The balance line's :class:`~app.services.balance_at.GridBalanceView`, a column
            for each saved paycheck.
        anchor: The account's latest balance assertion, or ``None``.
        money: What each item was to cost and what was used of it, by its ``cell_key``.  What
            it planned in one paycheck, and what its money DID there, are its part's
            (:func:`~app.services.plan_parts.planned_by_part`,
            :attr:`~app.services.plan_parts.PlanPart.settled`).
        categories: Every category of the owner's, archived ones too, so an item under one is
            still drawn; in the order the grid lists them.
    """

    balance_ctx: BalanceContext
    account: Account | None
    owner: OwnerAccounts
    items: list[PlanItem]
    parts: list[PlanPart]
    view: GridBalanceView
    anchor: AnchorPoint | None
    money: dict[int | tuple[int, int], PlannedAndSpent]
    categories: list[Category]


def _read_figures(
    balance_ctx: BalanceContext, cash_flow: CashFlowSet | None,
) -> _GridFigures:
    """Load what the grid's figures are drawn from: the items, their amounts, the balances.

    **The one map every cell reads its amount from** is built by the one rule every other
    surface reads it by (``cash_ledger.money_by_key``): what the row's amount RESOLVES to
    (ruling R-Q), on the pass's own basis, so a cell and the balance row beside it cannot price
    one row two ways.  It is published as a MAP because a derived row stores no figure, and a
    template cannot read half of a map: a value set on each row could be forgotten, and Jinja
    says nothing of a name it does not find.

    What each item's money DID sits beside what its amount IS (plan step X-au-c3), on what it
    has in each paycheck.  A settled row shows the figure it RECORDED and an unsettled one its
    plan, two answers because they are two questions.

    Args:
        balance_ctx: The request's read pass.
        cash_flow: The owner's cash-flow set with the balance line named, or ``None`` for an
            owner with no account the grid can show.

    Returns:
        The :class:`_GridFigures`.

    Raises:
        BaselineMissingError: The owner has no baseline scenario; one handler answers it for
            the whole app.
    """
    items = load_grid_items(cash_flow, balance_ctx, balance_ctx.reported_periods())
    view, anchor = _build_grid_view(cash_flow, balance_ctx)
    return _GridFigures(
        balance_ctx=balance_ctx,
        account=cash_flow.balance if cash_flow is not None else None,
        owner=owner_accounts(balance_ctx.user_id),
        items=items,
        parts=plan_parts(items, balance_ctx),
        view=view,
        anchor=anchor,
        money=money_by_key(items, balance_ctx.amounts()),
        categories=(
            db.session.query(Category)
            .filter_by(user_id=balance_ctx.user_id)
            .all()
        ),
    )


def _phone_figures(
    figures: _GridFigures, current_period: DerivedPeriod, period: DerivedPeriod,
) -> dict[str, object]:
    """Return every figure a phone's templates read, by the name each reads it under.

    The table reads several of these names too, so ``GET /grid`` passes this one dict to both.
    What is not here is what only one of the two draws: the page's rows and
    its table; and the rows of *period*, which the page has over its whole window.

    Args:
        figures: What the request loaded (:func:`_read_figures`).
        current_period: The paycheck the owner is in, where the Plan tab begins.
        period: The one paycheck This Period shows.

    Returns:
        The template context: what each part planned, what a cell says of its figure, the
        mark of each bill the owner pays by hand, what each box of several purchases comes
        to, each envelope's spending against its budget, the
        columns with the flags and label of their conditional rows, the paychecks whose end
        balance opens How close, and the ``plan_*`` names of
        :func:`~app.routes.grid._rows._build_plan_view`.
    """
    # Over every item, for the Plan rows (step#7066).  The owner's own day: a bill is
    # late once THEIR day has passed, whatever day the read pass is held on.
    marks = marks_by_part(
        figures.parts, figures.money, figures.balance_ctx, display_today(),
    )
    return {
        "account": figures.account,
        "planned_here": planned_by_part(figures.parts, figures.money),
        # Why a card's payment asks for more, where the card charged interest, or for less,
        # where it redeems cash back by itself, and which tax returns are not worked out yet:
        # over every item, because the table's cells, the phone's cards and the Plan rows, whose
        # window reaches further, all index it.  Only a card's worked-out payment and a tax
        # return's row ask the pass anything.
        "figure_notes": figure_notes_by_key(figures.items, figures.balance_ctx),
        "bill_marks": marks,
        # Over every paycheck too.  A cancelled plan adds nothing to a box, so the Plan rows,
        # which leave them out, read the same figures.
        "box_sums": sums_by_box(grid_boxes(figures.parts), figures.money, marks),
        # Each envelope's "spent / budget", over every item too: a transfer side tracks no
        # purchase, so the builder draws none for it (finding#2050).
        "entry_sums": build_entry_sums_dict(figures.parts, figures.money, figures.owner),
        "columns": figures.view.columns,
        # This Period is a ONE-paycheck surface, so ruling R-O's "at least one visible column"
        # is that column alone, never the table's window.
        "period_row_flags": figures.view.row_flags([period]),
        # ONE label for the table's footer, This Period and the Plan recap (rulings R-AI, R-P).
        "accrual_label": _accrual_row_label(figures.account),
        "low_balance_threshold": low_balance_threshold(),
        "opens_how_close": _opens_how_close(figures.account, figures.balance_ctx),
        **_build_plan_view(
            figures.balance_ctx, current_period, figures.parts, figures.view,
            figures.categories,
        ),
    }
