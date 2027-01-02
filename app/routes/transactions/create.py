"""
Shekel Budget App -- Transaction route package: the door that adds a transaction.

``POST /transactions``, for the Add Transaction window and an empty cell's small box alike
(step#6532).  ruling#7985: "I would like to use the Add Transaction button to add an ad-hoc
transaction to an existing row or create a new row".

* **With an ``item_id`` it adds to a row its owner has.**  What the amount is there is
  :func:`app.services.adding_to_a_row.what_adding_does`'s, which the window was drawn from: a
  purchase from the money set aside, or a plan of its own.  Where that is no longer what the
  form said, nothing is saved and the window is drawn again.
* **Without one it makes a new row**, its item and that item's first plan, and where its name,
  category, account and type are a row he has, the window turns to that one.

Every user-scoped id is checked through the shared :func:`_resolve_owned_fks` probe.  The plan
is placed by :func:`app.services.one_off.place_row_of`: no route constructs a ``Transaction``,
as a bare ``Transaction(**data)`` was how a link-less row came to carry its own flags and figure
(ruling **R-BAL20**).

**Two alike are two** (F-102 / C-22): two $4.00 coffees on one day are both real, so no rule
refuses the second.  What stops one press from adding twice is the page, which turns the form's
controls off while it is being saved (``hx-disabled-elt``).
"""

import logging
from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

from flask import request, jsonify
from flask.typing import ResponseReturnValue
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.category import Category
from app.models.scenario import Scenario
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.routes._authored_figure import take_a_pick
from app.routes._grid_cells import render_transaction_cell
from app.routes._purchase_list import buy_by_hand
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._helpers import (
    _add_to_row_schema,
    _create_schema,
    _resolve_owned_fks,
    _resolve_owned_period,
)
from app.routes.transactions.add_window import HE_HAS_IT, IT_CHANGED, refused_add, turned_to
from app.schemas.validation import ONE_TIME_ANSWER_KEY
from app.services import entry_service, transaction_service
from app.services.account_projection import (
    AccountProjectionKind,
    classify_account,
)
from app.services.adding_to_a_row import Adding, what_adding_does
from app.services.balance_at import BalanceContext
from app.services.card_today import today_on_a_card
from app.services.item_of_a_name import item_named
from app.services.one_off import (
    OneOffToPlace,
    PlacedDates,
    RowToPlace,
    make_item,
    place_row_of,
)
from app.services.one_time_answer import terms_as_picked, terms_when_added
from app.services.pay_calendar import DerivedPeriod
from app.utils.auth_helpers import require_owner
from app.utils.dates import display_today
from app.utils.error_fragments import INVALID_REFERENCE_MSG

logger = logging.getLogger(__name__)

#: What an add came to before it is committed: the plan added, or the one a purchase was taken
#: from; or, where nothing was added, the answer that says so.
_Came = tuple[Transaction | None, ResponseReturnValue | None]

# The refusal body for a raw transaction typed onto an amortizing loan
# account (ruling D4 / finding N-11): a loan's balance is ledger-derived,
# not a transaction sum.  A payment is a transfer the app splits into
# interest / escrow / principal; a balance correction is a true-up on the
# loan's own page.
_LOAN_TRANSACTION_REFUSAL = (
    "A loan's balance is not a transaction sum. Record a payment as a "
    "transfer, or a balance correction as a true-up on the loan's page."
)


def _reject_transaction_on_loan(account: Account) -> ResponseReturnValue | None:
    """Refuse a raw transaction typed onto an amortizing loan account.

    A loan's balance is ledger-derived, not a transaction sum (ruling D4).
    A raw transaction posted onto a loan account books a bare cash leg onto
    the loan's own ledger line that the ledger counts as a real paydown
    while the loan fold cannot see it -- finding N-11, the one
    balance shape where the two producers diverge with nothing to reconcile
    them.  So it is forbidden at the transaction-create chokepoint, exactly
    as a transfer OUT of a loan is forbidden at the transfer-create
    chokepoint
    (:func:`app.services.transfer_service._validation._reject_transfer_out_of_loan`,
    review R6).  The grid picker already refuses a loan account (step A1);
    this closes the door that adds one, which the picker does not gate.

    Args:
        account: The resolved, ownership-checked destination
            :class:`~app.models.account.Account` for the new transaction.

    Returns:
        The refusal, at 422, when *account* is an amortizing loan, else ``None``.
    """
    if classify_account(account) is AccountProjectionKind.AMORTIZING:
        return refused_add(_LOAN_TRANSACTION_REFUSAL, 422)
    return None


