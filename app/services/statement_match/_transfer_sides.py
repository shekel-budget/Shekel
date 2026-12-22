"""The transfer sides a statement could be showing, which a payment line is offered alone.

step#5047, task#5273, ruling#5257.  One side of a transfer on the screen's
account, still planned or paid: the two arms :func:`transfer_sides` reads
(:func:`_leg_candidates` and :func:`_leg_settlement_candidates`).  Every
other line is offered them among the account's whole offer set
(:func:`~._candidates.candidates_for`, which takes them from here), and a line
the bank files as a payment to another account the owner holds is offered
them ALONE (:func:`~._undisposed.inbox_partition`): such a line is a transfer,
so it is suggested its transfer side or nothing, and only a side of a transfer
into a card or a loan, which that walk keeps (ruling#5704, ruling#5793).

**Its own module so the grid's badge reaches them without the rest**
(:func:`~._undisposed.awaiting_review_count`).  The badge counts the lines
the Reconcile page asks about, and a payment line is asked about when it has
a suggestion, so the badge proposes it too, which needs these sides and not the
other arms.  Measured on production's copy of 2026-12-21 (its Checking: 101
planned sides, 26 paid): the two arms took 21 ms and 5 ms, against 205 ms for
the whole offer set.  Moved here from :mod:`._candidates` unchanged, which also
keeps that module under the 1,000-line bound.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services import transfer_legs
from app.utils.balance_predicates import balance_contributing_clause

from ._leg_valuation import leg_candidate, matched_elsewhere, offered_legs
from ._settle_price import settle_prices
from ._subjects import CandidateRow, RowKind
from ._valuation import leg_settlement_candidate

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services import cash_ledger
    from app.services.pay_calendar import PayCalendar


@dataclass(frozen=True)
class TransferSides:
    """One account's transfer sides, as the two arms read them.

    Attributes:
        paid: Each paid side's covering movement on the account, UNORDERED:
            :func:`~._candidates.candidates_for` sorts them with the rows'
            payments, by recorded day.
        planned: Each still-planned side, by transfer id.
        unpriceable: The ``(kind, id)`` of the planned sides nothing could
            price, which the screen counts.
    """

    paid: "list[CandidateRow]"
    planned: "list[CandidateRow]"
    unpriceable: "list[tuple[RowKind, int]]"

    @property
    def rows(self) -> "tuple[CandidateRow, ...]":
        """Return every side, paid then planned: the order a payment line is offered them in.

        One order for the page and the badge, which propose the same lines
        against them and must reach the same suggestions.
        """
        return (*self.paid, *self.planned)


def transfer_sides(
    account_id: int, calendar: "PayCalendar",
    period_ids: "Collection[int]",
    basis: "cash_ledger.AmountBasis",
) -> TransferSides:
    """Return the transfer sides on *account_id* a statement could be showing.

    Args:
        account_id: The cash account the statement is for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`,
            which is the ownership scope.
        period_ids: The owner's saved pay-period ids, read once by the caller
            (``calendar.saved_by_id().keys()``) and threaded to every arm.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`,
            which prices the planned sides.

    Returns:
        The :class:`TransferSides`.
    """
    planned, unpriceable = _leg_candidates(
        account_id, calendar, period_ids, basis,
    )
    return TransferSides(
        paid=_leg_settlement_candidates(account_id, calendar, period_ids),
        planned=planned,
        unpriceable=unpriceable,
    )


def _leg_candidates(
    account_id: int, calendar: "PayCalendar",
    period_ids: "Collection[int]",
    basis: "cash_ledger.AmountBasis",
) -> "tuple[list[CandidateRow], list[tuple[RowKind, int]]]":
    """Return the still-planned transfer LEGS on *account_id* a statement could be showing.

    **The fourth subject's arm** (leaf ``balance:X-bi-6-4c-1``, rulings
    **R-BAL87**, **R-BAL106**, **R-BAL159**): one side of a Projected transfer
    whose money has not moved on this account, offered as the TRANSFER and
    keyed by it, where :func:`~._candidates._transaction_candidates` offered the transfer's
    shadow row until that leaf.  The scope is
    ``transfer_legs.offerable_transfer_legs``' -- the reconcile panel's since
    leaf ``X-bi-6-4c-2`` -- and every clause is the row arm's, read off the
    TRANSFER:

    * this account is one of its endpoints (either side);
    * it is Projected and live (ruling **R-JM**: a transfer leg reads its
      parent), so neither side holds a dated movement (the status-band
      rule; ruling **R-BAL79** had the movement decide a side until plan
      step ``balance:X-bi-6-5``'s third leaf);
    * its pay period is one of the OWNER's saved periods -- the owner the
      calendar is, the scope's ownership clause.

    When it replaced the row arm's shadow offer, it offered exactly the
    transfers whose shadow that arm had offered on every door-written state
    (a Projected parent's two shadows were Projected, live and filed in its
    period -- Transfer Invariants 1, 3 and 4).  Priced by
    :func:`~._settle_price.settle_prices`, off the transfer alone: a transfer
    whose twin pair was DAMAGED was offered like any other (ruling
    **R-BAL235**; it was counted among the unpriceable and not offered,
    ruling **R-BAL158**, until plan step ``balance:X-bi-6-4d-2``), and a
    transfer has no twin pair now.  Not scoped by scenario, for
    :func:`~._candidates._transaction_candidates`' reason.

    Args:
        account_id: The cash account the statement is for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`
            -- whose ``user_id`` is the owner the loader scopes by.
        period_ids: The owner's saved pay-period ids.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`.

    Returns:
        ``(candidates, unpriceable)`` -- one :class:`~._subjects.CandidateRow`
        per offerable leg, by transfer id (every leg here carries no day), and
        the ``(kind, id)`` of the legs that could not be priced.
    """
    candidates = []
    unpriceable = []
    legs = offered_legs(account_id, calendar.user_id, period_ids)
    # The arm's legs priced as ONE set (ruling#4557).
    prices = settle_prices(legs, basis)
    matched = matched_elsewhere(account_id, (leg.transfer.id for leg in legs))
    for leg in legs:
        amount = prices[leg.cell_key]
        if amount is None:
            unpriceable.append((RowKind.LEG, leg.transfer.id))
            continue
        candidate = leg_candidate(
            leg, calendar, amount,
            other_side_matched=leg.transfer.id in matched,
        )
        if candidate is not None:
            candidates.append(candidate)
    candidates.sort(key=lambda row: row.row_id)
    return candidates, unpriceable


def _leg_settlement_candidates(
    account_id: int, calendar: "PayCalendar",
    period_ids: "Collection[int]",
) -> "list[CandidateRow]":
    """Return the paid transfer legs' covering movements on *account_id*.

    :func:`~._candidates._settlement_candidates`' LEG twin (leaf ``balance:X-bi-6-4c-1``):
    a side whose money moved on this account is offered as its covering
    movement, the leg's RECORD (``transfer_legs.recorded_transfer_legs``,
    ruling **R-BAL80**), through the loader that reaches a movement's
    transfer and side by its side link.  Every clause is the row arm's, read
    off the TRANSFER:

    * the MOVEMENT is on this account (a transfer's is on its own side's);
    * the transfer CONTRIBUTES and is live, and is filed in one of the
      OWNER's saved periods;
    * the movement is DATED -- a settled leg is its dated covering movement
      (ruling **R-BAL80**), and a side of a still-Projected transfer is on
      the plan (:func:`_leg_candidates`), so one side is offered once.  An
      un-dated record under a Paid or Received transfer -- a state the
      database refuses -- is offered by neither arm (under a Cancelled
      one the contributing clause already excludes it);
      :func:`~._valuation.leg_settlement_candidate` carries why, and re-asks
      the day in Python for :func:`~._valuation.repriced`'s sake.

    No leg payment is ever unpriceable: its figure is the one its transfer
    stores (``cash_ledger.movement_cash_leg`` reads it off the transfer),
    which no amount model can refuse.

    Args:
        account_id: The cash account the statement is for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
        period_ids: The owner's saved pay-period ids.

    Returns:
        One :class:`~._subjects.CandidateRow` per offerable movement,
        UNORDERED (:func:`~._candidates.candidates_for` sorts it with the row payments).
    """
    legs = transfer_legs.recorded_transfer_legs(
        TransactionEntry.account_id == account_id,
        Transfer.user_id == calendar.user_id,
        balance_contributing_clause(Transfer),
        Transfer.pay_period_id.in_(period_ids),
        TransactionEntry.settled_on.isnot(None),
    )
    matched = matched_elsewhere(account_id, (leg.transfer.id for leg in legs))
    candidates = []
    for leg in legs:
        candidate = leg_settlement_candidate(
            leg, calendar, account_id,
            other_side_matched=leg.transfer.id in matched,
        )
        if candidate is not None:
            candidates.append(candidate)
    return candidates
