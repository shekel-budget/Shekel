"""
Shekel Budget App -- "Can I afford it?"

The owner types a purchase and reads Yes, "Yes, but it gets low", or No, with the reason
(step#7085).  :mod:`app.services.purchase_answer` answers; this module reads what he asked
and draws it.

**Both doors are GETs, so a question can never write**: a GET runs in a read-only
transaction (:mod:`app.db_transaction`).  The purchase is in the page's address, which the
form sends itself to and the dashboard's box opens with an amount alone.
"""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from flask import Blueprint, abort, redirect, render_template, request, url_for
from flask_login import current_user
from marshmallow import ValidationError

from app.enums import OneTimeAnswerEnum
from app.models.account import Account
from app.routes._low_balance import low_balance_threshold
from app.schemas.validation import PurchaseToTrySchema
from app.services.account_resolver import resolve_grid_account
from app.services.balance_at import BalanceContext
from app.services.purchase_answer import (
    PaycheckEnd,
    PurchaseAnswer,
    accounts_to_try,
    purchase_answer,
)
from app.services.tried_purchase import tried_purchase
from app.services.unplanned_answer import UnplannedAnswer, answer_to_add
from app.utils.auth_helpers import get_or_404, require_owner
from app.utils.dates import add_months, display_today

afford_bp = Blueprint("afford", __name__)

_schema = PurchaseToTrySchema()

#: The chart's own days, as the dashboard's chart has them.
_CHART_LABEL_FORMAT = "%b %-d"
_MONTHS_IN_A_YEAR = 12


@dataclass(frozen=True)
class _Asked:
    """A purchase as the page was asked about it, each part he left out filled in.

    Attributes:
        what: What he calls it, or nothing.
        amount: What it costs; ``None`` where he has typed none, so nothing is answered.
        day: The day he would buy it, one his saved paychecks cover.
        account: What he would pay with, one of those offered.
        picked: The side of Unplanned he put it on, or ``None`` where he left that as adding
            it would have it.
    """

    what: str
    amount: Decimal | None
    day: date
    account: Account
    picked: OneTimeAnswerEnum | None


class _NotAsked(Exception):
    """What the address says is no purchase the page can answer for.

    Attributes:
        messages: What is wrong, in his words, by the box it is wrong in.
    """

    def __init__(self, messages: dict[str, list[str]]) -> None:
        """Hold what the page says beside each box."""
        super().__init__(messages)
        self.messages = messages


@afford_bp.route("/afford")
@require_owner
def page():
    """Draw the page: the form, and under it the answer once an amount is typed.

    A box that is wrong is drawn again as it was typed, with what is wrong beside it, and
    nothing is answered (422).  An account that is not his is not found.
    """
    ctx = BalanceContext.build(current_user.id, as_of=display_today())
    offered = accounts_to_try(ctx.user_id)
    if not offered or ctx.calendar().period_containing(ctx.as_of) is None:
        return render_template("afford/afford.html", offered=offered, can_ask=False)
    try:
        asked, wrong = _read_purchase(ctx, offered), {}
    except _NotAsked as refused:
        asked, wrong = None, refused.messages
    answer = None if asked is None or asked.amount is None else _answer(asked, ctx)
    return render_template(
        "afford/afford.html",
        can_ask=True,
        offered=[(account.id, account.name) for account in offered],
        typed=_as_typed(ctx, offered),
        errors=wrong,
        today=ctx.as_of,
        last_day=ctx.calendar().horizon(),
        asked=asked,
        unplanned=None if asked is None else _unplanned_line(asked, ctx),
        answer=answer,
        low_balance=low_balance_threshold(),
        a_year_on=add_months(ctx.as_of, _MONTHS_IN_A_YEAR),
        chart_json=None if answer is None else _chart_json(answer.checking.ends),
    ), 422 if wrong else 200