def _plan_added(
    item: TransactionTemplate, period: DerivedPeriod, account: Account,
    data: dict[str, Any], *, scenario_id: int,
) -> _Came:
    """Place the plan the validated form *data* describes in *item*'s row, in *period*.

    The one body of both ways in: an amount added to a row he has, and a new row's first.

    **Born Projected** (the producer assigns it; neither schema loads a ``status_id``, so one
    submitted is dropped): the sole path to a settled status is the status seam.  **The
    submitted figure is the plan's own** (step#6532), so what one purchase was planned to cost
    is changed on it alone.

    **No form offers a due date**, so a plan added here states none and is due on its paycheck's
    first day (step#6536).  On a card it came on today, and is due today once its paycheck has
    started (**ruling#2965**), but for money set aside, whose date no card counts from.

    **An expense comes out of its paycheck's Unplanned money, or is on top of it where that
    paycheck has not begun**, unless its owner picked an answer on the form (step#6129,
    :func:`~app.services.one_time_answer.terms_when_added`).

    **A bill added to a card the day the card is opened is refused** (finding#5971,
    ruling#4879): it would be dated that day, which the balance typed for the opening already
    includes, so the card would count it nowhere.

    Args:
        item: The item the plan is of.
        period: The paycheck, as the owner's calendar derived it.
        account: The account the item is on then.
        data: The schema-loaded payload.
        scenario_id: The scenario the plan is in.

    Returns:
        The placed, flushed plan, or the refusal of one on a loan.

    Raises:
        ValidationError: Where the card's opening already holds it.
    """
    loan_refusal = _reject_transaction_on_loan(account)
    if loan_refusal is not None:
        return None, loan_refusal
    txn = place_row_of(
        item,
        period,
        RowToPlace(
            data["estimated_amount"],
            terms_as_picked(
                terms_when_added(
                    is_income=item.is_income, payday=period.start_date, today=display_today(),
                ),
                take_a_pick(data, ONE_TIME_ANSWER_KEY),
            ),
            PlacedDates(
                data.get("due_date"),
                today_on_a_card(
                    account,
                    is_envelope=item.leftover_setting.is_envelope_on(period.start_date),
                ),
            ),
        ),
        scenario_id=scenario_id,
    )
    transaction_service.reject_a_new_row_the_opening_holds(txn)
    return txn, None


def _purchase_added(adding: Adding, data: Mapping[str, Any]) -> None:
    """Record what the validated form *data* describes as a purchase from the plan that takes it.

    With no store typed it is called by its row's name, and with no account picked it is on
    the envelope's own (ruling **R-CC34**).

    Args:
        adding: What the amount does, a purchase from its ``bought_from``.
        data: The schema-loaded payload.

    Raises:
        ValidationError: Where the envelope takes none, the purchase itself is refused, or its
            day has to be said and was not.
        NotFoundError: Where the account named is not the owner's.
    """
    envelope = adding.bought_from
    bought_on = data.get("purchased_on", adding.day_bought(display_today()))
    if bought_on is None:
        raise ValidationError(
            f"That paycheck has ended, so say which day you bought it. Nothing was added to "
            f"{envelope.name}."
        )
    buy_by_hand(envelope, entry_service.EntryDetails(
        figure=entry_service.purchase_amount(
            data["estimated_amount"], records_a_refund=False,
        ),
        description=data.get("description", envelope.name),
        purchased_on=bought_on,
        account_id=data.get("account_id"),
    ))


def _save(add: Callable[[], _Came]) -> ResponseReturnValue:
    """Run *add* and commit it, or answer why nothing was added, with all it wrote taken back.

    The one unit of work of both ways in.  **What adds is INSIDE the net because it FLUSHES**: a
    foreign key's refusal surfaces at the item's or the plan's flush and not at the commit, and
    both answer the same 400.

    Args:
        add: What adds, which does not commit.

    Returns:
        The cell it is drawn in, which an empty cell takes; the window takes none, and loads the
        page again.
    """
    try:
        txn, instead = add()
        if instead is not None:
            db.session.rollback()
            return instead
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return INVALID_REFERENCE_MSG, 400
    except (NotFoundError, ValidationError) as exc:
        db.session.rollback()
        return refused_add(str(exc), 404 if isinstance(exc, NotFoundError) else 400)
    logger.info("user_id=%d added to %s (id=%d)", current_user.id, txn.name, txn.id)
    return render_transaction_cell(txn, wrap_div=True), 201, {"HX-Trigger": "balanceChanged"}


