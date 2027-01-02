"""
Shekel Budget App -- Recurring route package: setting money aside for one-time expenses

The form that sets up an owner's Unplanned money (ruling#7573, step#6129), and the ticks in
the list his real average is made of, which it and the item's edit form both show.

**The form asks what differs from one owner to the next**: the name, the amount, the
category, the paycheck it starts with and what happens to money left over.  Everything else
about the item is fixed and said here.  It is one recurring expense once it is saved
(:func:`~app.routes.templates._create.add_item`), changed on the edit form like any other.

**A tick is saved as it is pressed**, whichever form it is on and whether or not that form is
saved: it says something of the expense, not of the money set aside.  It is a change he made
of the expense, as picking the answer in its popup is, so undoing a match that made the expense
keeps it (:class:`~app.services.money_writer.HandEdit`).
"""

from flask import Response, abort, flash, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user
from marshmallow import ValidationError

from app import ref_cache
from app.enums import LeftoverAnswerEnum, RecurrenceUnitEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.routes._form_errors import load_form_or_redirect
from app.routes._redirect_target import RedirectTarget
from app.routes.templates._bp import templates_bp
from app.routes.templates._create import add_item
from app.routes.templates._leftover import paycheck_starts
from app.routes.templates._validation import validate_template_form
from app.schemas.validation import AverageTickSchema, UnplannedCreateSchema
from app.services import category_service, one_time_answer, unplanned_expense
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import as_the_item_holds_them
from app.services.item_of_a_name import ItemName, name_in_use
from app.services.money_writer import HandEdit
from app.services.one_time_average import (
    OneTimeAverage,
    SpentOnce,
    one_time_average,
)
from app.services.recurrence import RecurrenceSpec
from app.utils.auth_helpers import get_or_404, require_owner
from app.utils.dates import display_today, to_display_date

#: What the name box opens on.
_ITS_NAME = "Unplanned"

#: What an owner with no account the Budget grid can open on reads.
_NO_ACCOUNT = (
    "Unplanned is money set aside in a checking account, and you have none open. Add one "
    "on the Accounts page first."
)

#: What a "Starts with" the owner's schedule does not hold reads: a paycheck of another
#: owner's, or one removed since the form was drawn.
_NOT_YOUR_PAYCHECK = (
    "The paycheck picked under Starts with is not on your schedule. Pick another and save "
    "again."
)

_FORM = RedirectTarget("templates.new_unplanned")

_create_schema = UnplannedCreateSchema()
_tick_schema = AverageTickSchema()


@templates_bp.route("/templates/unplanned/new", methods=["GET"])
@require_owner
def new_unplanned() -> ResponseReturnValue:
    """Display the form that sets money aside for one-time expenses, his average on it."""
    account = _account_for_it()
    if isinstance(account, Response):
        return account
    ctx = BalanceContext.build(current_user.id)
    return render_template(
        "templates/unplanned_form.html",
        its_name=_ITS_NAME,
        categories=category_service.list_active_categories(current_user.id),
        starts=paycheck_starts(ctx.calendar(), display_today()),
        opens_on=ref_cache.leftover_answer_id(LeftoverAnswerEnum.BACK_TO_CHECKING),
        average=one_time_average(account, ctx),
    )


@templates_bp.route("/templates/unplanned", methods=["POST"])
@require_owner
def set_up_unplanned() -> ResponseReturnValue:
    """Set money aside in every paycheck for spending nobody has planned."""
    account = _account_for_it()
    if isinstance(account, Response):
        return account
    data = load_form_or_redirect(_create_schema, _FORM)
    if isinstance(data, Response):
        return data
    ctx = BalanceContext.build(current_user.id)
    first = ctx.calendar().period_by_id(data.pop("starts_with_period_id"))
    if first is None:
        flash(_NOT_YOUR_PAYCHECK, "danger")
        return _FORM.to_response()
    amount = data.pop("amount")
    data["transaction_type_id"] = ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
    data["account_id"] = account.id
    template = TransactionTemplate(
        user_id=current_user.id, takes_one_time_expenses=True,
        **as_the_item_holds_them(data),
    )
    in_use = name_in_use(ItemName.of(template), typed=True)
    if in_use is not None:
        flash(in_use, "danger")
        return _FORM.to_response()
    refused = validate_template_form(data, on_invalid=_FORM) or add_item(
        template,
        RecurrenceSpec(
            user_id=current_user.id, unit=RecurrenceUnitEnum.PERIOD,
            starts_on=first.start_date,
        ),
        amount, ctx=ctx, redirect=_FORM,
    )
    if refused is not None:
        return refused
    flash(f"'{template.name}' is set up. View it on the Budget grid.", "success")
    return redirect(url_for("templates.list_templates"))


def _account_for_it() -> Account | Response:
    """Return the account a new one goes on, or why the owner may not set one up now.

    Returns:
        The account the Budget grid opens on; or the Recurring page, the reason flashed,
        where money is set aside already or he has no such account.
    """
    refusal = unplanned_expense.another_is_live(current_user.id)
    account = unplanned_expense.account_of(current_user.id, current_user.settings)
    if refusal is None and account is not None:
        return account
    flash(refusal or _NO_ACCOUNT, "warning")
    return redirect(url_for("templates.list_templates"))


@templates_bp.route("/templates/unplanned/average/<int:transaction_id>", methods=["POST"])
@require_owner
def tick_average(transaction_id: int) -> ResponseReturnValue:
    """Count one expense in the owner's average, or leave it out, and draw both again.

    Args:
        transaction_id: The expense's id.  One that is not his, or that his average gives no
            tick, is a 404.

    Returns:
        The expense's line, with the figure it changed swapped in out of band.
    """
    if get_or_404(Transaction, transaction_id) is None:
        abort(404)
    try:
        counted = _tick_schema.load(request.form)["counted"]
    except ValidationError:
        abort(400)
    ctx = BalanceContext.build(current_user.id)
    row = _as_listed(transaction_id, ctx)["expense"].row
    with HandEdit.before(row):
        one_time_answer.state_terms(row, one_time_answer.terms_when_counted(
            one_time_answer.terms_of(row), counted,
            payday=ctx.calendar().period_by_id(one_time_answer.paycheck_of(row)).start_date,
            added_on=to_display_date(row.created_at),
        ))
    db.session.commit()
    return render_template(
        "templates/_one_time_ticked.html", **_as_listed(transaction_id, ctx),
    )


def _as_listed(
    transaction_id: int, ctx: BalanceContext,
) -> dict[str, OneTimeAverage | SpentOnce]:
    """Return the owner's average and the one of its expenses named, or a 404 for no such one."""
    average = one_time_average(
        unplanned_expense.account_of(current_user.id, current_user.settings), ctx,
    )
    expense = next(
        (
            spent for spent in average.expenses
            if spent.row.id == transaction_id and spent.can_be_left_out
        ), None,
    )
    if expense is None:
        abort(404)
    return {"average": average, "expense": expense}
