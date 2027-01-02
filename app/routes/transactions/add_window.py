"""
Shekel Budget App -- Transaction route package: the Add Transaction window.

ruling#8002 (2A): "You type the name, and rows you have appear as you type.  Pick one, or keep
typing for a new row."  The window is drawn here as he goes (step#6532):

* ``GET /transactions/add``: the whole window, blank, or on the row and the paycheck of an
  empty cell;
* ``GET /transactions/add/rows``: its name box, with the rows he has that what is typed could
  mean;
* ``GET /transactions/add/row``: the row settled, one he has or a new one;
* ``GET /transactions/add/match``: the row he has that a new one's own boxes come to name.

**The name and what follows the paycheck are redrawn, and the amount and the paycheck between
them are not**, so nothing typed there is lost.  What the redrawn boxes hold is sent with each
of these and drawn back.

What adding to a row does is :func:`app.services.adding_to_a_row.what_adding_does`'s, which the
door that saves (:mod:`.create`) asks again.  None of these writes.
"""

from collections.abc import Mapping
from typing import Any, NamedTuple

from flask import jsonify, render_template, request
from flask.typing import ResponseReturnValue
from flask_login import current_user

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.ref import TransactionType
from app.models.transaction_template import TransactionTemplate
from app.routes._authored_figure import take_a_pick
from app.routes._purchase_list import purchase_list_of
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._helpers import _resolve_owned_fks, _resolve_owned_period
from app.schemas.validation import ONE_TIME_ANSWER_KEY, AddWindowSchema
from app.services import category_service
from app.services.account_resolver import resolve_cash_flow_set
from app.services.adding_to_a_row import Adding, rows_he_has, what_adding_does
from app.services.balance_at import BalanceContext
from app.services.cash_flow_set import CashFlowSet
from app.services.item_of_a_name import ItemName, item_named
from app.services.pay_calendar import DerivedPeriod
from app.services.unplanned_answer import answer_to_add
from app.utils.auth_helpers import require_owner
from app.utils.dates import display_today
from app.utils.error_fragments import designed_error, refused_with_a_message

_schema = AddWindowSchema()

#: The element of the window a refusal is said in, and the one its name is drawn in.  The form
#: aims its save at the first, which is how the door knows the window sent it.
_REFUSAL_ID = "add-refusal"
_NAME_SLOT = "#add-name"

#: Said over a row he has where a new one's name, category, type and account came to name it.
HE_HAS_IT = "You have this row already, so this adds to it."
#: And where what adding does is no longer what the window said.
IT_CHANGED = (
    "That paycheck changed after you opened this, so nothing was added. Here is what adding "
    "does now."
)


class _Asked(NamedTuple):
    """What one of the window's reads was sent, with what each of them needs of it.

    Attributes:
        data: The validated query.
        cash_flow: The accounts the page shows, or ``None`` for an owner with none.
        read_pass: The owner's pass, on their own today.
        paycheck: The paycheck the window is on: the one sent, else today's.
    """

    data: dict[str, Any]
    cash_flow: CashFlowSet | None
    read_pass: BalanceContext
    paycheck: DerivedPeriod


def said_in_the_window() -> bool:
    """Whether this request is the window's own save, whose refusal is said in it."""
    return request.headers.get("HX-Target") == _REFUSAL_ID


def refused_add(message: str, status: int = 400) -> ResponseReturnValue:
    """Answer an add that was refused where whoever pressed it reads it.

    In the window for one it sent, and among the page's messages for an empty cell's box,
    which has no room for a sentence.

    Args:
        message: The refusal, in the words its owner reads.
        status: The HTTP status the door answers with.
    """
    if not said_in_the_window():
        return refused_with_a_message(message, status)
    return designed_error(
        render_template("grid/_popup_refusal.html", message=message), status,
        reswap="innerHTML",
    )


def _asked(
    *, of_an_owner_with_none: bool = False,
) -> tuple[_Asked | None, ResponseReturnValue | None]:
    """Return what this read was sent, or the refusal of what no page sends.

    An account its page could not show is not found, and no other is put in its place: a form
    that saves never changes what it was opened on without saying so (Josh, 2026-09-18).

    Args:
        of_an_owner_with_none: Whether it is answered for an owner with no account to add to.
            The window itself is, and says so; it has no box to ask the others from.
    """
    errors = _schema.validate(request.args)
    if errors:
        return None, (jsonify(errors=errors), 422)
    data = _schema.load(request.args)
    read_pass = BalanceContext.build(current_user.id, as_of=display_today())
    period_id = data.get("pay_period_id")
    if period_id is None:
        paycheck = read_pass.calendar().period_containing(read_pass.as_of)
        err = ("Pay period not found", 404) if paycheck is None else None
    else:
        paycheck, err = _resolve_owned_period(period_id, calendar=read_pass.calendar())
    if err is not None:
        return None, err
    cash_flow = resolve_cash_flow_set(
        current_user.id, current_user.settings, data.get("grid_account_id"),
    )
    if cash_flow is None:
        is_answered = of_an_owner_with_none
    else:
        is_answered = data.get("grid_account_id") in {None, cash_flow.balance.id}
    if not is_answered:
        return None, ("Not found", 404)
    return _Asked(data, cash_flow, read_pass, paycheck), None


