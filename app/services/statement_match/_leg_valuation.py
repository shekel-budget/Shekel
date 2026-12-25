"""What a still-planned side of a transfer is WORTH on the screen of its account.

The fourth subject of :class:`~._subjects.RowKind` (rulings **R-BAL87**,
**R-BAL106**, **R-BAL158**, **R-BAL159**): one side of a TRANSFER whose money has
not moved, offered as the transfer itself and keyed by the transfer's id on the
screen's account.  Its own module because :mod:`._valuation` crossed the
1,000-line bound when this subject joined it (ruling **balance:R-IR**), and the
seam is the KIND: the loader both readers share (:func:`offered_legs`), the one
constructor (:func:`leg_candidate`) and the re-price's arm (:func:`repriced_leg`).

**Its own constructor and its own re-price, because the act differs**
(step#6233): matching a bank line to one pays the TRANSFER, which writes both of
its sides, where matching a planned bill pays the bill.  A side whose money has
moved is a record like any other, and :func:`~._valuation.recorded_rows` builds
it, from this module's candidate; so that module imports this one, never the
reverse.

A leg's figure is what settling its transfer would book here
(:func:`~._settle_price.settle_prices`, the one price a row and a leg are offered
at, **ruling#1983**).

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING

from app.services import cash_ledger, transfer_legs
from app.services.account_category import is_liability_account
from app.services.transfer_legs import TransferLeg, cell_key

from ._settle_price import settle_prices
from ._subjects import CandidateRow, RowKind

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import PayCalendar


def offered_legs(
    account_id: int, calendar: "PayCalendar", basis: "cash_ledger.AmountBasis",
    *, transfer_ids: Iterable[int] | None = None,
) -> list[TransferLeg]:
    """Return the still-planned legs on *account_id* a statement could settle.

    The one loader for the offers (:func:`~._transfer_sides.planned_sides`) and the
    re-price (:func:`repriced_leg`), so the two ask for the same transfers:
    ``transfer_legs.offerable_transfer_legs`` over every saved paycheck of the
    owner the calendar is, in the budget the pass is priced for.  What
    :func:`~._settle_price.settle_prices` reads is the settle composition's to
    load (step#4093, ruling#4121).

    Args:
        account_id: The cash account the statement is for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`, whose
            budget this is.
        transfer_ids: The re-price's narrowing to the transfer a row names;
            ``None`` (the offers) means every transfer in scope.

    Returns:
        One leg per offerable transfer, unordered.
    """
    return transfer_legs.offerable_transfer_legs(
        account_id, calendar.user_id, basis.scenario_id,
        calendar.saved_by_id().keys(), transfer_ids=transfer_ids,
    )


def leg_candidate(
    leg: TransferLeg, calendar: "PayCalendar", amount: Decimal,
) -> "CandidateRow | None":
    """Return one still-planned transfer LEG as the candidate value every consumer shares.

    :func:`~._valuation.transaction_candidate`'s LEG twin, and one constructor for
    the offers, the re-price and a side already paid.  **The TRANSFER is the
    subject, keyed by its id on the screen's account** (rulings **R-BAL87**,
    **R-BAL159**): the figure is what settling the transfer books on this account
    (*amount*), the window is the transfer's paycheck, the door is the
    transfer's (``transfer_id``, read by :func:`~._moving._apply_day`), and the
    REVISION is the transfer's counter -- the row a leg's period, status and
    figure are edited on.

    **It carries no day and no matched other side**: its transfer has not
    settled, so neither side has a record to date or to match, and the bank's
    figure may be written to the transfer (ruling#5258,
    :attr:`~._subjects.CandidateRow.figure_is_correctable`).  A paid side's are
    its record's (:func:`~._valuation.recorded_rows`).

    Its name is the leg's: "Transfer to" or "Transfer from" and the account
    at the other end, composed from the endpoints' CURRENT names
    (``transfer_legs.leg_label``, ruling **R-BAL87**), so a renamed account
    renames the leg.

    Args:
        leg: The side of the transfer on the screen's account.
        calendar: The pass's :class:`~app.services.pay_calendar.PayCalendar`.
        amount: Its signed cash effect, already resolved by
            :func:`~._settle_price.settle_prices`,
            taken for :func:`~._valuation.transaction_candidate`'s reason.

    Returns:
        Its :class:`~._subjects.CandidateRow`, or ``None`` when the leg is
        worth nothing or its transfer's pay period is not one this calendar
        carries -- neither is offerable, and neither is an error.
    """
    if not amount:
        return None
    period = calendar.period_by_id(leg.pay_period_id)
    if period is None:
        return None
    return CandidateRow(
        kind=RowKind.LEG,
        row_id=leg.transfer.id,
        name=leg.name,
        cash_amount=amount,
        bank_day=None,
        transfer_id=leg.transfer.id,
        # The endpoint that is not this leg's: the money arrived here from
        # the source, or left here for the destination.
        other_account_id=(
            leg.transfer.from_account_id if leg.is_income
            else leg.transfer.to_account_id
        ),
        # The destination and its type ride the transfer row (both
        # ``lazy="joined"``), so this reads no row the loader did not.
        into_a_liability=is_liability_account(leg.transfer.to_account),
        category_id=leg.transfer.category_id,
        period=period,
        version_id=leg.transfer.version_id,
    )


def repriced_leg(
    row: CandidateRow, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis", account_id: int,
) -> "CandidateRow | None":
    """Return :func:`~._valuation.repriced`'s LEG arm: the still-planned leg as it stands now.

    Re-read through the offer set's OWN loader narrowed to the one transfer
    (:func:`offered_legs`), so a transfer that has settled, been
    deleted, moved to another pay period outside the calendar or had this
    account moved off either endpoint since the screen offered it answers
    ``None`` and the act naming it is refused as stale -- the scope asked
    again rather than a subset of it restated here.
    """
    legs = offered_legs(
        account_id, calendar, basis, transfer_ids=(row.row_id,),
    )
    if not legs:
        return None
    (leg,) = legs
    amount = settle_prices(legs, basis)[cell_key(leg)]
    if amount is None:
        return None
    return leg_candidate(leg, calendar, amount)
