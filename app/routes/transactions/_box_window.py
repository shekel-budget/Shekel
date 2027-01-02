"""
Shekel Budget App -- The window a box of several opens: what is in it, line by line.

Wedding Clothes in the Dec 17 paycheck is one box for three purchases, and a press on it lists
them (ruling#7985): the total, how much of it is paid, and a line each, whose press opens that
purchase's own window in this one's place.  A bill or deposit nobody has marked yet is marked
paid here, one press each, and the list stays open, drawn again (``templates/item_window/
_box.html``).
"""

from flask import render_template

from app.models.transaction import Transaction
from app.routes._grid_cells import box_drawn
from app.services.balance_at import BalanceContext
from app.services.box_lines import lines_of
from app.services.cash_ledger import money_by_key
from app.services.grid_box import sums_of
from app.services.hand_paid_bills import marks_by_part
from app.services.movement_account import owner_accounts
from app.utils.dates import display_today


def render_box(txn: Transaction, read_pass: BalanceContext) -> str:
    """Return the list of everything in the box *txn* is in, from its current state.

    The box of the cell the request came from (:func:`~app.routes._grid_cells.box_drawn`).

    Args:
        txn: One plan in the box, owner-established by the caller
            (:func:`~app.routes.transactions._helpers._get_owned_transaction`).
        read_pass: The owner's pass, opened after whatever the request wrote.
    """
    box, shown_in = box_drawn(txn, read_pass)
    money = money_by_key([part.item for part in box.parts], read_pass.amounts())
    marks = marks_by_part(box.parts, money, read_pass, display_today())
    return render_template(
        "item_window/_box.html",
        box=box,
        shown_in=shown_in,
        sums=sums_of(box, money, marks),
        lines=lines_of(box, money, marks, owner_accounts(read_pass.user_id)),
    )