def _on_a_row(
    adding: Adding, data: Mapping[str, Any], read_pass: BalanceContext,
) -> dict[str, Any]:
    """Return what the window draws once its row is one he has.

    Args:
        adding: What an amount does there.
        data: What its boxes hold so far, or what was posted from them.
        read_pass: The owner's pass.
    """
    boxes = dict(data)
    picked = take_a_pick(boxes, ONE_TIME_ANSWER_KEY)
    drawn: dict[str, Any] = {"adding": adding}
    if adding.bought_from is None:
        return drawn | {"unplanned_answer": answer_to_add(
            adding.account, adding.paycheck, read_pass,
            is_income=ref_cache.transaction_type_is_income(adding.item.transaction_type_id),
            picked=picked,
        )}
    bought = purchase_list_of(adding.bought_from, read_pass)
    pays = [*bought.paid_with, *bought.paid_with_another]
    picked_id = take_a_pick(boxes, "account_id")
    today = display_today()
    typed_day, day = take_a_pick(boxes, "purchased_on"), adding.day_bought(today)
    return drawn | {
        "pay_choices": pays,
        # The row's own account is the first of them.
        "default_paid_with_id": pays[0].account_id if pays else None,
        "paid_with_id": next(
            (choice.account_id for choice in pays if choice.account_id == picked_id),
            pays[0].account_id if pays else None,
        ),
        "default_bought_on": day,
        "bought_on": day if typed_day is None else typed_day,
        "store": boxes.get("description", ""),
        "today": today,
    }


def _on_a_new_row(name: str, asked: _Asked) -> dict[str, Any]:
    """Return what the window draws once its row is a new one.

    Args:
        name: What it is to be called.
        asked: What the window's boxes hold so far.
    """
    boxes = dict(asked.data)
    members = asked.cash_flow.members
    picked_id = take_a_pick(boxes, "account_id")
    account = next(
        (each for each in members if each.id == picked_id), asked.cash_flow.balance,
    )
    type_id = boxes.get("transaction_type_id", ref_cache.txn_type_id(TxnTypeEnum.EXPENSE))
    return {
        "adding": None,
        "name": name,
        "transaction_types": db.session.query(TransactionType).all(),
        "categories": category_service.list_active_categories(current_user.id),
        "accounts": members,
        "account_id": account.id,
        "default_account_id": asked.cash_flow.balance.id,
        "transaction_type_id": type_id,
        "category_id": boxes.get("category_id"),
        "leftover_answer_id": boxes.get("leftover_answer_id"),
        "companion_visible": boxes["companion_visible"],
        "unplanned_answer": answer_to_add(
            account, asked.paycheck, asked.read_pass,
            is_income=ref_cache.transaction_type_is_income(type_id),
            picked=take_a_pick(boxes, ONE_TIME_ANSWER_KEY),
        ),
    }


def _owned_item(item_id: int) -> tuple[TransactionTemplate | None, ResponseReturnValue | None]:
    """Return the requester's item *item_id*, or the 404 of one that is not there or not theirs."""
    objs, err = _resolve_owned_fks([(TransactionTemplate, item_id, "Not found")])
    return (None, err) if err is not None else (objs[TransactionTemplate], None)


def draw_what_adding_does(
    adding: Adding, data: Mapping[str, Any], read_pass: BalanceContext, *,
    said: str | None = None,
) -> str:
    """Return the window's name and lower half, on a row he has.

    Args:
        adding: What an amount does there.
        data: What the boxes held, drawn back into those that still stand.
        read_pass: The owner's pass, holding what *adding* was read from.
        said: What the window did that nobody pressed for, where it did.
    """
    return render_template(
        "grid/_add_settled.html", said=said, **_on_a_row(adding, data, read_pass),
    )


def turned_to(
    adding: Adding, data: Mapping[str, Any], read_pass: BalanceContext, said: str,
) -> ResponseReturnValue:
    """Answer a save that added nothing with the window on what adding would do now.

    Args:
        adding: What it would do.
        data: What was posted.
        read_pass: The owner's pass.
        said: Why nothing was added.
    """
    if not said_in_the_window():
        # An empty cell's box: another tab, or an import, filled the cell since it was drawn.
        return refused_with_a_message(
            f"{adding.item.name} changed in that paycheck after this page was drawn, so "
            "nothing was added. Reload the page, then add it again.", 409,
        )
    return designed_error(
        draw_what_adding_does(adding, data, read_pass, said=said), 409,
        retarget=_NAME_SLOT, reswap="innerHTML",
    )


