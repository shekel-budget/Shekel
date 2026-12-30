"""
Shekel Budget App -- Transfer route package: which goals a transfer is for

The box each transfer page asks it in, where an account has more than one goal (step#7072,
**ruling#7655**), and what a save of it says.  What the box shows and what a save changes are
:mod:`app.services.goal_box`'s; this module holds what only a request can answer: which
accounts the page offers, what its form posts, and how each door refuses.

* **The new form and the edit form** offer a choice of accounts, so each account with more than
  one goal has a box a side and ``static/js/goal_box.js`` shows the chosen account's
  (:func:`form_boxes`).
* **The popup** is of one transfer, whose accounts it does not change, so it has the box of
  each of the two that has one (:func:`popup_boxes`).
"""

from collections.abc import Mapping
from decimal import Decimal

from flask import Response, flash, request
from flask.typing import ResponseReturnValue
from flask_login import current_user
from marshmallow import ValidationError as MarshmallowValidationError

from app.exceptions import NotFoundError, ValidationError as ShekelValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.routes._edit_form_amount import takes_effect_on
from app.routes._recurrence_regenerate import PreEditTemplateState
from app.routes._redirect_target import RedirectTarget
from app.routes._render_helpers import transfer_budgets, transfer_settled_amount
from app.routes.transfers._form_accounts import FormAccounts
from app.routes.transfers._helpers import _error_transfer_response
from app.schemas.validation.goal_box import goal_box_said
from app.services import template_amount_service
from app.services.goal_box import (
    GoalBox,
    SideSaid,
    goal_boxes,
    goals_stated,
    refuse_goals_over_its_price,
)
from app.services.goal_splits import PartWanted, SideGoals, parts_named, refuse_parts_over

#: ``{a side's split, as a transfer names it: the side, as a form names it}``.
_SIDES = {"from_goal_split_id": "from", "to_goal_split_id": "to"}

#: What a goal's amount that is no amount is told.  The box is a number input, so a browser
#: stops one first.
GOAL_AMOUNT_IS_NO_AMOUNT = "Type each goal's part as an amount, like 50.00."

#: What a page that names a goal deleted since it was drawn is told.
PICKED_GOAL_IS_GONE = (
    "A goal picked here no longer exists, so nothing was saved. Open this again to see the "
    "goals there are now."
)


def form_boxes(
    offered: FormAccounts, template: TransferTemplate | None, *, linked_goal: int | None = None,
) -> dict[str, dict[int, GoalBox]]:
    """Return the boxes a transfer form draws: by side, then by account.

    Args:
        offered: The accounts each side of the form lists.
        template: The definition an edit form is of, or ``None`` for a new one.
        linked_goal: The goal a link to a new form is for, which its box then opens on; any
            that is not one of the account it opens on is ignored, as such an account is.

    Returns:
        ``{"from": {account id: box}, "to": {account id: box}}``, each account with more than
        one goal.
    """
    if template is not None:
        named = {
            "from": {template.newest_from_account_id: parts_named(template.from_goal_split_id)},
            "to": {template.newest_to_account_id: parts_named(template.to_goal_split_id)},
        }
    else:
        linked = () if linked_goal is None else (PartWanted(linked_goal, None),)
        named = {"from": {}, "to": {offered.opens_to: linked}}
    return {
        "from": goal_boxes(offered.sources, named["from"]),
        "to": goal_boxes(offered.destinations, named["to"]),
    }


def popup_boxes(xfer: Transfer) -> dict[str, dict[int, GoalBox]]:
    """Return the boxes *xfer*'s popup draws, shaped as :func:`form_boxes`'."""
    return {
        side: goal_boxes([account], {account.id: parts_named(split_id)})
        for side, account, split_id in (
            ("from", xfer.from_account, xfer.from_goal_split_id),
            ("to", xfer.to_account, xfer.to_goal_split_id),
        )
    }


def _said(from_account_id: int, to_account_id: int) -> dict[str, SideSaid]:
    """Return what the request's form says of each side of a transfer between two accounts.

    Args:
        from_account_id: The owner's account the save leaves the money coming from.
        to_account_id: The owner's account it leaves it going to.

    Raises:
        ValidationError: :data:`GOAL_AMOUNT_IS_NO_AMOUNT`.
    """
    try:
        return {
            split: SideSaid(
                db.session.get(Account, account_id),
                goal_box_said(request.form, _SIDES[split], account_id),
            )
            for split, account_id in zip(SideGoals._fields, (from_account_id, to_account_id))
        }
    except MarshmallowValidationError as exc:
        raise ShekelValidationError(GOAL_AMOUNT_IS_NO_AMOUNT) from exc


def _refuse(message: str, redirect: RedirectTarget) -> Response:
    """Drop what the save staged, say *message*, and return to its form."""
    db.session.rollback()
    flash(message, "danger")
    return redirect.to_response()


