"""
Shekel Budget App -- Transfer Service: PAID PAYMENTS A BALANCE TYPED FOR AN EARLIER DAY MAY HAVE

He says a payment is not in the card's balance, presses Paid, and then types a balance for a day
before he pressed it.  The days cannot say whether that figure had the payment, so the balance's
save asks (**ruling#7331**, "Ask me").

**The example** (finding#6793, made up).  Checking holds $500.00, the card owes $800.00 on Jan 17
and its Jan 16 payment of $300.00 is not in that.  Paid is pressed on Jan 20, and then $500.00 is
typed for Jan 19.  Yes: the $500.00 has it, and the card owes $500.00.  Had the website still
shown $800.00 on Jan 19, $800.00 is typed and No is the answer: $500.00 again.

**Nothing is asked where the app knows** (``money_moved.CardDate``): a balance typed for the day
Paid was pressed or later has the payment, one it is linked to or that its own bank line puts it
in has it, and a day he typed for either account is when it moved.

Until he answers, the payment is in no balance typed for a day before he pressed Paid, so a figure
is never counted twice in silence.

Flask-isolated, and it writes nothing.
"""

from collections.abc import Sequence

from app.enums import SettledDayBasisEnum
from app.models.account import Account
from app.services.cash_ledger import CashAnchorFact, coverage_for
from app.services.money_moved import Share, reached_by_transfer
from app.services.settle_day import recorded_settle_day
from app.services.transfer_legs import TransferLeg, transfer_sides


def paid_since(
    card: Account, since: Sequence[CashAnchorFact], scenario_id: int,
) -> list[TransferLeg]:
    """Return the card's side of each paid payment a balance may already have had.

    Args:
        card: The card.
        since: The balance and every one after it, in their one order.
        scenario_id: The budget scenario the card's payments are in.

    Returns:
        The legs of those he said were not in a balance before this one, that nothing puts in
        this one or outside it.
    """
    coverage = coverage_for(card.id)
    answered = {fact.anchor_id for fact in since}
    later = {fact.anchor_id for fact in since[1:]}
    return [
        share.plan for share in reached_by_transfer([card.id], scenario_id)
        if share.side.after_balance_id is not None
        and share.side.after_balance_id not in answered
        and coverage.anchor_holding(share.side) in {None, *later}
        and not _a_day_was_given(share)
    ]


def _a_day_was_given(share: Share) -> bool:
    """Return whether the card's bank, or the owner, said which day *share* moved.

    A day checking's bank gives is when the money left checking, which says nothing of the
    card's website.  One he typed for it is the day he sent the payment (ruling#2889).

    Args:
        share: What a paid payment moved on the card.
    """
    paying = recorded_settle_day(transfer_sides(share.plan.transfer)[0].record)
    return share.side.bank_day.basis is not None or (
        paying is not None and paying.basis is SettledDayBasisEnum.ENTERED
    )
