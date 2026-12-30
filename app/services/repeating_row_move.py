"""
Shekel Budget App -- the date a repeating row on a card is left with by a move

**ruling#2991**: a repeating bill or a standing transfer on a card, and the card's
worked-out payment on its due dates since ruling#4823, keeps its date by the rule a
one-time row does, ``one_off.day_kept_by_a_move``, the one statement of it.  A card's
payoff row never moves (``transfer_service._payoff_move``).
This assembles what that function reads for such a row, and says what day one that
follows its paycheck takes, for the three doors that move one: the popover
(``routes/transactions/_field_updates``), the transfer door (``transfer_service._placed``)
and Carry Forward (``carry_forward_service._context``).

**It always answers a day, which a one-time row need not have**, and a door writes it as
the row's date and never as ``occurs_on``.  A one-time row answers the day it was given (R-BAL25);
a repeating row answers the occurrence its rule named, so the repeat writes no second
row for it, and no occurrence index can refuse the day.

Apart from :mod:`app.services.card_today` because it needs ``one_off``, which imports
the recurrence engine, and the engine needs ``card_today``.
"""

from datetime import date

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.card_today import card_today_of_repeating_row
from app.services.one_off import RowToMove, day_kept_by_a_move
from app.services.pay_calendar import DerivedPeriod
from app.services.rule_day import rule_day_of_row
from app.utils.due_days import day_on_a_card


def repeating_date_after_move(
    row: Transaction | Transfer,
    typed: date | None,
    target: DerivedPeriod,
    *,
    account: Account | None = None,
) -> date | None:
    """Return the day repeating *row* is due once moved to *target*, or ``None``.

    **One that follows its paycheck takes the day its rule gives it**, where that day falls
    inside the paycheck it is moving to, which only its own paycheck's does
    (**ruling#3038**); any other paycheck gives it its first day.  Neither is earlier than
    today, once that paycheck has begun (ruling#2965).  So a move there and back leaves a
    row as it was, while that day is still ahead; once it has passed the row takes today,
    as any row does.  A $100 bill due on the 5th, its price going to $120 from Feb 1, sits
    in Jan 30's paycheck dated Feb 5.  Moved on Jan 22 to Feb 13's paycheck and back on Jan
    25, it reads Feb 5 and $120, where the first day would read Jan 30 and $100.

    Args:
        row: The row, before any write.
        typed: The day typed in the same save (:attr:`~.one_off.RowToMove.typed`).
        target: The paycheck it moves to.
        account: For a transfer, the account the save leaves it paying into
            (:func:`~app.services.card_today.card_today_of_repeating_row`).

    Returns:
        Its due date after the move; ``None`` when the move leaves its date alone
        (:func:`~app.services.card_today.card_today_of_repeating_row`).
    """
    card_today = card_today_of_repeating_row(
        row, account=account, payday=target.start_date,
    )
    if card_today is None:
        return None
    kept = day_kept_by_a_move(RowToMove(
        typed=typed,
        given=row.stated_due_date,
        shown=row.due_date,
        card_today=card_today,
        is_extra_payment=isinstance(row, Transfer),
        was_envelope=isinstance(row, Transaction) and row.tracks_purchases,
    ))
    if kept is not None:
        return kept
    rule_day = None if row.occurs_on is None else rule_day_of_row(row, target)
    first_day = (
        rule_day
        if rule_day is not None and target.start_date <= rule_day <= target.end_date
        else target.start_date
    )
    return day_on_a_card(first_day, card_today)
