"""
Shekel Budget App -- The purchase list a request draws.

An envelope's purchases are drawn in its window as it opens (step#7758), and again in the
answer to each purchase added, changed or deleted.  Both take them from here, so the window
cannot open on one list and be answered with another.
"""

from flask_login import current_user

from app.exceptions import ValidationError
from app.models.transaction import Transaction
from app.routes._render_helpers import fragment_pass, what_is_drawn
from app.services import entry_service, transaction_service
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import money_by_key
from app.services.money_moved import Share
from app.services.movement_account import owner_accounts, purchase_choices
from app.services.planned_and_spent import PlannedAndSpent


def purchase_controls_of(
    txn: Transaction, money: PlannedAndSpent | None = None,
) -> entry_service.PurchaseControls:
    """Return what *txn*'s purchase list may do and say for the session's user.

    The list draws from it and the add route refuses by it, so a form never stands
    where the door says no.

    Args:
        txn: The row, on a request whose door has checked who asks.
        money: What it was to cost and what was spent on it, where the caller has priced it.
            A companion's answer rests on it (``companion_reopen_refusals``), and an
            owner's does not.
    """
    refusals = {}
    if txn.user_id != current_user.id:
        if money is None:
            money = money_by_key([txn], fragment_pass(txn).amounts())[txn.id]
        refusals = transaction_service.companion_reopen_refusals([txn], {txn.id: money})
    return entry_service.purchase_controls(
        [txn], entry_service.ListViewer(current_user.id, refusals),
    )[txn.id]


def purchase_list_of(
    txn: Transaction, read_pass: BalanceContext,
) -> entry_service.PurchaseList:
    """Return what *txn* has bought in the paycheck the request is about, and what is left.

    The accounts a new purchase may name and the cards it may go on are the row's
    OWNER's, whoever asks, because the purchase door gates against the row's owner (ruling
    R-CC11): a companion's list carries the owner's picker.

    Args:
        txn: A row that tracks purchases, on a request whose door has checked who asks.
        read_pass: The row's owner's pass, opened after whatever the request wrote.
    """
    money = money_by_key([txn], read_pass.amounts())[txn.id]
    return entry_service.entry_list_view(
        what_is_drawn(txn, read_pass).part,
        money,
        read_pass.calendar(),
        purchase_choices(txn, owner_accounts(txn.user_id)),
        purchase_controls_of(txn, money),
    )


def buy_by_hand(txn: Transaction, details: entry_service.EntryDetails) -> Share:
    """Record a purchase somebody typed under *txn*, or refuse it where its list takes none.

    The one act of both doors a purchase is typed at, an envelope's own list and Add
    Transaction, so neither takes one the other refuses.  Does NOT commit.

    Args:
        txn: The envelope, on a request whose door has checked who asks.
        details: What was bought.

    Raises:
        ValidationError: Where the list says why it takes none (:func:`purchase_controls_of`),
            or the purchase itself is refused (:func:`~app.services.entry_service.create_entry`).
        NotFoundError: Where the account named is not the row's owner's.
    """
    refused = purchase_controls_of(txn).closed
    if refused is not None:
        raise ValidationError(refused)
    return entry_service.create_entry(
        transaction_id=txn.id, user_id=current_user.id, details=details,
    )