def _as_adding_does_now(
    item: TransactionTemplate, period: DerivedPeriod, data: dict[str, Any],
    read_pass: BalanceContext,
) -> _Came:
    """Add to *item*'s row in *period*, where that still does what the form said.

    Args:
        item: The requester's own item.
        period: The paycheck, as the owner's calendar derived it.
        data: The schema-loaded payload.
        read_pass: The owner's pass, which nothing has been written under.

    Returns:
        What it came to: the window on what adding would do now, where the plan it would be a
        purchase from is not the one the form named.
    """
    adding = what_adding_does(item, period, read_pass)
    takes = adding.bought_from
    if data["takes_from_id"] != (None if takes is None else takes.id):
        return None, turned_to(adding, data, read_pass, IT_CHANGED)
    if takes is not None:
        _purchase_added(adding, data)
        return takes, None
    return _plan_added(item, period, adding.account, data, scenario_id=read_pass.scenario_id)


def _as_a_new_row(
    wanted: OneOffToPlace, period: DerivedPeriod, account: Account, data: dict[str, Any],
) -> _Came:
    """Make the item *wanted* says, with its first plan, where its owner has no row of that name.

    Args:
        wanted: The item.
        period: The paycheck, as the owner's calendar derived it.
        account: The account it is on, the requester's own.
        data: The schema-loaded payload.

    Returns:
        What it came to: the window on the row they have, where there is one.
    """
    his = item_named(wanted.called)
    if his is not None:
        read_pass = BalanceContext.build(current_user.id, as_of=display_today())
        return None, turned_to(
            what_adding_does(his, period, read_pass), data, read_pass, HE_HAS_IT,
        )
    return _plan_added(
        make_item(wanted), period, account, data, scenario_id=data["scenario_id"],
    )


def _add_to_a_row() -> ResponseReturnValue:
    """Answer a save that names the row it adds to."""
    errors = _add_to_row_schema.validate(request.form)
    if errors:
        return jsonify(errors=errors), 422
    data = _add_to_row_schema.load(request.form)
    objs, err = _resolve_owned_fks([(TransactionTemplate, data["item_id"], "Not found")])
    if err is not None:
        return err
    read_pass = BalanceContext.build(current_user.id, as_of=display_today())
    period, err = _resolve_owned_period(data["pay_period_id"], calendar=read_pass.calendar())
    if err is not None:
        return err
    return _save(
        partial(_as_adding_does_now, objs[TransactionTemplate], period, data, read_pass),
    )


def _add_a_new_row() -> ResponseReturnValue:
    """Answer a save that describes a row."""
    errors = _create_schema.validate(request.form)
    if errors:
        return jsonify(errors=errors), 422
    data = _create_schema.load(request.form)

    # The category lands on the ITEM, so a foreign one that satisfies its key would link
    # another owner's category onto this one's.  The paycheck is asked of the owner's calendar
    # (plan step ``pay_calendar:C13-b``), after the three table-backed probes, so a request
    # naming a foreign id is refused before a derivation runs.
    objs, err = _resolve_owned_fks([
        (Account, data["account_id"], "Not found"),
        (Category, data["category_id"], "Category not found"),
        (Scenario, data["scenario_id"], "Not found"),
    ])
    if err is not None:
        return err
    period, err = _resolve_owned_period(data["pay_period_id"])
    if err is not None:
        return err
    wanted = OneOffToPlace(
        user_id=current_user.id,
        account_id=data["account_id"],
        transaction_type_id=data["transaction_type_id"],
        name=data["name"],
        category_id=data["category_id"],
        leftover_answer_id=data["leftover_answer_id"],
        companion_visible=data["companion_visible"],
    )
    return _save(partial(_as_a_new_row, wanted, period, objs[Account], data))


@transactions_bp.route("/transactions", methods=["POST"])
@require_owner
def create_transaction() -> ResponseReturnValue:
    """Add an amount to a row its owner has, or make a new row (the module docstring)."""
    if "item_id" in request.form:
        return _add_to_a_row()
    return _add_a_new_row()