@transactions_bp.route("/transactions/add", methods=["GET"])
@require_owner
def get_add_window() -> ResponseReturnValue:
    """HTMX partial: the Add Transaction window, on an empty cell's row where it names one."""
    asked, err = _asked(of_an_owner_with_none=True)
    if err is not None:
        return err
    drawn: dict[str, Any] = {}
    if "item_id" in asked.data:
        item, err = _owned_item(asked.data["item_id"])
        if err is not None:
            return err
        try:
            adding = what_adding_does(item, asked.paycheck, asked.read_pass)
        except ValidationError as exc:
            return refused_with_a_message(str(exc))
        drawn = _on_a_row(adding, asked.data, asked.read_pass)
    return render_template(
        "grid/_add_window.html",
        grid_account_id=None if asked.cash_flow is None else asked.cash_flow.balance.id,
        scenario_id=asked.read_pass.scenario_id,
        paychecks=asked.read_pass.reported_periods(),
        paycheck=asked.paycheck,
        **drawn,
    )


@transactions_bp.route("/transactions/add/rows", methods=["GET"])
@require_owner
def get_add_rows() -> ResponseReturnValue:
    """HTMX partial: the window's name box, with the rows he has that the name could mean."""
    asked, err = _asked()
    if err is not None:
        return err
    return _name_box(asked, asked.data.get("name", ""))


def _name_box(
    asked: _Asked, name: str, rows: list[TransactionTemplate] | None = None,
) -> str:
    """Return the name box holding *name*, with the rows he can pick under it.

    Args:
        asked: What the window's boxes hold so far.
        name: What is typed.
        rows: The rows called exactly that, where there are several and he has to say which.
    """
    return render_template(
        "grid/_add_name.html",
        name=name.strip(),
        rows=rows if rows is not None else rows_he_has(
            current_user.id, _ids_of(asked.cash_flow), name, whole=False,
        ),
        which=rows is not None,
        says_account=len(asked.cash_flow.members) > 1,
    )


def _ids_of(cash_flow: CashFlowSet) -> frozenset[int]:
    """Return the ids of the accounts a page shows."""
    return frozenset(account.id for account in cash_flow.members)


@transactions_bp.route("/transactions/add/row", methods=["GET"])
@require_owner
def get_add_row() -> ResponseReturnValue:
    """HTMX partial: the window once its row is settled, on one he has or a new one.

    ``item_id`` is the row picked, or the one the window is on where its paycheck was changed.
    Without it the name says which: pressed as "New row" it is a new one, and left for the next
    box it is the row of that whole name where he has one, asked about where he has several,
    and a new one where he has none.
    """
    asked, err = _asked()
    if err is not None:
        return err
    if "item_id" not in asked.data:
        return _named(asked)
    item, err = _owned_item(asked.data["item_id"])
    return err if err is not None else _settled_on(item, asked)


def _named(asked: _Asked) -> ResponseReturnValue:
    """Return the window on the row its typed name says, or nothing where it is blank.

    Args:
        asked: What the window's boxes hold so far.
    """
    name = asked.data.get("name", "").strip()
    if not name:
        return "", 204
    called = [] if asked.data["is_new"] else rows_he_has(
        current_user.id, _ids_of(asked.cash_flow), name, whole=True,
    )
    if len(called) > 1:
        return _name_box(asked, name, called)
    if called:
        return _settled_on(called[0], asked)
    return render_template("grid/_add_settled.html", said=None, **_on_a_new_row(name, asked))


@transactions_bp.route("/transactions/add/match", methods=["GET"])
@require_owner
def get_add_match() -> ResponseReturnValue:
    """HTMX partial: the window on the row a new one's boxes name, or nothing where none does.

    Asked as its type, category or account is changed: one name in one category, account and
    type is one row (ruling#6571), so a new one that comes to name his is his.
    """
    asked, err = _asked()
    if err is not None:
        return err
    data = asked.data
    if not {"name", "transaction_type_id", "category_id", "account_id"} <= data.keys():
        return "", 204
    item = item_named(ItemName(
        user_id=current_user.id, account_id=data["account_id"],
        transaction_type_id=data["transaction_type_id"], category_id=data["category_id"],
        name=data["name"],
    ))
    return ("", 204) if item is None else _settled_on(item, asked, said=HE_HAS_IT)


def _settled_on(
    item: TransactionTemplate, asked: _Asked, *, said: str | None = None,
) -> ResponseReturnValue:
    """Return the window on *item*, or why nothing is added to it.

    Args:
        item: The requester's own item.
        asked: What the window's boxes hold so far.
        said: What the window did that nobody pressed for, where it did.
    """
    try:
        adding = what_adding_does(item, asked.paycheck, asked.read_pass)
    except ValidationError as exc:
        return designed_error(
            render_template("grid/_popup_refusal.html", message=str(exc)), 400,
            retarget=f"#{_REFUSAL_ID}", reswap="innerHTML",
        )
    return draw_what_adding_does(adding, asked.data, asked.read_pass, said=said)