@afford_bp.route("/afford/unplanned")
@require_owner
def unplanned_line():
    """HTMX partial: what the form says of Unplanned money, for the day and account on it now.

    Nothing where the day or the account is wrong, which the page says once he presses Check.
    """
    if not request.headers.get("HX-Request"):
        return redirect(url_for("afford.page"))
    ctx = BalanceContext.build(current_user.id, as_of=display_today())
    offered = accounts_to_try(ctx.user_id)
    if not offered or ctx.calendar().period_containing(ctx.as_of) is None:
        return ""
    try:
        asked = _read_purchase(ctx, offered)
    except _NotAsked:
        return ""
    return render_template(
        "afford/_from_unplanned.html",
        unplanned=_unplanned_line(asked, ctx), today=ctx.as_of,
    )


def _read_purchase(ctx: BalanceContext, offered: list[Account]) -> _Asked:
    """Return the purchase the address names, each part left out filled in.

    Args:
        ctx: The owner's read pass, a saved paycheck of his covering its day.
        offered: The accounts a purchase can be tried from, at least one.

    Raises:
        _NotAsked: A box is wrong.
    """
    try:
        said = _schema.load(request.args.to_dict())
    except ValidationError as refused:
        raise _NotAsked(refused.messages) from refused
    wrong = {}
    day = said.get("day", ctx.as_of)
    if day < ctx.as_of or ctx.calendar().period_containing(day) is None:
        last = ctx.calendar().horizon()
        wrong["day"] = [
            f"Pick a day from today to {last.strftime('%b %-d, %Y')}, the last day of your "
            "last paycheck."
        ]
    account = _account_named(said, offered)
    if account not in offered:
        wrong["account_id"] = ["Pick checking or a card. Nothing is bought from this one."]
    if wrong:
        raise _NotAsked(wrong)
    return _Asked(
        what=said["what"].strip(),
        amount=said.get("amount"),
        day=day,
        account=account,
        picked=said.get("switch_to", said.get("one_time_answer_id")),
    )


def _account_named(said: dict[str, object], offered: list[Account]) -> Account:
    """Return the account the address names, his own, or the one the form opens on.

    Args:
        said: The loaded address.
        offered: The accounts a purchase can be tried from.
    """
    if "account_id" not in said:
        return _opens_on(offered)
    account = get_or_404(Account, said["account_id"])
    if account is None:
        abort(404)
    return account


def _opens_on(offered: list[Account]) -> Account:
    """Return the account the form opens on: the one his dashboard is about, where offered."""
    balance_line = resolve_grid_account(current_user.id, current_user.settings)
    return balance_line if balance_line in offered else offered[0]


def _as_typed(ctx: BalanceContext, offered: list[Account]) -> dict[str, str]:
    """Return what each box holds: what he typed, right or wrong, or what it opens on."""
    opens_on = {
        "what": "", "amount": "",
        "day": ctx.as_of.isoformat(), "account_id": str(_opens_on(offered).id),
    }
    return {name: request.args.get(name) or opened for name, opened in opens_on.items()}


def _answer(asked: _Asked, ctx: BalanceContext) -> PurchaseAnswer:
    """Return whether he can afford the purchase he *asked* about."""
    return purchase_answer(
        tried_purchase(asked.account, asked.amount, asked.day, ctx, asked.picked),
        ctx, Decimal(low_balance_threshold()),
    )


def _unplanned_line(asked: _Asked, ctx: BalanceContext) -> UnplannedAnswer | None:
    """Return what the form says of Unplanned money, or ``None`` where there is none to use.

    There is none where he sets none aside, where that paycheck has none, and where what it
    had is closed, which holds nothing now for a purchase to come out of.
    """
    said = answer_to_add(
        asked.account, ctx.calendar().period_containing(asked.day), ctx,
        is_income=False, picked=asked.picked,
    )
    return said if said is not None and said.money.is_open else None


def _chart_json(ends: tuple[PaycheckEnd, ...]) -> str:
    """Return the chart's two lines as JSON, where a ``float`` is a point and never a sum."""
    return json.dumps({
        "labels": [end.day.strftime(_CHART_LABEL_FORMAT) for end in ends],
        "withIt": [float(end.with_it) for end in ends],
        "withoutIt": [float(end.without_it) for end in ends],
    })
