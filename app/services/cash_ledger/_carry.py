"""
Shekel Budget App -- Cash ledger: an envelope's UNSPENT BUDGET.

Carry Forward Unpaid splits one envelope's budget across two paychecks: the
source settles at what it spent and the rest rolls into the next paycheck's row
of the same definition (plan step ``balance:X-ax``, ruling **plan#3973**).  The
rollover is RECORDED as a link on the source (``Transaction.rolled_into_id``,
plan#3985) and its amount is DERIVED from the source every time it is read,
never stored, so money added to, removed from or re-costed on the source later
moves the target's figure with nothing to keep in step (``CLAUDE.md`` rule 14).

**What lives here is the one statement of an envelope's unspent budget**
(:func:`unspent_budget`), and the one of what each envelope carries into a row
(:func:`_carries_into`).  The first is what a still-projected envelope holds
back from its account (:func:`._amounts._entry_aware_amount`), what a settled
one carries forward and what the carry-forward confirmation says one will
carry, one quantity read at two moments.  It was
``_amounts._entry_checking_impact`` and two copies in ``carry_forward_service``
(the execute path and the preview) until plan#3987; three spellings that agreed
are still three spellings.  It is a module of its own because
:mod:`._amount_source` is the rule dispatch, near its line cap, and a carry is
not a fifth rule but a composition over them.

**Where a carry's inputs come from is the row, not the pass** (ruling
**plan#4052**).  The sources carried into a row are a relation of that row
(``Transaction.carried_from``), an input of the amount model's declared graph
(:data:`._input_graph.PRICING`) loaded by each set door with the row's
definition and price history, so the carried amount needs no per-request cache
and no cache can disagree with a link or purchase written in the same request.
A first build held the owner's links in a per-request snapshot on the
:class:`~._amount_basis.AmountBasis`; the developer ruled it a fence.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): plain data and ORM
rows in, ``Decimal`` out; no Flask import, no writes.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from decimal import Decimal
from typing import NamedTuple

from app.models.transaction import Transaction
from app.services.row_valuation import purchases_total


class Carry(NamedTuple):
    """What one settled envelope carries into the row it rolled into.

    Attributes:
        source: The envelope the money comes from.
        amount: Its unspent budget (:func:`unspent_budget`), never negative;
            zero for one that spent its whole budget.
    """

    source: Transaction
    amount: Decimal


def unspent_budget(budget: Decimal, spent: Iterable) -> Decimal:
    """Return an envelope's UNSPENT BUDGET: its budget less what it spent, floored at zero.

    One expression::

        unspent = max(budget - sum(spent), 0)

    Read at two moments of one envelope.  While it is Projected, it is what the
    envelope still holds back from its account
    (:func:`._amounts._entry_aware_amount`); once it has settled and a carry
    linked it forward, it is what rolls into the next paycheck's row
    (:func:`_carries_into`).  Every purchase counts, debit or card, posted or
    not: a purchase already recorded is not budget still to spend, whichever
    account its money leaves through (ruling **R-BAL77**, plan step
    ``balance:X-bi-4a``).

    **The reservation was three buckets through plan step ``X-bi-3e``, and
    ruling R-BAL77 is what reduced it** (plan step ``balance:X-bi-4a``).  It
    read ``max(E - P - C, U)`` -- the budget less the POSTED debits (already
    cash movements of their own, ruling **R-FM**) and the card purchases
    (which leave through a CC Payback sibling), floored at the UNPOSTED
    debits, so an envelope could never reserve less than the purchases nobody
    had yet seen leave.  That floor was the projection's only home for an
    un-dated purchase, and it lived inside the PROJECTED row's valuation --
    which is why a purchase under a CLOSED envelope had to be booked by the
    row's own leg on the close day instead, a second home for the same
    dollars.  The identity this docstring already carried is what split
    them::

        max(E - P - C, U)  ==  U + max(E - P - C - U, 0)
                           ==  U + max(E - sum(entries), 0)

    -- exact for EVERY sign of ``U`` (a refund is a negative purchase, ruling
    **bank_import:R-II**), checked exhaustively over the four terms.  The
    first term, ``U``, is now the account's movements IN FLIGHT
    (:func:`~._events.in_flight_movements`), one plan item per un-dated
    purchase whatever its parent's status; the second is this function.  So
    an envelope budgeting `$100.00` with a `$120.00` posted purchase and a
    `$40.00` refund not yet posted holds back ``max(100 - 80, 0) = 20.00``
    here and ``-40.00`` in flight: the refund arrives (`+40.00`) and `$20.00`
    of the budget is still expected to leave -- the same ``-20.00`` the
    three-bucket form answered, in two items that each say what they are.

    **What this does NOT ask, and why**: whether a purchase has POSTED.  That
    question moved out of here twice before it left entirely -- a stored
    ``is_cleared`` boolean written by a bulk UPDATE at every true-up, then a
    derivation against the account's latest asserted day (ruling R-DH (d)),
    then the RECORDED statement (ruling R-FL) -- and ruling R-FM made a
    posted purchase a cash movement of its own in the walk, on its own day,
    where :class:`~._clearing.StatementCoverage` asks which statement cleared
    it.  A purchase not yet posted is a movement in flight, held by the plan
    beside this.  So this reduction asks one fact about the row in front of
    it -- what has been recorded against its budget -- and no fact about the
    account or the bank.

    **The floor is against an OVERSPENT envelope and never against a refunded
    one** (developer ruling **bank_import:R-IK**, 2026-09-01).  A merchant
    credit is a NEGATIVE purchase (ruling **bank_import:R-II**), so the sum can
    be negative and the unspent budget can EXCEED the budget: an envelope
    budgeting `$100.00` holding one `-$50.00` refund carries `$150.00` forward
    and settles at `-$50.00`, which together conserve `$100.00` of plan across
    the two paychecks.  It is what ``entry_service.compute_remaining`` answers
    for the same row on screen; capping it at the budget was put to the
    developer with those numbers and refused.  An envelope budgeting `$100.00`
    that spent `$130.00` carries `$0.00`, never `-$30.00`.

    **What "spent" is depends on which moment is asked, and each caller hands
    the entries that moment calls spend.**  A PROJECTED envelope has spent its
    PURCHASES (``Transaction.purchases``, ruling **R-BAL68**): a payment a
    reverted close left under it is not spend, so the whole budget still
    stands.  A SETTLED envelope has spent everything it RECORDED
    (``Transaction.entries``, whose sum is ``row_valuation.settled_figure``):
    its purchases, or, for one carried with none, the payment an owner records
    afterwards by typing its Actual.  Read as purchases alone, that envelope
    would carry its whole `$100.00` forward beside the `$20.00` it was just
    said to have spent, and one budget would pay out `$120.00` (plan step
    ``balance:X-ax``).  A carry's close takes any kept payment off the books,
    so on the day it is made the two readings agree.

    Args:
        budget: The envelope's budget: its resolved amount, carried money
            included (:func:`._amount_source._resolve_transaction_amount`).
        spent: The entries the envelope spent, each exposing ``amount``;
            empty for none.

    Returns:
        The unspent budget, never negative.
    """
    return max(budget - purchases_total(spent), Decimal("0"))


def _carries_into(
    row: Transaction, budget_of: Callable[[Transaction], Decimal],
) -> Iterator[Carry]:
    """Yield what each envelope linked into *row* carries into it.

    ``unspent_budget(budget_of(source), source.entries)`` for each source that
    still carries (:func:`_still_carries`), one that carries nothing included.
    Two readers: the composition sums the amounts
    (:func:`._amount_source._resolve_transaction_amount`) and the edit forms
    name them (:func:`._own_amounts.carries_by_key`), so the money a form says
    was carried in is the money the row's amount counts.

    Args:
        row: The row the envelopes rolled into, its carry inputs loaded by the
            door that asks (:data:`._input_graph.PRICING`).
        budget_of: What a source's budget is: its resolved amount, carried
            money included.  Handed in, because that is the amount resolver,
            which reads this module.

    Yields:
        One :class:`Carry` per source, in the relation's own order.
    """
    for source in row.carried_from:
        if _still_carries(source):
            yield Carry(source, unspent_budget(budget_of(source), source.entries))


def _still_carries(source) -> bool:
    """Return whether *source*, an envelope linked into another row, carries anything into it.

    A soft-deleted envelope carries nothing: its budget left the plan with it.
    Its link stays, so a restore brings the carry back.  One question with two
    readers: the carries skip a source that answers ``False``
    (:func:`_carries_into`), and the declared graph then reads none of that
    source's inputs (:mod:`._input_graph`), so the load and the price cannot
    come to count different sources.

    Args:
        source: A :class:`~app.models.transaction.Transaction` of some row's
            ``carried_from``.

    Returns:
        ``True`` while the source is not deleted.
    """
    return not source.is_deleted
