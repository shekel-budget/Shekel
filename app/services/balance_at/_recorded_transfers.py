"""
Shekel Budget App -- the transfers recorded INTO one account, priced once.

What a saved paycheck holds of "a contribution into this account": the rows the
owner's annual limit and employer match count (ruling R-R, consequence (a)).
The cash fold carries them (:attr:`~._cash_fold.AssembledCashFold
.recorded_transfers_in`) beside its ESTIMATED transfers past the last saved
paycheck, because the fold is what a read pass keeps once per account: a page
that folds one account under many lever sets reads its transfers from the
database once (plan task plan#4844; /retirement re-read them at every plan
point its retire-later search tried).

No lever reaches this module.  Which of these transfers a typed contribution
stands in for is :func:`._asset_contributions._recorded_contributions`'
question, asked of what is loaded here.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.transfer import Transfer
from app.services.cash_ledger import AmountBasis, amounts_by_key
from app.services.loan_loaders import (
    projected_income_legs,
    settled_income_legs,
)
from app.services.row_valuation import settled_contribution
from app.services.transfer_legs import cell_key, parent_of


@dataclass(frozen=True)
class RecordedTransferIn:
    """One transfer recorded into the account, filed and valued.

    Attributes:
        payday: The payday of the paycheck the transfer is filed under, the key
            a projected paycheck's estimate files under too
            (task plan#3943).
        transfer: The transfer itself, for a reader asking what defined it.
        amount: What it is worth: the figure it settled at, or what the amount
            model prices it at while it is still projected.
        is_settled: Whether the cash has moved.
    """

    payday: date
    transfer: Transfer
    amount: Decimal
    is_settled: bool


def recorded_transfers_in(
    account_id: int, basis: AmountBasis,
) -> tuple[RecordedTransferIn, ...]:
    """Load and price every transfer recorded into *account_id*.

    The RECORDED half of ruling R-R's partition, loaded through the loan
    loaders' ONE settled/projected partition -- the app's one definition of "a
    contribution into this account" (a transfer INTO it, excluding soft-deleted
    and balance-excluded ones), which the YTD and limit accounting already
    read.  **Both halves are legs of their transfers since plan step
    balance:X-bi-6-4b**, divided by one test (ruling **R-BAL140**): a
    contribution that has SETTLED is read by
    :func:`~app.services.loan_loaders.settled_income_legs` and worth the figure
    its transfer stores (:func:`~app.services.row_valuation
    .settled_contribution` of its parent, ruling **plan#1983**); one still
    PROJECTED is read by :func:`~app.services.loan_loaders
    .projected_income_legs` and worth what the amount model prices the parent
    at (:func:`~app.services.cash_ledger.amounts_by_key`, the account's
    projected legs asked as ONE set: plan step plan#4093, ruling plan#4123).

    Unwindowed by pay period, deliberately: the limit is a CALENDAR-YEAR
    recurrence, so a windowed feed would under-count the year a projection
    starts in.  It is windowed by account and scenario, which is the whole
    domain.

    **Neither half adds a load to its producer's.**  A settled leg is worth a
    column of the parent the producer loads and is dated by the record its one
    join attaches.  A projected leg's parent is priced through its definition,
    and the amount model's door loads what that reads before it prices (ruling
    plan#4121).  The payday each files under is its parent's period, which both
    producers load to sort on.

    Args:
        account_id: The account receiving the transfers.
        basis: The read pass's :class:`~app.services.cash_ledger.AmountBasis`,
            carrying the owner and the scenario the rows live in.

    Returns:
        One :class:`RecordedTransferIn` per transfer, the settled ones first;
        empty for an account with none.

    Raises:
        AmountUnresolvable: When a definition states no price for a projected
            transfer.
    """
    settled = [
        RecordedTransferIn(
            payday=leg.pay_period.start_date,
            transfer=leg.transfer,
            amount=settled_contribution(parent_of(leg)),
            is_settled=True,
        )
        for leg in settled_income_legs(account_id, basis.scenario_id)
    ]
    projected = projected_income_legs(account_id, basis.scenario_id)
    planned = amounts_by_key(projected, basis)
    return (*settled, *(
        RecordedTransferIn(
            payday=leg.pay_period.start_date,
            transfer=leg.transfer,
            amount=planned[cell_key(leg)],
            is_settled=False,
        )
        for leg in projected
    ))
