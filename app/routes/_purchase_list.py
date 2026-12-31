"""
Shekel Budget App -- The purchase list a request draws.

An envelope's purchases are drawn in its window as it opens (step#7758), and again in the
answer to each purchase added, changed or deleted.  Both take them from here, so the window
cannot open on one list and be answered with another.
"""

from flask_login import current_user

from app.models.transaction import Transaction
from app.routes._render_helpers import what_is_drawn
from app.services import entry_service
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import money_by_key
from app.services.movement_account import owner_accounts, purchase_choices


def purchase_list_of(
    txn: Transaction, read_pass: BalanceContext,
) -> entry_service.PurchaseList:
    """Return what *txn* has bought in the paycheck the request is about, and what is left.

    The accounts a new purchase may name and the cards it may go on are the row's
    OWNER's, whoever asks, because the purchase door gates against the row's owner (ruling
    R-CC11): a companion's list carries the owner's picker.  Which bank line each purchase
    is matched to, and whether whoever asks may be shown it (ruling R-CC132), is read for
    the session's user.

    Args:
        txn: A row that tracks purchases, on a request whose door has checked who asks.
        read_pass: The row's owner's pass, opened after whatever the request wrote.
    """
    return entry_service.entry_list_view(
        what_is_drawn(txn, read_pass).part,
        money_by_key([txn], read_pass.amounts())[txn.id],
        read_pass.calendar(),
        purchase_choices(txn, owner_accounts(txn.user_id)),
        entry_service.purchase_controls([txn], current_user.id)[txn.id],
    )
