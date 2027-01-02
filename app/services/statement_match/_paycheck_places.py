"""Which paychecks a repeating bill had a place in, whatever became of it there.

step#7760.  $150.00 goes to savings every paycheck, and a bank line is near the next paycheck's
plan as well as its own paycheck's.  An import that matched it to the next one's, because its own
is answered already, would mark a payment nobody has made as paid, and the forecast would read
$150.00 too high from then on.  So the next one's counts only where the line's own paycheck never
had the bill (:mod:`._certain`).

**Only a row its schedule wrote is its place.**  One item holds a repeating bill and what was
bought beside it under the same name (step#6532): an Amazon purchase added to this paycheck says
nothing of whether the subscription of that name had a payment in it.

**Whatever became of it counts**: unpaid at any amount, paid by a line or by a press, paid from
another account, cancelled, or deleted.  Each says the bill had its place in that paycheck and what
he made of it.  So this reads what the page's own items leave out: a cancelled row, a row hidden
with its archived item, and a month he deleted, whose row is gone and which the item remembers
(:mod:`app.services.deleted_occurrences`).

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, plain data
out, no Flask import.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import true

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.deleted_month_return import months_to_bring_back

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection

    from ._scope import ReviewScope

#: A bill's place in one paycheck: its definition
#: (:attr:`~._subjects.CandidateRow.definition`) and the paycheck's id.
Place = tuple[tuple[bool, int], int]


def places_had(scope: "ReviewScope", places: "Collection[Place]") -> "set[Place]":
    """Return the places these bills had, each one of *places* they did among them.

    Args:
        scope: The pass.
        places: The bills, each the owner's, and the paychecks asked about.

    Returns:
        The places.  A bill a month was deleted from can add one nobody asked about.
    """
    had = _with_a_row(scope, places)
    for bill in {bill for bill, _paycheck in set(places) - had}:
        had |= _deleted(scope, bill)
    return had


def _with_a_row(scope: "ReviewScope", places: "Collection[Place]") -> "set[Place]":
    """Return the places a row of the bill is in, in any state.

    A bill's or a deposit's is one its schedule wrote.  Every transfer of an item is one: nothing
    is added to an item of transfers by itself.
    """
    asked = [(number, paycheck) for (_is_a_transfer, number), paycheck in places]
    if not asked:
        return set()
    return {
        ((is_a_transfer, number), paycheck)
        for is_a_transfer, row, definition, is_its_own in (
            (False, Transaction, Transaction.template_id, Transaction.first_due_on.is_not(None)),
            (True, Transfer, Transfer.transfer_template_id, true()),
        )
        for number, paycheck in db.session.query(definition, row.pay_period_id).filter(
            row.user_id == scope.owner_id,
            row.scenario_id == scope.ctx.scenario_id,
            db.tuple_(definition, row.pay_period_id).in_(asked),
            is_its_own,
        )
    }


def _deleted(scope: "ReviewScope", bill: "tuple[bool, int]") -> "set[Place]":
    """Return the places the owner deleted one month of a bill from."""
    is_a_transfer, number = bill
    definition = db.session.get_one(
        TransferTemplate if is_a_transfer else TransactionTemplate, number,
    )
    return {
        (bill, month.placement.period.period_id)
        for month in months_to_bring_back(definition, scope.ctx)
    }
