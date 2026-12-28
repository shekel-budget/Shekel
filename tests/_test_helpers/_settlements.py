"""The settlement a status change carries, a payment kept as the app kept one before
step#6229, and a matched record whose stored day and amount are not its bank line's.
"""

from sqlalchemy import text

from app.extensions import db
from tests._settle_days import typed

from ._prices_and_rules import priced_alone
from ._step_downs import step_down_through_the_payment_rule


def settlement_if_settling(txn, new_status_id, submitted=None):
    """Return the :class:`Settlement` a fixture owes the seam, or ``None``.

    A fixture that drives ``status_seam.apply_status_change`` directly is
    settling a row the long way round, and since plan step X-au-c3 a settle
    states WHAT MOVED as well as when.  This answers what such a fixture means
    -- and it answers ARM FOR ARM the way the real verbs do, because a fixture
    producing a record no door can write builds a row the app could never have
    created, and every test over that row grades the wrong branch in silence.

    The two arms, mirroring
    ``transaction_service._settle.settle_transaction`` and
    ``transfer_service._settle.settle``:

      * an ENVELOPE (``settles_from_entries``) records the ``purchases`` basis
        and stores NO figure -- its own entries state it.  Taking the
        ``derived`` arm here stored the PLAN instead, so
        ``row_valuation.settled_figure`` answered a stored column for every
        fixture-built settled envelope where the app answers from its children;
      * the ECHO rule (finding **N-231**): a *submitted* figure equal to what
        the row would book anyway is not a correction, so it records
        ``derived`` rather than manufacturing a human's figure nobody typed.

    ``None`` for a move that does not ENTER the settled band, which the seam
    requires: a record offered beside a Projected / Cancelled status is
    refused, and leaving the band takes the payment away (step#6229).

    **What the settle BOOKS is the app's own published rule**
    (``transaction_service.settle_amounts_by_key``, asked of the row alone
    over a basis built the way the verb builds one), not the row's
    ``estimated_amount`` column.  It WAS that column
    until plan step balance:X-au-e, on the stated ground that "such rows own
    their plan, so the two agree" -- true while a generated row stored a figure
    and false the moment one stopped.  A generated row is DERIVED now and its
    column is NULL, so the old spelling handed the seam
    ``Settlement(amount=None, source=None)`` and every fixture that settles a
    generated row died on the record's own refusal: *a 'derived' settlement
    must state the figure that moved*.  Reading the rule instead is what makes
    this helper's promise -- that it answers ARM FOR ARM the way the real verbs
    do -- true again rather than true of the rows fixtures happened to build.

    Args:
        txn: The row being moved, at its PRE-move status.
        new_status_id: The status the fixture is moving it to.
        submitted: A figure a human typed, when the fixture is exercising a
            correction.

    Returns:
        The ``Settlement`` to hand the seam, or ``None``.
    """
    # Pylint: ``import-outside-toplevel`` -- the lazy-app-import
    # convention every helper in this module follows.
    # pylint: disable=import-outside-toplevel
    from app.services.status_seam import Settlement
    from app.services.cash_ledger import derived_amount_basis
    from app.services.transaction_service import (
        settle_amounts_by_key,
        settles_from_entries,
    )
    from app.utils.balance_predicates import enters_settled_band

    if not enters_settled_band(txn, new_status_id):
        return None
    if settles_from_entries(txn):
        return Settlement(amount=None, source=None)
    # ONE basis for the whole act, exactly as ``settle_transaction`` builds it.
    booked = priced_alone(
        settle_amounts_by_key, txn,
        derived_amount_basis(txn.account.user_id, txn.scenario_id),
    )
    # A fixture's figure is a PERSON's, stated as such (plan step X-bi-3e-1,
    # ruling R-BAL69): the verbs take the figure and its writer as one value.
    correction = (
        typed(submitted) if submitted is not None and submitted != booked
        else None
    )
    return Settlement.from_settle(booked, correction)


