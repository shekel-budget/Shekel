"""
Shekel Budget App -- Transfer Service: WHICH TRANSFERS IS HE ASKED ABOUT AN OPENING BALANCE?

One rule, for every account but a loan (**ruling#7410**): **a transfer planned by the day the
account was opened.**  The balance he opened it with may have had that money already
(:mod:`._opening_question`).  One planned later is money he had not come to, so nobody is asked
and it counts on top of that balance.

**One planned later that had moved by then all the same is refused**, since on top it may count
twice.  Savings is opened on Oct 20 with $1,000.00, and $200.00 planned for Oct 24 is sent and
marked Paid that very day.  The day it is planned for is what is wrong, so the refusal says to
change it: dated Oct 20 he is asked, and savings reads $1,000.00 where the $1,000.00 had it and
$1,200.00 where it had not.

**A card's opening balance is asked about by this rule too**, and one typed for the card since
by the card's own (:class:`~._could_hold.CardReach`).

Flask-isolated, and it writes nothing.
"""

from datetime import date

from app.exceptions import ValidationError
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import liability_sign
from app.services.cash_ledger import account_opening_fact, books_hold
from app.services.money_writer import which_payment
from app.services.transfer_service._card_dates import dated_from
from app.utils.balance_predicates import settled_status_ids
from app.utils.dates import day_with_year_if_not_this


def asked_of_the_opening(planned_for: date, opened_on: date) -> bool:
    """Return whether an account opened on *opened_on* is asked about a transfer.

    Args:
        planned_for: The day the transfer is planned for.
        opened_on: The day of the balance the account was opened with.
    """
    return planned_for <= opened_on


def reject_one_planned_later(transfer: Transfer, account: Account, moved_on: date) -> None:
    """Refuse *transfer*'s money, moved by the day *account* opened and planned after it.

    Asked of a side nobody has answered about, before the books' own refusal
    (:func:`app.services.cash_ledger.reject_movement_before_books_open`), which says to date
    the money later: that counts it on top whatever the balance had.

    Args:
        transfer: The transfer, its dates as the act leaves them.
        account: One of its accounts.
        moved_on: The day the money moved.

    Raises:
        ValidationError: As above, saying which date to change.  Never of a loan, nor of an
            account whose opening names no balance to ask about.
    """
    opening = account_opening_fact(account.id)
    if (
        opening.balance_id is None
        or account.account_type.has_amortization
        or books_hold(opening.opened_on, moved_on)
        or asked_of_the_opening(dated_from(transfer), opening.opened_on)
    ):
        return
    opened_on = day_with_year_if_not_this(opening.opened_on)
    figure = liability_sign.shown_figure(account.account_type, opening.opening_equity)
    first = (
        "Undo it, change its date"
        if transfer.status_id in settled_status_ids() else "Change its date"
    )
    raise ValidationError(
        f"Not saved: {account.name} was opened with ${figure:,.2f} on {opened_on}, "
        "and this money had moved by then, but it is planned for "
        f"{day_with_year_if_not_this(dated_from(transfer))}. {first} to {opened_on} or "
        f"earlier, and you will be asked whether the ${figure:,.2f} already counts it. "
        f"{which_payment(transfer)}"
    )
