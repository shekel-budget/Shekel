"""
Shekel Budget App -- Transfer route package: which goals a transfer is for

The box each transfer page asks it in, where an account has more than one goal (step#7072,
**ruling#7655**), and what a save of it says.  What the box shows and what a save changes are
:mod:`app.services.goal_box`'s; this module holds what only a request can answer: which
accounts the page offers, what its form posts, and how each door refuses.

* **The new form and the edit form** offer a choice of accounts, so each account with more than
  one goal has a box a side and ``static/js/goal_box.js`` shows the chosen account's
  (:func:`form_boxes`).  A repeat's goals are kept by day, so its edit form shows today's, lists
  each change still to come, and lets what is picked start on a day of its own.
* **The popup** is of one transfer, whose accounts it does not change, so it has the box of
  each of the two that has one (:func:`popup_boxes`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from operator import itemgetter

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
from app.schemas.validation.goal_box import goal_box_said, goals_start_said
from app.services import template_amount_service
from app.services.definition_goals import GoalsChange, goals_of, goals_shown
from app.services.goal_box import (
    GoalBox,
    PlannedGoals,
    SideSaid,
    box_of,
    goal_boxes,
    goals_stated,
    in_words,
    refuse_goals_over_its_price,
)
from app.services.goal_splits import PartWanted, SideGoals, parts_named, refuse_parts_over
from app.utils.by_day import ByDay
from app.utils.dates import display_today

#: ``{a side's split, as a transfer names it: the side, as a form names it}``.
_SIDES = {"from_goal_split_id": "from", "to_goal_split_id": "to"}

#: What a goal's amount that is no amount is told.  The box is a number input, so a browser
#: stops one first.
GOAL_AMOUNT_IS_NO_AMOUNT = "Type each goal's part as an amount, like 50.00."

#: What a day that is no day for a goals change to start on is told.  The box is a date input,
#: so a browser stops one first.
GOALS_START_IS_NO_DAY = "Type the day these goals start as a date, or leave it blank."

#: Where an edit's payload holds what it changes of the definition's goals:
#: ``{a side's split, as a transfer names it: a GoalsChange}``.
GOAL_CHANGES_KEY = "goal_changes"

#: What a save says of a planned change its list no longer needs.
_ALREADY_THOSE_GOALS = (
    "'{name}' no longer lists {goals} from {since}, because that is so by then already. If you "
    "change the earlier goals and still want this one, enter it again."
)

#: What a page that names a goal deleted since it was drawn is told.
PICKED_GOAL_IS_GONE = (
    "A goal picked here no longer exists, so nothing was saved. Open this again to see the "
    "goals there are now."
)


@dataclass(frozen=True)
class PreEditTransferState(PreEditTemplateState):
    """What a transfer's definition looked like before the edit now being applied.

    Attributes:
        goals: Which goals its transfers were for, by day
            (:func:`~app.services.definition_goals.goals_of`), which the save names a planned
            change it dropped from (:func:`say_which_planned_goals_went`).
    """

    goals: ByDay[SideGoals]


def form_boxes(
    offered: FormAccounts, *, linked_goal: int | None = None,
) -> dict[str, dict[int, GoalBox]]:
    """Return the boxes a new transfer's form draws: by side, then by account.

    Args:
        offered: The accounts each side of the form lists.
        linked_goal: The goal a link to the form is for, which its box then opens on; any
            that is not one of the account it opens on is ignored, as such an account is.

    Returns:
        ``{"from": {account id: box}, "to": {account id: box}}``, each account with more than
        one goal.
    """
    linked = () if linked_goal is None else (PartWanted(linked_goal, None),)
    return {
        "from": goal_boxes(offered.sources, {}),
        "to": goal_boxes(offered.destinations, {offered.opens_to: linked}),
    }


def edit_form_boxes(
    offered: FormAccounts, template: TransferTemplate, today: date,
) -> dict[str, dict[int, GoalBox]]:
    """Return the boxes *template*'s edit form draws, shaped as :func:`form_boxes`'.

    Args:
        offered: The accounts each side of the form lists, open on the ones it is on.
        template: The definition.
        today: The owner's day, whose goals each box shows
            (:func:`~app.services.definition_goals.goals_shown`).
    """
    boxes = {}
    for split, accounts, account_id in (
        ("from_goal_split_id", offered.sources, template.newest_from_account_id),
        ("to_goal_split_id", offered.destinations, template.newest_to_account_id),
    ):
        shown = goals_shown(template, split, today)
        drawn = goal_boxes(accounts, {account_id: parts_named(shown.split_id)})
        if account_id in drawn:
            drawn[account_id] = replace(drawn[account_id], planned=tuple(
                PlannedGoals(starts, _in_words(drawn[account_id], split_id))
                for starts, split_id in shown.planned
            ))
        boxes[_SIDES[split]] = drawn
    return boxes


def _in_words(box: GoalBox, split_id: int | None) -> str:
    """Return what the split *split_id* gives each goal of the account *box* is of."""
    return in_words(box_of(box.goals, parts_named(split_id)))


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
    """Put what an edit of *template* changes of its goals in *data*, or refuse it.

    A box saved as it was drawn changes nothing, but where the page says the day its goals
    start: $50.00 for Homeschool now and $100.00 planned from Mar 1 is $50.00 again from the
    day typed.

    Args:
        template: The definition, before any write.
        data: The validated payload, each account in it proved the owner's; its
            :data:`GOAL_CHANGES_KEY` is written.
        redirect: The form.

    Returns:
        The refusal, or ``None``.
    """
    today = display_today()
    on = dict(zip(
        SideGoals._fields, (template.newest_from_account_id, template.newest_to_account_id),
    ))
    shown = {side: goals_shown(template, side, today).split_id for side in on}
    try:
        said = _said(
            data.get("from_account_id", template.newest_from_account_id),
            data.get("to_account_id", template.newest_to_account_id),
        )
        starts = _starts(said)
        stated = {side: shown[side] for side in starts} | goals_stated(
            said, {side: (account_id, shown[side]) for side, account_id in on.items()},
        )
        data[GOAL_CHANGES_KEY] = {
            side: GoalsChange(split_id, starts.get(side), today)
            for side, split_id in stated.items()
        }
    except NotFoundError:
        return _refuse(PICKED_GOAL_IS_GONE, redirect)
    except ShekelValidationError as exc:
        return _refuse(str(exc), redirect)
    return None


def _starts(said: Mapping[str, SideSaid]) -> dict[str, date]:
    """Return the day of their own the request's form starts each side's goals on, where it does.

    Raises:
        ValidationError: :data:`GOALS_START_IS_NO_DAY`.
    """
    try:
        days = {
            split: goals_start_said(request.form, _SIDES[split], account.id)
            for split, (account, parts) in said.items() if parts is not None
        }
    except MarshmallowValidationError as exc:
        raise ShekelValidationError(GOALS_START_IS_NO_DAY) from exc
    return {split: day for split, day in days.items() if day is not None}


def date_the_goals(
    template: TransferTemplate, data: dict[str, object], before: PreEditTemplateState,
) -> None:
    """Start each change of goals in *data* with the edit's amount, where it has no day of its own.

    Asked once the edit's rule is written, since a new schedule's amount can start on a date
    before today (:func:`~app.services.template_amount_service.an_edit_starts`).  One that does
    not repeat has no days: its goals are the ones it names, whatever day is typed.

    Args:
        template: The definition, its rule rewritten and its goals not.
        data: The validated payload; its :data:`GOAL_CHANGES_KEY` is written.
        before: The definition as it was.
    """
    with_the_amount = template_amount_service.an_edit_starts(
        template, takes_effect_on(data), series_before=before.series_number,
    )
    data[GOAL_CHANGES_KEY] = {
        side: change._replace(
            starts=(change.starts or with_the_amount) if template.recurs else None,
        ) for side, change in data[GOAL_CHANGES_KEY].items()
    }


def refuse_an_edits_goals(
    template: TransferTemplate, data: Mapping[str, object], before: PreEditTemplateState, *,
    redirect: RedirectTarget,
) -> Response | None:
    """Refuse an edit that leaves *template*'s goals more than it moves, on a day it reaches.

    Asked once its goals and its price are written, and only where the edit changed either: a
    rename is not answered with a fault it did not make.

    Args:
        template: The definition as the edit leaves it.
        data: The validated payload, holding each change of its goals, dated.
        before: The definition as it was.
        redirect: The form.

    Returns:
        The refusal, or ``None``.
    """
    typed = takes_effect_on(data)
    since = {change.starts or typed for change in data[GOAL_CHANGES_KEY].values()}
    if template_amount_service.series_image(template) != before.series:
        since.add(typed)
    if not since:
        return None
    try:
        refuse_goals_over_its_price(template, min(since))
    except ShekelValidationError as exc:
        return _refuse(str(exc), redirect)
    return None


def say_which_planned_goals_went(
    template: TransferTemplate, before: PreEditTransferState,
) -> None:
    """Flash each planned change of goals a saved edit left with nothing to change.

    $50.00 for Homeschool, $100.00 from Mar 1 and $50.00 again from May 1: the $50.00 typed
    from Mar 1 takes March's change back, which was asked, and May's goes with it, which was
    not.  It says so as a price does (``_edit_form_amount.say_which_later_entry_went``).

    Args:
        template: The definition, its edit committed.
        before: Its pre-edit state.
    """
    today = display_today()
    for index, account_id in enumerate(
        (template.newest_from_account_id, template.newest_to_account_id),
    ):
        box = goal_boxes([db.session.get(Account, account_id)], {}).get(account_id)
        if box is None:
            continue
        was, now = (
            goals.map(itemgetter(index)) for goals in (before.goals, goals_of(template))
        )
        kept = {until_day for until_day, _split in now.ended}
        for until_day, _split in was.ended:
            day = until_day + timedelta(days=1)
            if day > today and until_day not in kept and now.on(day) == was.on(day):
                flash(_ALREADY_THOSE_GOALS.format(
                    name=template.name, goals=_in_words(box, was.on(day)),
                    since=day.strftime("%b %-d, %Y"),
                ), "info")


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