def leave_a_kept_payment(item):
    """Set a paid row or transfer back to Projected as the app did before step#6229.

    An undo removes a payment now.  A revert KEPT it (ruling **R-BAL61**):
    un-dated, its statement link released, any bank match still naming it, and
    a transfer's ``settled_figure`` standing.  No door writes that state any
    more and the database refuses it, so this first steps the schema down
    through the revision that refuses it
    (:func:`~tests._test_helpers.step_down_through_the_payment_rule`), which
    commits what the case has staged.  For ``tests/test_models`` alone: the
    migrations older than step#6229 must still cross the state.  A test of the
    app sets a payment back with :func:`undo_payment`.  Planted by SQL, each
    row's counter moved as the seam's write moved it.  Flushes; the caller
    commits.

    Args:
        item: A settled :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer` whose payment is dated.
    """
    # Pylint: ``import-outside-toplevel`` -- same lazy-app-import
    # convention every helper in this module follows.
    # pylint: disable=import-outside-toplevel
    from app import ref_cache
    from app.enums import StatusEnum
    from app.models.transfer import Transfer

    step_down_through_the_payment_rule(db.session)
    db.session.flush()
    is_transfer = isinstance(item, Transfer)
    holder = (
        "expense_transfer_id = :id OR income_transfer_id = :id" if is_transfer
        else "transaction_id = :id"
    )
    kept = db.session.execute(
        text(
            "UPDATE budget.transaction_entries SET settled_on = NULL, "
            "settled_day_basis_id = NULL, reconciled_by_id = NULL, "
            "version_id = version_id + 1 "
            f"WHERE covers_settlement AND ({holder})"
        ),
        {"id": item.id},
    ).rowcount
    assert kept == (2 if is_transfer else 1), f"{kept} payments kept"
    released = "" if is_transfer else (
        "settled_on = NULL, settled_day_basis_id = NULL, reconciled_by_id = NULL, "
    )
    db.session.execute(
        text(
            f"UPDATE budget.{'transfers' if is_transfer else 'transactions'} "
            f"SET {released}status_id = :projected, version_id = version_id + 1 "
            "WHERE id = :id"
        ),
        {"id": item.id, "projected": ref_cache.status_id(StatusEnum.PROJECTED)},
    )
    db.session.expire_all()


def spoil_what_is_stored(record_ids, *, day=9, amount=1000, bought=None):
    """Make matched records store another day and amount than their bank line gives them.

    What a match writes into a record is the bank's day and amount again, so a test that they
    are READ from the line has to make the two differ, which no door does (**ruling#563**).
    The session forgets what it holds.  The caller commits.

    Args:
        record_ids: The records' ids.
        day: How many days later the stored day is made; ``None`` takes it away.
        amount: How many dollars are added to the stored amount, which for one side of a
            transfer is the transfer's own.
        bought: The day a purchase is stored as bought, or ``None`` to leave it.
    """
    db.session.flush()
    named = {"ids": list(record_ids), "days": day, "dollars": amount, "bought": bought}
    if day is None:
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET settled_on = NULL, "
            "settled_day_basis_id = NULL WHERE id = ANY(:ids)"
        ), named)
    else:
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET settled_on = settled_on + :days, "
            "purchased_on = CASE WHEN covers_settlement THEN purchased_on + :days "
            "ELSE purchased_on END WHERE id = ANY(:ids)"
        ), named)
    if bought is not None:
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET purchased_on = :bought WHERE id = ANY(:ids)"
        ), named)
    db.session.execute(text(
        "UPDATE budget.transaction_entries SET amount = amount + :dollars WHERE id = ANY(:ids)"
    ), named)
    db.session.execute(text(
        "UPDATE budget.transfers SET settled_figure = settled_figure + :dollars WHERE id IN ("
        "SELECT coalesce(expense_transfer_id, income_transfer_id) "
        "FROM budget.transaction_entries WHERE id = ANY(:ids))"
    ), named)
    db.session.expire_all()
