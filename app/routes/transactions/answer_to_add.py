"""
Shekel Budget App -- Transaction route package: what an expense being added will say.

An expense comes out of its paycheck's Unplanned money or is on top of it by whether that
paycheck has begun (step#6129).  The form an empty cell opens is one paycheck's; the Add
Transaction window has the paycheck, the account and the type on the form, so its line of
words is asked for as the window opens and again when one of them is changed.
"""

from flask import jsonify, render_template, request
from flask_login import current_user

from app import ref_cache
from app.models.account import Account
from app.routes._authored_figure import take_a_pick
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._helpers import _resolve_owned_fks, _resolve_owned_period
from app.schemas.validation import ONE_TIME_ANSWER_KEY, OneTimeAnswerToAddSchema
from app.services.balance_at import BalanceContext
from app.services.unplanned_answer import answer_to_add
from app.utils.auth_helpers import require_owner
from app.utils.dates import display_today

_schema = OneTimeAnswerToAddSchema()


@transactions_bp.route("/transactions/new/unplanned", methods=["GET"])
@require_owner
def get_answer_to_add():
    """HTMX partial: the line of words on Unplanned money, for what an add form says now.

    Query parameters, under the names the form posts them by: ``account_id``,
    ``pay_period_id``, ``transaction_type_id``, and the answer on the form with the one it
    was drawn with, so one its owner picked himself is kept.

    Returns nothing to draw where the form is not asked: it adds income, or nothing is set
    aside.
    """
    errors = _schema.validate(request.args)
    if errors:
        return jsonify(errors=errors), 422
    data = _schema.load(request.args)
    objs, err = _resolve_owned_fks([(Account, data["account_id"], "Not found")])
    if err is not None:
        return err
    period, err = _resolve_owned_period(data["pay_period_id"], "Not found")
    if err is not None:
        return err
    answer = answer_to_add(
        objs[Account], period,
        BalanceContext.build(current_user.id, as_of=display_today()),
        is_income=ref_cache.transaction_type_is_income(data["transaction_type_id"]),
        picked=take_a_pick(data, ONE_TIME_ANSWER_KEY),
    )
    return render_template("grid/_unplanned_answer.html", unplanned_answer=answer)
