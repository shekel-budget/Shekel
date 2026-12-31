"""What the balance check's list showed each row's tick would book, as its page posts it back.

A save says it for every row ticked, and one that would book another figure by now is refused
(step#6239).  A test says it as the page does: worked out from the list the statement draws, or
read off the page itself.
"""

import re

from app.services import reconcile_service
from app.services.balance_at import BalanceContext


def shown_on(statement):
    """``{row id: amount}`` for every row *statement*'s list offers now.

    Args:
        statement: The :class:`~app.services.reconcile_service.Statement`.
    """
    offered = reconcile_service.outstanding_set(
        statement, BalanceContext.build(statement.owner_id),
    )
    return {
        group.settle.tick_id: group.settle.amount for group in offered.groups
        if group.settle is not None and group.settle.shown_field is not None
    }


def shown_fields(client, account_id):
    """``{field name: value}``: the same, off the list *account_id*'s page draws now."""
    page = client.get(f"/accounts/{account_id}/reconcile").get_data(as_text=True)
    prefix = re.escape(reconcile_service.SHOWN_AMOUNT_PREFIX)
    return dict(re.findall(rf'name="({prefix}\d+)" value="([^"]*)"', page))
