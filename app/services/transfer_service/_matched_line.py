"""
Shekel Budget App -- Transfer Service: WHAT A BANK LINE LEAVES HIM TO SAY

Matching a line of a bank's statement to an unpaid payment into a card marks the payment
Paid on the line's day.  Whether the balance typed for the card already had it is still a
fact only he has, so a match asks as the popup does (**ruling#6760**):

    "Is this payment already in the $800.00 you typed for Jan 17?"

**The example** (made up).  Checking holds $1,000.00 and the card owes $800.00, typed
Jan 17.  A $200.00 payment dated Jan 17 is added and matched to checking's line of Jan 20.
Sent after the $800.00 was read, the card owes 800 - 200 = $600.00, and once it is paid off
checking holds 1,000 - 200 - 600 = $200.00.  Sent before, the card owes $800.00 and checking
ends at $0.00.  *Before this was asked, both read as sent before.*

**The line's day answers some of it.**  A card's website drops as soon as he pays
(ruling#6700), so money a bank had moved before the balance's day was off the card by then:
nothing is asked.  A line of the card's own also says the day he sent it, and that day is
the one asked of (step#6768): sent before the balance's day it is in the balance, after it
is not, and on it the hour is not known, however late the line posted.

**Under a Yes, checking's balance** (ruling#6763).  Checking's own line of another day than
that balance's has settled it: before, the bank had taken the money by then, and after, it
had not.  One of the same day does not say the hour, so it is asked.  The card's own line
says nothing of checking's bank, so it is asked as the popup asks it.

**A payment the card works out is asked about too while the card's balances are lower than
its records explain** (step#7183), since it could then be one he sent before they were typed.
The popup asks how much he sent; here the line says it.

:meth:`LineAsks.refusal` is the one rule of what an answer must say: the match refuses by it,
and the page reads it to know which card still needs one.

Flask-isolated; it neither flushes nor commits.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from app.exceptions import ValidationError
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.stated_figure import StatedFigure
from app.services.transfer_service._balance_answer import (
    days_a_statement_shows,
    record_answer,
    record_balance_answer,
)
from app.services.transfer_service._balance_question import (
    BalanceAnswer,
    BalanceQuestion,
    balance_question,
    said_as,
)
from app.services.transfer_service._paying_balance import (
    PayingQuestion,
    paying_question,
    record_paying_answer,
)
from app.services.transfer_service._side_days import SideDay
from app.services.transfer_service._update import settle_transfer

#: How each refusal ends.  A match is one of several a press may record, and the others
#: are recorded, so it speaks for itself alone.
_NOTHING_CHANGED = "Nothing was changed."


@dataclass(frozen=True)
class LineAsks:
    """What matching one bank line to one unpaid payment into a card leaves him to say.

    Attributes:
        transfer: The payment.
        about: The question about the card's balance, answered by nobody yet.
        paying: What a Yes goes on to ask of the paying account's balance, or ``None``
            where none was typed or the line has settled it.  Where the line leaves that
            account's opening to ask about as well, which stands beside this, only under a No
            to it (:meth:`asks_payer`).
    """

    transfer: Transfer
    about: BalanceQuestion
    paying: PayingQuestion | None

    def is_asked(self, *, writes_another_amount: bool) -> bool:
        """Return whether the match waits for the answer.

        Args:
            writes_another_amount: Whether the match gives the payment the bank's amount
                in place of its own.

        Returns:
            ``False`` for a payment at the amount the card works out, which came after the
            balance that amount was worked out from (ruling#4906), unless the card's
            balances are lower than its records explain.
        """
        return self.about.decides or writes_another_amount

    def asks_payer(self, openings: "Iterable[BalanceAnswer]") -> bool:
        """Return whether a Yes goes on to ask :attr:`paying` once *openings* are said.

        Args:
            openings: What the page said of the balances the accounts were opened with.
        """
        return self.paying is not None and self.paying.is_left_by(openings, None)

    def refusal(
        self, said: BalanceAnswer | None, openings: "Iterable[BalanceAnswer]" = (),
    ) -> ValidationError | None:
        """Return why *said* does not answer this, or ``None`` where it does.

        A plain refusal, never :class:`~app.exceptions.PageOutOfDate`, which adds that the
        page is to be reloaded: the card comes back open on the question as it now stands.

        Args:
            said: What the page posted, or ``None`` for nothing.
            openings: What it posted of the balances the accounts were opened with.
        """
        card = self.transfer.to_account.name
        read_on = self.about.balance.observed_on.civil
        if said is None:
            return ValidationError(
                f"Say whether your payment to {card} is already in the balance you typed "
                f"for it for {said_as(read_on)}. {_NOTHING_CHANGED}"
            )
        if said.balance_id != self.about.balance.anchor_id:
            return _typed_since(card)
        if not said.already_in or not self.asks_payer(openings):
            return None
        payer = self.paying.account_name
        if said.paying is None:
            return ValidationError(
                f"Say whether your payment to {card} was already out of the balance you "
                f"typed for {payer} for {said_as(self.paying.balance.observed_on.civil)}. "
                f"{_NOTHING_CHANGED}"
            )
        return _typed_since(payer) if self.paying.heard(said.paying) is None else None


def _typed_since(account_name: str) -> ValidationError:
    """Return the refusal of an answer about a balance that is no longer the last typed.

    Args:
        account_name: The account it was typed for.
    """
    return ValidationError(
        f"This page was out of date: another balance has been typed for {account_name} "
        f"since it was drawn. {_NOTHING_CHANGED}"
    )


def line_asks(
    transfer: Transfer, ctx: BalanceContext, line: SideDay,
) -> LineAsks | None:
    """Return what matching *line* to *transfer* leaves him to say of the card, or ``None``.

    Args:
        transfer: The payment, as stored.
        ctx: A read pass of its owner's, opened since the last write.
        line: The account whose statement shows the money, and the line's days.

    Returns:
        The :class:`LineAsks`.  ``None`` where the payment raises no question, somebody has
        answered it, or the line's day does.
    """
    about = balance_question(transfer, ctx)
    if about is None or about.already_in is not None:
        return None
    read_on, day = about.balance.observed_on.civil, line.day.day
    on_the_card = line.account_id == transfer.to_account_id
    if on_the_card and line.day.made_on is not None:
        day = line.day.made_on
    if day < read_on or (on_the_card and day > read_on):
        return None
    paying = paying_question(transfer)
    if paying is not None and not (
        paying.asks_of(day) if on_the_card
        else day == paying.balance.observed_on.civil
    ):
        paying = None
    if paying is not None and paying.after is not None and not paying.after.waits:
        # He has said No to it already, so this is the only one of the two left.
        paying = replace(paying, after=None)
    return LineAsks(transfer=transfer, about=about, paying=paying)


def settle_as_said(
    asks: LineAsks, said: BalanceAnswer, line: SideDay,
    *, submitted: StatedFigure | None,
    opening_answers: tuple[BalanceAnswer, ...] = (),
) -> None:
    """Mark a payment Paid by the bank line matched to it, as he answered.

    A No about the card is stored first, since the settle dates the card's side by it; a
    Yes, and the answer about the paying account, last, on the records the settle writes.

    Args:
        asks: What the line left him to say.
        said: His answer, which :meth:`LineAsks.refusal` has nothing against.
        line: The account whose statement shows the money, and the line's day.
        submitted: The bank's amount where the match writes it, else ``None``.
        opening_answers: What he said of the balances its accounts were opened with.

    Raises:
        ValidationError: As :func:`~._update.settle_transfer`.
    """
    transfer = asks.transfer
    # The page filled no amount in, so what the card's balances were lower by as it was drawn
    # is no part of his answer: a match made in the same press can have changed it.
    said = replace(said, filled_in=asks.about.answer(said.already_in).filled_in)
    record_balance_answer(transfer, asks.about, said)
    settle_transfer(
        transfer.id, transfer.user_id, submitted=submitted,
        side_days=days_a_statement_shows(transfer, line, asks.about, said),
        opening_answers=opening_answers,
    )
    record_answer(transfer, said)
    record_paying_answer(
        transfer, said.paying if asks.asks_payer(opening_answers) else None,
    )
