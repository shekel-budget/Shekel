"""The transfer sides a statement could be showing, which a payment line is offered alone.

step#5047, task#5273, ruling#5257.  One side of a transfer on the screen's
account, still planned or paid.  Most lines are offered them among the account's
whole offer set (:func:`~._candidates.candidates_for`), and a line the bank files
as a payment to another account the owner holds is offered them ALONE
(:func:`~._undisposed.inbox_partition`): such a line is a transfer, so it is
suggested its transfer side or nothing, and only a side of a transfer into a card
or a loan, which that walk keeps (ruling#5704, ruling#5793).

**Its own module so the grid's badge reaches them without the rest**
(:func:`~._undisposed.awaiting_review_count`).  The badge counts the lines
the Reconcile page asks about, and a payment line is asked about when it has
a suggestion, so the badge proposes it too, which needs these sides and nothing
else.  Measured on production's copy of 2026-12-21 (its Checking: 101 planned
sides, 26 paid): the two kinds took 21 ms and 5 ms, against 205 ms for the whole
offer set.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.services.money_moved import transferred_on

from ._leg_valuation import leg_candidate, offered_legs
from ._settle_price import settle_prices
from ._subjects import CandidateRow, RowKind
from ._valuation import recorded_rows

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.cash_ledger import AmountBasis
    from app.services.pay_calendar import PayCalendar


def transfer_sides(
    account_id: int, calendar: "PayCalendar", basis: "AmountBasis",
) -> "list[CandidateRow]":
    """Return the transfer sides on *account_id* a statement could be showing.

    What the page's whole offer set (:func:`~._candidates.candidates_for`) holds
    of transfers, in the order it holds them: the badge and the page propose the
    same lines against them and must reach the same suggestions.

    Args:
        account_id: The cash account the statement is for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`,
            which is the ownership scope.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`,
            which prices the planned sides and says whose budget all of them are
            in.

    Returns:
        The sides already recorded, then those still planned.
    """
    planned, _unpriceable = planned_sides(account_id, calendar, basis)
    return [
        *recorded_rows(
            transferred_on(account_id, basis.scenario_id), calendar,
        ),
        *planned,
    ]


def planned_sides(
    account_id: int, calendar: "PayCalendar", basis: "AmountBasis",
) -> "tuple[list[CandidateRow], list[tuple[RowKind, int]]]":
    """Return the still-planned transfer LEGS on *account_id* a statement could be showing.

    **The fourth subject's arm** (rulings **R-BAL87**, **R-BAL106**,
    **R-BAL159**): one side of a Projected transfer, offered as the TRANSFER and
    keyed by it.  The scope is ``transfer_legs.offerable_transfer_legs``' -- the
    Reconcile page's too -- and every clause is
    :func:`~._candidates.planned_rows`', read off the TRANSFER: this account is
    one of its endpoints; it is in the pass's budget; it is Projected and live
    (ruling **R-JM**), so neither side holds a record; and its pay period is one
    of the OWNER's saved periods.  Priced off the transfer alone
    (:func:`~._settle_price.settle_prices`).

    Args:
        account_id: The cash account the statement is for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`
            -- whose ``user_id`` is the owner the loader scopes by.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`.

    Returns:
        ``(candidates, unpriceable)`` -- one :class:`~._subjects.CandidateRow`
        per offerable leg, by transfer id (every leg here carries no day), and
        the ``(kind, id)`` of the legs that could not be priced.
    """
    candidates = []
    unpriceable = []
    legs = offered_legs(account_id, calendar, basis)
    # The arm's legs priced as ONE set (ruling#4557).
    prices = settle_prices(legs, basis)
    for leg in legs:
        amount = prices[leg.cell_key]
        if amount is None:
            unpriceable.append((RowKind.LEG, leg.transfer.id))
            continue
        candidate = leg_candidate(leg, calendar, amount)
        if candidate is not None:
            candidates.append(candidate)
    candidates.sort(key=lambda row: row.row_id)
    return candidates, unpriceable
