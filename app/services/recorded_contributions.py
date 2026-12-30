"""
Shekel Budget App -- which accounts a transfer pays into.

One presence question, for the "nothing linked yet" prompt on ``/retirement``
(:mod:`app.services.retirement_projection`).  What each transfer is WORTH is the
balance seam's answer (``balance_at._recorded_transfers``); this module priced
them a second time for the growth engine until task#4847.

Boundary discipline (``CLAUDE.md``: "services are isolated from Flask"): no
Flask symbol; plain data in, plain data out.
"""

from app.extensions import db
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext, unpaid
from app.utils.balance_predicates import is_projected_clause


def transfer_linked_account_ids(
    ctx: BalanceContext, account_ids: list[int], period_ids: list[int],
) -> frozenset[int]:
    """Return which of these accounts a transfer pays into, whatever its status.

    A PRESENCE question, not an amount: an account whose every contribution is
    Cancelled still has one linked, and telling its owner to link one would be
    wrong.  So this reads every live transfer, where the balance seam's
    contribution base (``balance_at._recorded_transfers``) leaves out the ones
    that contribute nothing: the unpaid ones off the pass's list
    (:func:`~app.services.balance_at.unpaid`), and the rest off their rows.

    Args:
        ctx: The read pass.
        account_ids: The accounts asked about.
        period_ids: The saved pay periods to look in.

    Returns:
        The ids of *account_ids* that have a live transfer in.  Empty, with no
        query, when either list is empty (no ``IN ()`` against PostgreSQL).
    """
    if not account_ids or not period_ids:
        return frozenset()
    looked_in = frozenset(period_ids)
    to_come = frozenset(
        account_id for account_id in account_ids
        if any(
            side.item.paychecks.planned_for.period_id in looked_in
            for side in unpaid(ctx).transfers_into(account_id)
        )
    )
    linked = (
        db.session.query(Transfer.to_account_id)
        .filter(
            Transfer.to_account_id.in_(account_ids),
            Transfer.pay_period_id.in_(period_ids),
            Transfer.scenario_id == ctx.scenario_id,
            Transfer.is_deleted.is_(False),
            ~is_projected_clause(Transfer),
        )
        .distinct()
        .all()
    )
    return to_come.union(row[0] for row in linked)
