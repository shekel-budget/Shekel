"""
Shekel Budget App -- Recurring route package: the amounts Shekel suggests, and their two answers

Analytics' Budgets tab lists the budgets that are not what they really come to, and suggests an
amount for some (step#7650, ruling#7920).  This holds what is pressed there: **Use** sets the
amount from the item's next due day on, by the edit form's own save, so the rows it reaches and
the reasons it is refused are that form's; **Leave** keeps the amount there is, and has the one
suggested not come back until it says something new (:mod:`app.services.budget_offer`).

**Either is held to what the page showed**: it is worked out again as it is pressed, and an
amount that is no longer suggested sets nothing.

Beside them, the line on the Recurring page that opens the tab.
"""

import logging
from typing import NamedTuple

from flask import Response, abort, flash, render_template
from flask.typing import ResponseReturnValue
from flask_login import current_user

from app.exceptions import ValidationError
from app.models.transaction_template import TransactionTemplate
from app.routes._budgets_view import line_on_recurring
from app.routes._commit_helpers import StaleConflictContext, commit_or_handle_stale
from app.routes._edit_form_amount import say_which_later_entry_went
from app.routes._form_errors import load_form_or_redirect
from app.routes._redirect_target import RedirectTarget
from app.routes.templates._bp import templates_bp
from app.routes.templates._edit import SavedEdit, save_the_edit
from app.schemas.validation import TemplateSuggestedAmountSchema
from app.services import budget_offer
from app.services.balance_at import BalanceContext
from app.services.budget_check import BudgetLine, budget_check
from app.utils.auth_helpers import get_or_404, require_owner
from app.utils.dates import display_today
from app.utils.money import money_text
from app.utils.next_page import keep_for_the_next_page

logger = logging.getLogger(__name__)

_suggested_schema = TemplateSuggestedAmountSchema()

#: Where both answers go back to.
_THE_TAB = RedirectTarget("analytics.budgets_tab")


class _Pressed(NamedTuple):
    """A line of the tab, as it was drawn and as it still is.

    Attributes:
        line: The budget and what it has come to.
        stated: What the edit form's save is handed: the amount and the day it starts.
    """

    line: BudgetLine
    stated: dict


@templates_bp.route("/templates/budgets-line")
@require_owner
def budgets_line() -> str:
    """Return the line on Recurring that opens the Budgets tab; nothing with none to look at.

    Asked for by the page once it is on the screen: it takes as long as the page does.
    """
    ctx = BalanceContext.build(current_user.id, as_of=display_today())
    return render_template(
        "templates/_budgets_line.html", says=line_on_recurring(budget_check(ctx)),
    )


def _pressed(template_id: int) -> _Pressed | Response:
    """Return the line a press was made on, or the way back to the tab with why not.

    Args:
        template_id: The item's id.  One that is not the owner's is a 404.
    """
    template = get_or_404(TransactionTemplate, template_id)
    if template is None:
        abort(404)
    stated = load_form_or_redirect(_suggested_schema, _THE_TAB)
    if isinstance(stated, Response):
        return stated
    try:
        line = budget_offer.line_as_shown(
            template,
            budget_offer.Shown(
                stated["amount"], stated["effective_from"], stated.pop("version_id"),
            ),
            BalanceContext.build(current_user.id, as_of=display_today()),
        )
    except ValidationError as changed:
        flash(str(changed), "warning")
        return _THE_TAB.to_response()
    return _Pressed(line, stated)


@templates_bp.route("/templates/<int:template_id>/use-suggested", methods=["POST"])
@require_owner
def use_suggested(template_id: int) -> ResponseReturnValue:
    """Set a budget to the amount suggested for it, from the next day it is due.

    Args:
        template_id: The item's id.  One that is not the owner's is a 404.

    Returns:
        The tab again, with what was set; or what the edit form's save answers instead, such
        as the page that asks about rows changed by hand.
    """
    pressed = _pressed(template_id)
    if isinstance(pressed, Response):
        return pressed
    item, amount = pressed.line.item, pressed.stated["amount"]
    starts_on = pressed.line.planned.due
    saved = save_the_edit(item, pressed.stated)
    if not isinstance(saved, SavedEdit):
        return saved
    say_which_later_entry_went(item, saved.before, saved.takes_effect)
    keep_for_the_next_page({
        "says": f"{item.name} is {money_text(amount)} from {starts_on:%b} {starts_on.day}.",
        "undo": None,
    })
    return _THE_TAB.to_response()


@templates_bp.route("/templates/<int:template_id>/leave-as-it-is", methods=["POST"])
@require_owner
def leave_as_it_is(template_id: int) -> ResponseReturnValue:
    """Keep a budget's amount, and have the one suggested not come back for it.

    Args:
        template_id: The item's id.  One that is not the owner's is a 404.

    Returns:
        The tab again, with what was kept.
    """
    pressed = _pressed(template_id)
    if isinstance(pressed, Response):
        return pressed
    line = pressed.line
    says = f"{line.item.name} stays at {money_text(line.planned.amount)}."
    budget_offer.turn_down(line)
    stale = commit_or_handle_stale(StaleConflictContext(
        logger=logger,
        log_label="leave_as_it_is",
        log_id=template_id,
        flash_message=budget_offer.HAS_CHANGED.format(name=line.item.name),
        redirect=_THE_TAB,
    ))
    if stale is not None:
        return stale
    keep_for_the_next_page({"says": says, "undo": None})
    return _THE_TAB.to_response()
