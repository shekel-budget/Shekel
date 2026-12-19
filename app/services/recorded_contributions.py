"""
Shekel Budget App -- which accounts a transfer pays into.

One presence question, for the "nothing linked yet" prompt on ``/retirement``
(:mod:`app.services.retirement_projection`).  What each transfer is WORTH is the
balance seam's answer (``balance_at._recorded_transfers``); this module priced
them a second time for the growth engine until plan task plan#4847.

Boundary discipline (``CLAUDE.md``: "services are isolated from Flask"): no
Flask symbol; plain data in, plain data out.
"""

from app.extensions import db
from app.models.transfer import Transfer


def transfer_linked_account_ids(
    scenario_id: int, account_ids: list[int], period_ids: list[int],
) -> frozenset[int]:
    """Return which of these accounts a transfer pays into, whatever its status.

    A PRESENCE question, not an amount: an account whose every contribution is
    Cancelled still has one linked, and telling its owner to link one would be
    wrong.  So this reads every live transfer, where the balance seam's
    contribution base (``balance_at._recorded_transfers``) leaves out the ones
    that contribute nothing.

    Args:
        scenario_id: The baseline scenario the transfers live in.
        account_ids: The accounts asked about.
        period_ids: The saved pay periods to look in.

    Returns:
        The ids of *account_ids* that have a live transfer in.  Empty, with no
        query, when either list is empty (no ``IN ()`` against PostgreSQL).
    """
    if not account_ids or not period_ids:
        return frozenset()
    linked = (
        db.session.query(Transfer.to_account_id)
        .filter(
            Transfer.to_account_id.in_(account_ids),
            Transfer.pay_period_id.in_(period_ids),
            Transfer.scenario_id == scenario_id,
            Transfer.is_deleted.is_(False),
        )
        .distinct()
        .all()
    )
    return frozenset(row[0] for row in linked)
