"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_integration/test_loan_transfer_live_amount.py``, moved verbatim by ``tools/split``.
"""

from app.extensions import db
from app.models.transfer import Transfer
from app.services import cash_ledger, transfer_legs


def _derived_cash(seed_user, legs):
    """What a SCREEN shows for *legs* -- the figure the amount model resolves.

    Plan step X-au-c2b split ``live_loan_transfer_amounts`` into an owner-scoped
    DERIVATION and a per-row lookup, and collapsed the settle-time twin
    ``live_loan_payment_amount`` into the same rule; plan step X-au-g-2c-2 then
    deleted that rule outright, because a transfer shadow stores no figure for a
    read-time override to supersede.  So the map this file grades is the
    amount model's own, and the assertions below keep their original figures.
    It was ``cash_ledger.amounts_by_key`` over the shadow rows, keyed by
    transaction id, until plan step balance:X-bi-6-4d-2 stopped the shadows
    being born; it is ``cash_ledger.amounts_by_key`` over the legs now,
    keyed by ``leg.cell_key`` -- what the grid publishes for a leg since plan
    step ``balance:X-bi-6-1`` (ruling **R-BAL167** class 4).

    **It covers EVERY leg it is given, where the override map covered only the
    rows that had one.**  That is the substantive difference, and two cases turn
    on it: a manual payment and a non-derive transfer used to be ABSENT from the
    map (``assert overrides == {}``) and are now PRESENT with their definition's
    own price, which is a sharper claim -- absence could not distinguish "no
    override" from "not priced at all".

    A FRESH basis per call, deliberately: the cases that mutate an escrow line
    and re-read must see the new figure, and a basis memoizes each loan for the
    length of the read pass it was built for.

    Args:
        seed_user: The owner fixture; its user and scenario pin the basis.
        legs: The :class:`~app.services.transfer_legs.TransferLeg` values to
            price.

    Returns:
        ``{(transfer_id, account_id): Decimal}`` covering every leg.
    """
    basis = cash_ledger.derived_amount_basis(
        seed_user["user"].id, seed_user["scenario"].id,
    )
    return cash_ledger.amounts_by_key(legs, basis)


def _mark_done_from_leg(auth_client, transfer_id, account_id):
    """Settle the transfer the way the grid does since plan step balance:X-bi-6-1.

    The grid draws a transfer as a LEG read off its parent and the leg's
    Mark Paid posts to the TRANSFER's door with ``leg_account_id`` (ruling
    R-BAL87); these cases posted to the SHADOW row's transaction door until
    that leaf deleted the shadow branch.  The leg is *transfer_id*'s on
    *account_id*; the response is the leg's cell.  It took the loan-side
    shadow row and read only its ``transfer_id`` and ``account_id`` until plan
    step balance:X-bi-6-4d-2 stopped the shadow being born, so it takes those
    two now (ruling **R-BAL167** class 4).
    """
    return auth_client.post(
        f"/transfers/instance/{transfer_id}/mark-done",
        data={"leg_account_id": str(account_id)},
    )


def _loan_payment_legs(loan_id, scenario_id):
    """Return both legs of every transfer into *loan_id* in *scenario_id*.

    From-side first, transfers in id order.  It was
    ``_loan_transfer_shadows`` and returned every shadow row in the scenario
    -- both sides, and IGNORING ``loan_id`` -- until plan step
    balance:X-bi-6-4d-2 stopped the shadows being born (ruling **R-BAL167**
    class 4).  The legs are read off each transfer with
    :func:`~app.services.transfer_legs.leg_of`, so both sides stay covered
    and the parameter now selects what it names.
    """
    payments = (
        db.session.query(Transfer)
        .filter(
            Transfer.to_account_id == loan_id,
            Transfer.scenario_id == scenario_id,
        )
        .order_by(Transfer.id)
        .all()
    )
    return [
        transfer_legs.leg_of(xfer, account_id)
        for xfer in payments
        for account_id in (xfer.from_account_id, loan_id)
    ]


def _first_payment(loan_id, scenario_id, due_date=None):
    """Return the transfer into *loan_id* due on *due_date*, or the first one.

    Where these cases found the loan-side SHADOW row due that day (or the
    first by id), until plan step balance:X-bi-6-4d-2 stopped the shadows
    being born (ruling **R-BAL167** class 4): the shadow copied its due date
    and pay period off this transfer, and its leg on the loan is
    ``transfer_legs.leg_of(xfer, loan_id)``.  With *due_date* it insists on
    exactly one, as the shadow lookup did.
    """
    query = db.session.query(Transfer).filter(
        Transfer.to_account_id == loan_id,
        Transfer.scenario_id == scenario_id,
    )
    if due_date is not None:
        return query.filter(Transfer.due_date == due_date).one()
    return query.order_by(Transfer.id).first()