def _held(
    row: Transfer | TransferTemplate, from_account_id: int, to_account_id: int,
) -> dict[str, tuple[int, int | None]]:
    """Return what *row* holds of each side: the account it is on, then its split."""
    return {
        split: (account_id, getattr(row, split))
        for split, account_id in zip(SideGoals._fields, (from_account_id, to_account_id))
    }


def goals_of_a_new_transfer(
    data: Mapping[str, object], amount: Decimal, *, redirect: RedirectTarget,
) -> dict[str, int | None] | Response:
    """Return the splits a new transfer names, by the names it holds them under, or a refusal.

    Args:
        data: The validated payload, each account in it proved the owner's.
        amount: What the transfer moves.
        redirect: The form.
    """
    try:
        sides = _said(data["from_account_id"], data["to_account_id"])
        for side in sides.values():
            refuse_parts_over(side.parts or (), amount)
        return goals_stated(sides, {})
    except NotFoundError:
        return _refuse(PICKED_GOAL_IS_GONE, redirect)
    except ShekelValidationError as exc:
        return _refuse(str(exc), redirect)


def take_an_edits_goals(
    template: TransferTemplate, data: dict[str, object], *, redirect: RedirectTarget,
) -> Response | None:
    """Put the splits an edit of *template* changes in *data*, or refuse it.

    Args:
        template: The definition, before any write.
        data: The validated payload, each account in it proved the owner's; written in place.
        redirect: The form.

    Returns:
        The refusal, or ``None``.
    """
    on = template.newest_from_account_id, template.newest_to_account_id
    try:
        data |= goals_stated(
            _said(data.get("from_account_id", on[0]), data.get("to_account_id", on[1])),
            _held(template, *on),
        )
    except NotFoundError:
        return _refuse(PICKED_GOAL_IS_GONE, redirect)
    except ShekelValidationError as exc:
        return _refuse(str(exc), redirect)
    return None


def refuse_an_edits_goals(
    template: TransferTemplate, data: Mapping[str, object], before: PreEditTemplateState, *,
    redirect: RedirectTarget,
) -> Response | None:
    """Refuse an edit that leaves *template*'s goals more than it moves, on a day it reaches.

    Asked once its goals and its price are written, and only where the edit changed either: a
    rename is not answered with a fault it did not make.

    Args:
        template: The definition as the edit leaves it.
        data: The validated payload, holding each split the edit changed.
        before: The definition as it was.
        redirect: The form.

    Returns:
        The refusal, or ``None``.
    """
    if (
        data.keys().isdisjoint(SideGoals._fields)
        and template_amount_service.series_image(template) == before.series
    ):
        return None
    try:
        refuse_goals_over_its_price(template, takes_effect_on(data))
    except ShekelValidationError as exc:
        return _refuse(str(exc), redirect)
    return None


def take_an_updates_goals(
    xfer: Transfer, data: dict[str, object], *, amount_authored: bool, undoes: bool,
) -> ResponseReturnValue | None:
    """Put the splits a save of *xfer* changes in *data*, or refuse it.

    **A transfer of a repeat is then its owner's** (``is_override``), as one whose amount he
    typed is, so no pass gives it the repeat's goals back (a Decision on the card).

    The goals' parts are held to what the transfer moves where either was changed here.  A
    paid one's amount is the bank's word, and one that took less than was planned leaves less
    for whoever has what is left, so correcting it alone asks nothing.

    Args:
        xfer: The transfer, before any write.
        data: The validated payload; written in place.
        amount_authored: Whether ``data["amount"]`` is a figure a person typed.
        undoes: Whether the save undoes its payment, which leaves it moving what was planned.

    Returns:
        The refusal, or ``None``.
    """
    on = xfer.from_account_id, xfer.to_account_id
    held = _held(xfer, *on)
    try:
        stated = goals_stated(_said(*on), held)
        if stated or amount_authored:
            moves = _what_it_moves(xfer, data, undoes=undoes)
            for side, (_account_id, split_id) in held.items():
                refuse_parts_over(parts_named(stated.get(side, split_id)), moves)
    except NotFoundError:
        return _error_transfer_response(xfer.id, PICKED_GOAL_IS_GONE)
    except ShekelValidationError as exc:
        return _error_transfer_response(xfer.id, str(exc))
    if stated:
        data |= stated
        if xfer.recurs:
            data["is_override"] = True
    return None


def _what_it_moves(xfer: Transfer, data: Mapping[str, object], *, undoes: bool) -> Decimal:
    """Return what *xfer* moves as a save leaves it: the bank's figure once paid, else its plan.

    Args:
        xfer: The transfer, before any write.
        data: The validated payload: ``settled_amount`` is a paid one's box and ``amount`` a
            planned one's, each absent where the page has none.
        undoes: See :func:`take_an_updates_goals`.
    """
    settled = None if undoes else transfer_settled_amount(xfer, current_user.id)[xfer.id]
    if settled is not None:
        typed = data.get("settled_amount")
        return settled if typed is None else typed
    typed = data.get("amount")
    return transfer_budgets(xfer)[xfer.id] if typed is None else typed
