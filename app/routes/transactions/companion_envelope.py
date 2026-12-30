"""
Shekel Budget App -- Transaction route package: a companion closes an envelope, or
opens it again.

Two presses on a companion's card, each held to what the card said (step#7082):

* **the close** (ruling#7349), which asks first and names what is left or what will be
  recorded, so it goes ahead only while those figures still hold;
* **the Undo** of one closed by mistake (ruling#7345), at the version it was drawn at.

The owner's are other doors: the one-click Mark Paid
(:func:`~app.routes.transactions.mutations.mark_done`), which asks nothing, and the
popup's undo, in the PATCH save
(:func:`~app.routes.transactions.mutations.update_transaction`) beside its boxes.
A bill a companion can see is paid by the first of those too.

Both are the companion's alone: the owner of the row is answered 404, and so is
anyone it is not visible to, by the decorator's door.  Both answer the companion's
card, open: they are never drawn the grid's cell, nor the owner's buttons.  A row
that is gone is answered by the decorator, on the surface the form names, so both
forms post ``render=mobile_card``.
"""

import logging
from decimal import Decimal

from flask import request
from flask_login import current_user
from marshmallow import ValidationError as MarshmallowValidationError
from sqlalchemy.orm.exc import StaleDataError

from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.routes._mobile_card import RenderTarget, render_mobile_card
from app.routes._render_helpers import fragment_pass, what_is_drawn
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._helpers import (
    _deleted_row_change_refusal,
    _door_naming_a_gone_row,
    _error_transaction_response,
)
from app.routes.transactions.mutations import mark_done_regular
from app.schemas.validation import EnvelopeCloseSchema, TransactionReopenSchema
from app.services import status_seam, transaction_service
from app.services.cash_ledger import money_by_key
from app.services.entry_service import build_entry_sums_dict
from app.services.movement_account import owner_accounts
from app.utils.error_fragments import flatten_schema_errors

logger = logging.getLogger(__name__)

_close_schema = EnvelopeCloseSchema()
_reopen_schema = TransactionReopenSchema()


def _their_card(target: RenderTarget) -> RenderTarget:
    """Return the surface both presses answer on: the card, without the owner's buttons.

    Args:
        target: The surface the request named, read for its id prefix alone.
    """
    return RenderTarget("mobile_card", target.card_prefix, can_edit=False)


def _out_of_date(name: str, not_done: str) -> str:
    """Return what a press from a page that is out of date is told.

    Args:
        name: The row's name.
        not_done: What the press did not do, as the sentence's last clause.
    """
    return (
        f"{name} was changed somewhere else after this page was opened, so "
        f"{not_done}. This is how it is now."
    )


def _plan_and_spent(txn: Transaction) -> tuple[Decimal, Decimal | None]:
    """Return the two figures the close question is worded from, as they are now.

    Read by the producers the card reads (``_mobile_card.render_mobile_card``), so the
    question and this can differ only where something changed in between.

    Args:
        txn: The row, live.

    Returns:
        What it plans, and what was used of it, bought under it or taken by one-time
        expenses: ``None`` where nothing was bought under any other envelope, which is
        another question than purchases that come to $0.00.

    Raises:
        AmountUnresolvable: From the resolver, for a row whose rule cannot answer.
    """
    read_pass = fragment_pass(txn)
    part = what_is_drawn(txn, read_pass).part
    money = money_by_key([txn], read_pass.amounts())
    sums = build_entry_sums_dict(
        [part], money, owner_accounts(txn.user_id),
    ).get(part.key)
    return money[txn.id].planned, None if sums is None else sums["used"]


@transactions_bp.route("/transactions/<int:txn_id>/close", methods=["POST"])
@_door_naming_a_gone_row(status_seam.deleted_row_payment_refusal)
def close_envelope(txn, target):
    """Close an envelope for a companion who answered the question on its card.

    The settle is Mark Paid's own.  What this door adds is that the figures in the
    question are still true: "Record the whole $80.00 as spent?" answered Yes after
    the owner recorded a $12.35 purchase would otherwise close it at $12.35.  The
    request's transaction holds the owner's write lock before its first read (plan
    step ``balance:X-bn``), so nothing lands between this comparison and the settle.

    Args:
        txn: The row, live and visible to whoever asked.
        target: The surface the request named, read for its id prefix alone.

    Returns:
        A Flask response: the card, closed, or the card with why not.
    """
    if txn.user_id == current_user.id:
        return "Not found", 404
    card = _their_card(target)
    try:
        asked = _close_schema.load(request.form)
    except MarshmallowValidationError as exc:
        return _error_transaction_response(
            txn.id, flatten_schema_errors(exc.messages), card, status=422,
        )
    if (asked["plan"], asked["spent"]) != _plan_and_spent(txn):
        return _error_transaction_response(
            txn.id, _out_of_date(txn.name, "it was not closed"), card, status=409,
        )
    return mark_done_regular(txn, None, card)


@transactions_bp.route("/transactions/<int:txn_id>/reopen", methods=["POST"])
@_door_naming_a_gone_row(_deleted_row_change_refusal)
def reopen(txn, target):
    """Reopen a closed envelope for the companion who closed it by mistake.

    Which envelopes are theirs to reopen, and in what words the rest are refused, is
    ``transaction_service.companion_reopen_refusal``'s.  The answer carries no event,
    as their close's does not (:func:`._helpers._mark_done_success_response`).

    A page out of date is told so and changes nothing: the card posts the
    ``version_id`` it was drawn at, and the version-pinned UPDATE catches a save
    that lands between the two.

    Args:
        txn: The row, live and visible to whoever asked.
        target: The surface the request named, read for its id prefix alone.

    Returns:
        A Flask response: the card, open again, or the card with why not.
    """
    if txn.user_id == current_user.id:
        return "Not found", 404
    card = _their_card(target)
    txn_id = txn.id
    out_of_date = _out_of_date(txn.name, "nothing was undone")
    try:
        posted = _reopen_schema.load(request.form)
    except MarshmallowValidationError as exc:
        return _error_transaction_response(
            txn_id, flatten_schema_errors(exc.messages), card, status=422,
        )
    if txn.changed_since(posted["version_id"]):
        return _error_transaction_response(txn_id, out_of_date, card, status=409)
    try:
        transaction_service.reopen_for_a_companion(
            txn, money_by_key([txn], fragment_pass(txn).amounts())[txn.id],
        )
        db.session.commit()
    except ValidationError as exc:
        return _error_transaction_response(txn_id, str(exc), card)
    except StaleDataError:
        logger.info("Stale-data conflict on reopen id=%d", txn_id)
        return _error_transaction_response(txn_id, out_of_date, card, status=409)
    logger.info("user_id=%d reopened transaction %d", current_user.id, txn_id)
    return render_mobile_card(
        txn, card_prefix=card.card_prefix, can_edit=card.can_edit,
    )
