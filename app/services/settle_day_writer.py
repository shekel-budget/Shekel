"""
Shekel Budget App -- The one assignment of a plan row's settle day and its basis

:func:`record_settle_day` writes the pair a :class:`~app.services.settle_day.SettleDay`
is, on the row of a bill, a paycheck or an envelope.  Money that moved has its own days,
written by :mod:`app.services.money_writer` alone (step#6235); the row's copy goes at
step#6236, and this module with it.  The value and its decode are
:mod:`app.services.settle_day`'s, which imports nothing above it; this door asks
the cash ledger one question first, so it stands above it (step#6231).

**The question is the boundary rule** (plan step X-f3c-2b, finding **N-378**):
:func:`app.services.cash_ledger.reject_movement_before_books_open`, whether the
day about to be written predates the account's opening equity -- money already
inside that figure, which the fold would then count twice.  The database's own
constraint trigger is what makes the rule hold for a writer nobody enumerated.

No session of its own, no commit, no Flask.
"""

from app.models.mixins import SettleDatedMixin
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.settle_day import SettleDay


def record_settle_day(
    row: SettleDatedMixin, settle_day: "SettleDay | None",
) -> None:
    """Write *settle_day* onto *row*, or clear the pair when it is ``None``.

    **The ONE assignment of a plan row's pair**, so the two columns cannot be written
    apart by any door that goes through it.  Its storage-tier backstop is each
    table's ``ck_*_settle_day_basis_pairing`` -- a BICONDITIONAL, so a day
    without a basis AND a basis left behind with no day are both unstorable.

    **The biconditional was the difference from the FIGURE's pairing one
    column over, and it is deliberate** (developer, 2026-08-22).  The row's own
    figure columns carried a bare implication
    (``ck_transactions_settled_amount_needs_basis``, deleted with them at plan
    step ``balance:X-bi-4b-2``) because a revert released the day and kept what
    moved, so a figure outlived the assertion that recorded it, until step#6229
    made an undo take both.  The day and its basis never had such an asymmetry:
    the basis describes the day, so the two share one lifetime, and the stronger
    constraint costs nothing and forbids the residue an undo would otherwise be
    free to leave.

    **It refuses a day the account's books do not reach** (plan step X-f3c-2b,
    finding **N-378**).  Where the books start holds the balance at the CLOSE
    of its day -- an opening record's ``opened_on``, or a configured loan's
    origination (card step#2436, **ruling#3954**;
    :func:`app.services.cash_ledger.books_start`) -- so a movement dated on or
    before that day is already inside it and would be counted a second time.
    Asked BEFORE either column is assigned, so a refused call leaves the row
    untouched -- the same ordering
    :func:`app.services.status_seam.apply_status_change` keeps for its own
    refusals, and for the same reason.  The CLEAR arm is not bounded: dropping
    a day withdraws an assertion and states nothing about when money moved,
    which is the identical carve-out ``settle_day_for_status`` makes for the
    floor (ruling R-EG's unlock path).

    Mutates in place.  Does not flush or commit.

    Args:
        row: The plan row to write.  Its ``account_id`` is what the boundary above
            is asked about.
        settle_day: What it now records, or ``None`` to clear both columns --
            which is what a revert, a cancel and an emptied date box each mean.

    Raises:
        ValidationError: When *settle_day*'s day is on or before the day the
            account's books start (from
            :func:`app.services.cash_ledger.reject_movement_before_books_open`).
    """
    if settle_day is None:
        row.settled_on = None
        row.settled_day_basis_id = None
        return
    reject_movement_before_books_open(row.account_id, settle_day.day)
    row.settled_on = settle_day.day
    row.settled_day_basis_id = settle_day.basis_id
