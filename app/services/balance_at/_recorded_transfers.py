"""
Shekel Budget App -- the transfers recorded INTO one account, priced once.

What a saved paycheck holds of "a contribution into this account": the rows the
owner's annual limit and employer match count (ruling R-R, consequence (a)).
The cash fold carries them (:attr:`~._cash_fold.AssembledCashFold
.recorded_transfers_in`) beside its ESTIMATED transfers past the last saved
paycheck, because the fold is what a read pass keeps once per account: a page
that folds one account under many lever sets reads its transfers from the
database once (task#4844; /retirement re-read them at every plan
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
from typing import TYPE_CHECKING

from app.models.transfer_template import TransferTemplate
from app.services.cash_ledger import planned_deltas
from app.services.loan_loaders import settled_payments

from ._unpaid import unpaid

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class RecordedTransferIn:
    """One transfer recorded into the account, filed and valued.

    Attributes:
        payday: The payday of the paycheck the transfer is filed under, the key
            a projected paycheck's estimate files under too
            (task#3943).
        definition: What it is one of, or ``None`` for a transfer that has none.
        amount: What it is worth: the figure it settled at, or what the amount
            model prices it at while it is still projected.
        is_settled: Whether the cash has moved.
    """

    payday: date
    definition: TransferTemplate | None
    amount: Decimal
    is_settled: bool


def recorded_transfers_in(
    account_id: int, ctx: "BalanceContext",
) -> tuple[RecordedTransferIn, ...]:
    """Load and price every transfer recorded into *account_id*.

    The RECORDED half of ruling R-R's partition: a contribution that has SETTLED
    is read by :func:`~app.services.loan_loaders.settled_payments` and worth the
    money that arrived, ``$0.00`` for one closed at nothing; one still unpaid is
    the read pass's own item (:func:`~._unpaid.Unpaid.transfers_into`), worth what the
    account's plan says it brings in
    (:func:`~app.services.cash_ledger.planned_deltas`, all of them asked as ONE
    set: step#4093, ruling#4123).

    Unwindowed by pay period, deliberately: the limit is a CALENDAR-YEAR
    recurrence, so a windowed feed would under-count the year a projection
    starts in.  It is windowed by account and scenario, which is the whole
    domain.

    Args:
        account_id: The account receiving the transfers.
        ctx: The read pass, whose owner and scenario the transfers are in.

    Returns:
        One :class:`RecordedTransferIn` per transfer, the settled ones first;
        empty for an account with none.

    Raises:
        AmountUnresolvable: When a definition states no price for a projected
            transfer.
    """
    settled = [
        RecordedTransferIn(
            payday=payment.leg.pay_period.start_date,
            definition=payment.leg.transfer.template,
            amount=payment.amount,
            is_settled=True,
        )
        for payment in settled_payments(account_id, ctx.scenario_id)
    ]
    unpaid_in = planned_deltas(unpaid(ctx).transfers_into(account_id), ctx.amounts())
    return (*settled, *(
        RecordedTransferIn(
            payday=side.item.paychecks.planned_for.start_date,
            definition=side.item.definition,
            amount=amount,
            is_settled=False,
        )
        for side, amount in unpaid_in.items()
    ))
