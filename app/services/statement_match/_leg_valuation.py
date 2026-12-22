"""What a still-planned transfer LEG is WORTH on the screen of the account it is on.

The fourth subject of :class:`~._subjects.RowKind` (leaf
``balance:X-bi-6-4c-1``, rulings **R-BAL87**, **R-BAL106**, **R-BAL158**,
**R-BAL159**): one side of a TRANSFER whose money has not moved, offered as
the transfer itself -- keyed by the transfer's id on the screen's account --
where the matcher offered the transfer's SHADOW row until this leaf.  Its own
module because :mod:`._valuation` crossed the 1,000-line bound when this
subject joined it (ruling **balance:R-IR**: the session that breaks a module
splits it, by SUBJECT); the seam is the KIND.  What a leg is called
(:func:`leg_candidate_label`), the one
construction the offer set and the re-price share (:func:`leg_candidate`) and
the re-price's LEG arm (:func:`repriced_leg`), and the one loader both
read their legs through (:func:`offered_legs`), live here.  Which side is a LEG
is the loader's (``transfer_legs.offerable_transfer_legs``: its transfer
Projected, whose sides hold no dated record by the status-band rule); a
side whose money has moved is its dated record, a SETTLEMENT (ruling
**R-BAL80**).  A PAID leg is a
SETTLEMENT -- a payment, whose parent is a leg rather than a row -- so its
constructor stays with the other SETTLEMENT's in :mod:`._valuation`, and that
module imports this one, never the reverse.

**No function here reaches a transfer through its shadow row**: a leg arrives
as a ``transfer_legs.TransferLeg`` from ``transfer_legs``' loaders, and its
figure is asked of its transfer (:func:`~._settle_price.settle_prices`, the
one price a row and a leg are offered at since **ruling#1983**; the
leg's own ``leg_price`` until then, and through the leg's shadow until plan
step ``balance:X-bi-6-4d-2``).

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import or_

from app.extensions import db
from app.models.statement_match import StatementMatchMember
from app.models.transaction_entry import TransactionEntry
from app.services import cash_ledger, transfer_legs
from app.services.account_category import is_liability_account
from app.services.transfer_legs import TransferLeg, cell_key

from ._settle_price import settle_prices
from ._subjects import CandidateRow, RowKind

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import PayCalendar


def offered_legs(
    account_id: int,
    owner_id: int,
    period_ids: Iterable[int],
    *,
    transfer_ids: Iterable[int] | None = None,
) -> list[TransferLeg]:
    """Return the still-planned legs on *account_id* a statement could settle, loaded to offer.

    The LEG arm's ONE loader, for the offer set
    (``_transfer_sides._leg_candidates``) and the re-price (:func:`repriced_leg`),
    so the two cannot load differently: ``transfer_legs.offerable_transfer_legs``
    with what a candidate reads beside its price (the endpoints the label
    composes from and the status ride the transfer row itself,
    ``lazy="joined"``), and each side's record, which :func:`leg_candidate`
    reads for the leg's day: every leg's loaded in ONE statement
    (``transfer_legs.preload_side_records``, **ruling#2136**), where the
    re-price read its leg's by a query of its own until then.  What
    :func:`~._settle_price.settle_prices` reads is the settle composition's to
    load (``transaction_service.settle_amounts_by_key_or_none``, step#4093,
    ruling#4121), so no pricing option is applied here; this loader
    applied ``amount_relationships.transfer_pricing_load_options`` until that
    step.

    Args:
        account_id: The cash account the statement is for.
        owner_id: The owner whose transfers may be offered.
        period_ids: The pay-period ids an offer may be filed in.
        transfer_ids: The re-price's narrowing to the transfer a row names;
            ``None`` (the offer set) means every transfer in scope.

    Returns:
        One leg per offerable transfer, unordered, its sides' records loaded.
    """
    legs = transfer_legs.offerable_transfer_legs(
        account_id, owner_id, period_ids, options=(), transfer_ids=transfer_ids,
    )
    transfer_legs.preload_side_records(leg.transfer for leg in legs)
    return legs


def leg_candidate_label(leg: TransferLeg) -> str:
    """Return what to call a transfer *leg* on the review screen.

    The leg's own label -- "Transfer to <account>" on the from side, "Transfer
    from <account>" on the to side, composed from the endpoints' CURRENT
    names (``transfer_legs.leg_label``, ruling **R-BAL87**) -- with the side
    named: two accounts hold a leg each, so a reviewer reading a checking
    statement has to be told they are being offered one side of a transfer.
    Until leaf ``balance:X-bi-6-4c-1`` the name was the SHADOW's stored
    ``name``, written by the same composition when the transfer was made; a
    renamed account now re-labels the leg (the display change leaf
    ``X-bi-6-1`` made on the grid).

    Args:
        leg: The leg being offered, or whose payment is.

    Returns:
        Its display label.
    """
    return f"{leg.name} (transfer leg)"


def matched_elsewhere(
    account_id: int, transfer_ids: Iterable[int],
) -> frozenset[int]:
    """Return which of *transfer_ids* have their side on ANOTHER account matched to a bank line.

    What :attr:`~._subjects.CandidateRow.other_side_matched` says, for many
    transfers in one statement, so an offer set of many legs asks once
    rather than once a leg (a side's ``match_member`` loads lazily).  A
    side is matched when an act names its payment record, which the side
    holds while the act stands (the member's key is ``NO ACTION``), dated
    or kept un-dated by a revert to Projected.  The member's account is its
    record's (``fk_statement_match_members_entry_account``), so a record on
    an account other than *account_id* is the other side's.

    Args:
        account_id: The screen's account, the one the transfers' offered
            sides are on.
        transfer_ids: The transfers to ask about.

    Returns:
        The ids among *transfer_ids* whose other side a bank line is matched
        to; empty, with no query, when none is asked about.
    """
    asked = frozenset(transfer_ids)
    if not asked:
        return frozenset()
    rows = (
        db.session.query(
            TransactionEntry.expense_transfer_id,
            TransactionEntry.income_transfer_id,
        )
        .join(
            StatementMatchMember,
            StatementMatchMember.transaction_entry_id == TransactionEntry.id,
        )
        .filter(
            TransactionEntry.account_id != account_id,
            or_(
                TransactionEntry.expense_transfer_id.in_(asked),
                TransactionEntry.income_transfer_id.in_(asked),
            ),
        )
        .all()
    )
    # A side's record names its transfer in exactly one of the two columns
    # (``ck_transaction_entries`` ``num_nonnulls(...) = 1``).
    return frozenset(
        expense if expense is not None else income
        for expense, income in rows
    )


def leg_candidate(
    leg: TransferLeg, calendar: "PayCalendar", amount: Decimal,
    *, other_side_matched: bool,
) -> "CandidateRow | None":
    """Return one still-planned transfer LEG as the candidate value every consumer shares.

    :func:`~._valuation.transaction_candidate`'s LEG twin (leaf ``balance:X-bi-6-4c-1``),
    and one constructor for the offer set and the re-price for that
    function's reason.  **The TRANSFER is the subject, keyed by its id on the
    screen's account** (rulings **R-BAL87**, **R-BAL159**): the figure is
    what settling the transfer books on this account (*amount*, from
    :func:`~._settle_price.settle_prices`), the window is the transfer's
    paycheck, the door is
    the transfer's (``transfer_id``, read by
    :func:`~._moving._apply_day`), and the REVISION is the transfer's
    counter -- the row a leg's period, status and figure are edited on.
    Until this leaf the candidate was the transfer's SHADOW row on this
    account, a TRANSACTION keyed by the shadow's id and revised by the
    shadow's counter; the shadow was written by the same doors in the same
    edits, so every figure, day and window read the same.

    A leg states its own figure in the sense this package asks
    (``states_own_figure``): it is neither an envelope worth its purchases
    nor a payback worth another row's spend, so the bank is taken to show it
    alone (:attr:`~._subjects.CandidateRow.not_shown_alone`).  Whether the
    bank's figure may be WRITTEN to it is a different question, answered by
    whether the other account's statement has shown the transfer's other
    side (*other_side_matched*): until it has, the bank's figure is written
    to the transfer (ruling#5258,
    :attr:`~._subjects.CandidateRow.figure_is_correctable`).

    Args:
        leg: The still-planned leg (its transfer Projected --
            ``transfer_legs.offerable_transfer_legs``).
        calendar: The pass's :class:`~app.services.pay_calendar.PayCalendar`.
        amount: Its signed cash effect, already resolved by
            :func:`~._settle_price.settle_prices`,
            taken for :func:`~._valuation.transaction_candidate`'s reason.
        other_side_matched: Whether a bank line on the other account is
            matched to the transfer's other side
            (:func:`matched_elsewhere`).  **Keyword-only and with no
            default**: ``False`` lets the bank's figure be written to the
            transfer, so a caller that forgot to ask would let one statement
            overwrite what another already showed.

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
        label=leg_candidate_label(leg),
        cash_amount=amount,
        settled_on=leg.settled_on,
        is_settled=leg.status.is_settled,
        states_own_figure=True,
        transfer_id=leg.transfer.id,
        # The endpoint that is not this leg's: the money arrived here from
        # the source, or left here for the destination.
        other_account_id=(
            leg.transfer.from_account_id if leg.is_income
            else leg.transfer.to_account_id
        ),
        other_side_matched=other_side_matched,
        # The destination and its type ride the transfer row (both
        # ``lazy="joined"``), so this reads no row the loader did not.
        into_a_liability=is_liability_account(leg.transfer.to_account),
        category_id=leg.transfer.category_id,
        period=period,
        version_id=leg.transfer.version_id,
        settle_day_basis=None,
    )


def repriced_leg(
    row: CandidateRow, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis", account_id: int,
) -> "CandidateRow | None":
    """Return :func:`~._valuation.repriced`'s LEG arm: the still-planned leg as it stands now.

    Re-read through the offer set's OWN loader narrowed to the one transfer
    (``transfer_legs.offerable_transfer_legs``, the owner and the saved
    periods the calendar carries), so a transfer that has settled, been
    deleted, moved to another pay period outside the calendar or had this
    account moved off either endpoint since the screen offered it answers
    ``None`` and the act naming it is refused as stale -- the scope asked
    again rather than a subset of it restated here.
    """
    legs = offered_legs(
        account_id, calendar.user_id, calendar.saved_by_id().keys(),
        transfer_ids=(row.row_id,),
    )
    if not legs:
        return None
    (leg,) = legs
    amount = settle_prices(legs, basis)[cell_key(leg)]
    if amount is None:
        return None
    return leg_candidate(
        leg, calendar, amount,
        other_side_matched=bool(matched_elsewhere(account_id, (leg.transfer.id,))),
    )
