"""The settlement a status change carries, and a matched record whose stored day and amount are
not its bank line's.
"""

from sqlalchemy import text

from app.extensions import db
from app.services.cash_ledger import derived_amount_basis
from app.services.status_seam import Settlement
from app.services.transaction_service import settle_amounts_by_key, settles_from_entries
from app.utils.balance_predicates import enters_settled_band, settled_status_ids

from ._prices_and_rules import priced_alone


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

      * an ENVELOPE (``settles_from_entries``) states NO figure -- its own
        purchases do.  Stating the PLAN here instead made every fixture-built
        settled envelope hold a payment no door gives one;
      * the ECHO rule (finding **N-231**): a *submitted* figure equal to what
        the row would book anyway is not a correction, so nobody is said to
        have stated it.

    ``None`` for a move that does not ENTER the settled band, which the seam
    requires: a record offered beside a Projected / Cancelled status is
    refused, and leaving the band takes the payment away (step#6229).

    **What the settle BOOKS is the app's own published rule**
    (``transaction_service.settle_amounts_by_key``, asked of the row alone
    over a basis built the way the verb builds one), not the row's
    ``estimated_amount`` column.  It WAS that column
    until plan step balance:X-au-e, on the stated ground that "such rows own
    their plan, so the two agree" -- true while a generated row stored a figure
    and false the moment one stopped, since a generated row is DERIVED now and
    its column is NULL.  Reading the rule instead is what makes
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
    if not enters_settled_band(txn, new_status_id):
        return None
    if settles_from_entries(txn):
        return Settlement(amount=None)
    # ONE basis for the whole act, exactly as ``settle_transaction`` builds it.
    booked = priced_alone(
        settle_amounts_by_key, txn,
        derived_amount_basis(txn.account.user_id, txn.scenario_id),
    )
    # A fixture's figure is a PERSON's, stated as such (plan step X-bi-3e-1,
    # ruling R-BAL69): the verbs take the figure and its writer as one value.
    correction = (
        submitted if submitted is not None and submitted != booked
        else None
    )
    return Settlement.from_settle(booked, correction)


def spoil_what_is_stored(record_ids, *, day=9, amount=1000, bought=None):
    """Make matched records store another day and amount than their bank line gives them.

    What a record stores is what was put down, which can be what its line says, so a test that
    the line is READ has to make the two differ, whatever was put down.  An amount only the line
    gives is stored nowhere, so there is none to spoil: a case that needs one stored states it
    before the match.
    The session forgets what it holds.  The caller commits.

    Args:
        record_ids: The records' ids, each one side of money that moved.
        day: How many days later the stored day is made; ``None`` takes the bank day away.
        amount: How many dollars are added to the stored amount, which for one side of a
            transfer is the transfer's own.
        bought: The day a purchase is stored as bought, or ``None`` to leave it.
    """
    db.session.flush()
    named = {"ids": list(record_ids), "days": day, "dollars": amount, "bought": bought}
    if day is None:
        db.session.execute(text(
            "UPDATE budget.financial_event_sides SET stated_bank_day = NULL WHERE id = ANY(:ids)"
        ), named)
    else:
        # The day a payment or a transfer was made moves with it, and a purchase's stays.
        db.session.execute(text(
            "UPDATE budget.financial_events e SET occurred_on = e.occurred_on + :days "
            "WHERE e.id IN (SELECT event_id FROM budget.financial_event_sides "
            "WHERE id = ANY(:ids)) AND NOT EXISTS (SELECT FROM budget.financial_event_shares h "
            "JOIN budget.transactions t ON t.id = h.transaction_id WHERE h.event_id = e.id "
            "AND (t.closed_on IS NOT NULL OR t.status_id <> ALL(:settled)))"
        ), {**named, "settled": list(settled_status_ids())})
        db.session.execute(text(
            "UPDATE budget.financial_event_sides SET stated_bank_day = stated_bank_day + :days "
            "WHERE id = ANY(:ids)"
        ), named)
    if bought is not None:
        db.session.execute(text(
            "UPDATE budget.financial_events SET occurred_on = :bought WHERE id IN ("
            "SELECT event_id FROM budget.financial_event_sides WHERE id = ANY(:ids))"
        ), named)
    db.session.execute(text(
        "UPDATE budget.financial_event_shares SET amount = amount + :dollars WHERE event_id IN ("
        "SELECT event_id FROM budget.financial_event_sides WHERE id = ANY(:ids))"
    ), named)
    db.session.expire_all()
