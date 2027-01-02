"""
Shekel Budget App -- Transfer Service: IS A PAYMENT ALREADY IN THE BALANCE HE TYPED?

A card's typed balance is the figure its website showed, which drops as soon as he pays
(ruling#6700).  Whether a payment planned by then, or for the paycheck after it
(:mod:`._could_hold`), is in it is a fact only he has, so the app asks, and never guesses,
of a payment whose amount the card does not work out (**ruling#5127**, **ruling#6503**,
**ruling#6516** and **ruling#7164**):

    "Is this payment already in the $800.00 you typed for Jan 17?"

**A payment at the figure the card works out is asked about only while the card's balances
are lower than its records explain** (:func:`~._open_drop.drop_asked_of`, step#7183,
**ruling#7208**), since it could then be one he sent and never marked Paid.  $850.00 owed
by the records, all $600.00 of an earlier balance sent early and $250.00 typed: Paid on that
payment asks whether it is already in the $250.00, and a Yes says how much he sent, since
the payment now asks for the $250.00 the balance left it.  Otherwise its figure has come from
that balance, so it is on top of it (ruling#4906), and one made each payday stays so once it
is marked paid.  One that repeats on the statement's due date does not: its date then places
it (step#6756).

**What either guess cost** (measured at 1acc8d187).  Checking $1,000.00, the card owes
$800.00, the Jan 16 payoff asks $800.00 and $300.00 is sent.  By hand the card is left
owing $500.00, Jan 30 asks $500.00 and checking ends at $200.00.  Balance first, read as
already in it: the card owed $800.00, Jan 30 asked $800.00 and checking read -$100.00.
Payment first ($500.00 typed), read as not in it: Jan 30 asked $200.00 and checking read
$500.00.

**An unpaid payment is in no typed balance**, so Yes marks it Paid, on both accounts, on
the day he says it was sent (**ruling#6698**, :func:`~._balance_answer.mark_as_sent`).  No
leaves it unpaid, still to leave the paying account.  Each door that hears a person says so
by handing the answer in, ``None`` where the person gave none:

* the balance's own save, which asks about every unpaid payment it could hold
  (:mod:`._typed_balance`);
* the payment's popup, where the question stands open until it is answered;
* a press of Paid on one that must ask and nobody has been asked about, which is refused
  (:class:`AskedBeforePaid`) and opens the popup;
* the paying account's "Has your bank taken these yet?" list, beside the tick;
* the card's own list, whose tick is itself a Yes, and whose payments already marked paid
  are each drawn ticked, unticked being a No (**ruling#5128**).

A bank line matched to a payment asks beside it, on the Reconcile page (**ruling#6760**,
:mod:`._matched_line`), unless its day has already answered.

**Each answer is stored where it was given** (step#6768).  No names the balance on the
transfer (:attr:`~app.models.transfer.Transfer.after_balance_id`, task#5093), and every
reader already reads it.  Yes links the card's side of the payment to the balance
(:func:`~._balance_answer.record_answer`), and leaves an earlier balance's No.  Until
step#6768 most doors stored no Yes, and the bank's line, posted after the balance, took the
payment off a second time.  A Yes only left standing as the page was drawn is not his word,
and is not stored.
**The card's own line erases neither.**  It overrules a No by saying the payment was sent
before the balance's day, for as long as it is matched, and the clearing rule reads the two
together (:meth:`~app.services.cash_ledger.StatementCoverage.anchor_holding`).

**A paid payment is asked about while the balance could have it**, and while one does have
it whatever its days say (:func:`_could_be_in`), so an answer given before the bank's line
was matched can still be changed.  Undoing the payment
takes its records and figure away (step#6229) and leaves this key: it says what a balance
the owner typed held, which the undo does not change.

What is done with an answer is :mod:`._balance_answer`'s.  Flask-isolated, and it writes
nothing.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import ClassVar, Self

from app.exceptions import PageOutOfDate
from app.models.transfer import Transfer
from app.services import liability_sign
from app.services.account_projection import is_revolving
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    CashAnchorFact,
    cash_anchor_facts,
    coverage_for,
)
from app.services.money_moved import Side, payment_of
from app.services.transfer_legs import transfer_sides
from app.services.transfer_service._could_hold import (
    CardReach,
    can_be_told_of,
    filled_in_day,
    has_an_amount_of_its_own,
    records_reach,
)
from app.services.transfer_service._open_drop import DropAsked, drop_asked_of
from app.services.transfer_service._status import days_by_date
from app.utils.balance_predicates import settled_status_ids
from app.utils.digit_strings import parse_row_id

_IN = "in"
_OUT = "out"
_JOIN = "-"

#: How an answer spells the amount its page filled in.
_FILLED_IN = re.compile(r"[0-9]+\.[0-9]{2}")


def spelled(already_in: bool, about: str) -> str:
    """Return an answer as a form posts it: ``in-12`` or ``out-12``.

    The one spelling, which :func:`read_spelled` reads back.

    Args:
        already_in: Whether the balance includes the payment.
        about: What the answer is about, which tells an answer to an older page: the
            balance's id where one payment is asked about, and the payment as it was
            shown where one balance is.
    """
    return f"{_IN if already_in else _OUT}{_JOIN}{about}"


def read_spelled(posted: str) -> "tuple[bool, str] | None":
    """Return ``(already in, about)`` as :func:`spelled` wrote it, or ``None``.

    Args:
        posted: A form value.
    """
    said, _, about = posted.partition(_JOIN)
    if said not in (_IN, _OUT) or not about:
        return None
    return said == _IN, about


@dataclass(frozen=True)
class AnswerAsShown:
    """An answer about something the page showed, told by how it was shown.

    What a balance being typed had is asked before that balance has an id to name.  With what
    was shown changed since, the answer is about something else.

    Attributes:
        shown: What it is about, as the page showed it.
        already_in: Whether the balance already had the money.
    """

    shown: str
    already_in: bool

    #: How each kind spells what it shows.
    _SPELLING: ClassVar[re.Pattern[str]]

    @property
    def posted(self) -> str:
        """Return the answer as a form posts it (:func:`spelled`)."""
        return spelled(self.already_in, self.shown)

    @classmethod
    def read(cls, posted: str) -> Self | None:
        """Return the answer *posted* spells, or ``None`` where it spells none.

        Args:
            posted: A form value.
        """
        said = read_spelled(posted)
        if said is None or cls._SPELLING.fullmatch(said[1]) is None:
            return None
        return cls(shown=said[1], already_in=said[0])


#: What a Paid is told of a card's typed balance nobody has said has the payment.
_ASKED_OF_THE_CARD = (
    "Not marked Paid yet. Say whether this payment is already in the balance "
    "you typed for the card."
)


@dataclass(frozen=True)
class BalanceAnswer:
    """What a person said: the payment is, or is not, in one typed balance.

    It names the balance the page asked about, so an answer given about a balance that
    is no longer the card's last is refused rather than read as one about the new one.
    Where the card's balances are lower than its records it says too how much a Yes was
    filled in with: $350.00 is not the question $600.00 is, once more purchases are ticked.

    Attributes:
        balance_id: The ``budget.account_anchor_history`` row the page named.
        already_in: Whether that balance already includes the payment.
        filled_in: What the page filled in as sent (:attr:`~._open_drop.DropAsked.sent`), or
            ``None`` where it asked for no amount.
        sent_on: The day an unpaid payment was sent, which a Yes marks it Paid on.
            ``None`` for a No, for a payment already paid, and on a list, whose
            statement dates the tick.
        paying: What a Yes says of the last balance typed for the paying account
            (**ruling#6763**, :mod:`._paying_balance`), which holds the payment where it
            was already out of it; ``None`` where the page did not ask.
        amount: What a Yes says was sent, of a payment the card works out; ``None`` where
            the page did not ask or its box was blank.
    """

    balance_id: int
    already_in: bool
    filled_in: Decimal | None = None
    sent_on: date | None = None
    paying: "BalanceAnswer | None" = None
    amount: Decimal | None = None

    @property
    def posted(self) -> str:
        """Return the answer as a form posts it (:func:`spelled`).

        The day and the amount are boxes of their own.
        """
        about = str(self.balance_id)
        if self.filled_in is not None:
            about = f"{about}{_JOIN}{self.filled_in:.2f}"
        return spelled(self.already_in, about)

    @classmethod
    def read(cls, posted: str) -> "BalanceAnswer | None":
        """Return the answer *posted* spells, or ``None`` where it spells none.

        Args:
            posted: A form value.

        Returns:
            The :class:`BalanceAnswer`, or ``None``.
        """
        said = read_spelled(posted)
        if said is None:
            return None
        already_in, about = said
        balance, asks_amount, filled_in = about.partition(_JOIN)
        balance_id = parse_row_id(balance)
        if balance_id is None or (asks_amount and _FILLED_IN.fullmatch(filled_in) is None):
            return None
        return cls(
            balance_id=balance_id, already_in=already_in,
            filled_in=Decimal(filled_in) if asks_amount else None,
        )


@dataclass(frozen=True)
class BalanceQuestion:
    """The question for one payment: which balance, and what is known so far.

    Attributes:
        balance: The last balance typed for the card.
        already_in: The answer the page is drawn with.  A paid payment's is what the
            card counts now.  An unpaid one's is ``False`` where he said No, and ``None``
            where nobody has been asked: it is never drawn as Yes, since an unpaid
            payment is in no balance.
        decides: Whether the answer counts for something as the payment stands: it is
            paid, its amount is not one the card works out, or :attr:`drop` could be it.
            Until then it is asked only of a person typing another amount.
        sent_on: The day a Yes is filled in with for an unpaid payment
            (:func:`filled_in_day`); ``None`` for a paid one, which has its days.
        drop: What the card's balances are lower by, where this payment could be why
            (:func:`~._open_drop.drop_asked_of`): a Yes then says how much was sent.
    """

    balance: CashAnchorFact
    already_in: bool | None
    decides: bool
    sent_on: date | None
    drop: DropAsked | None = None

    @property
    def owed(self) -> Decimal:
        """Return the balance as it was typed: what the card owes, positive.

        The one flip, :func:`app.services.liability_sign.owed`, which this spelled
        a second time until step#1035.
        """
        return liability_sign.owed(self.balance.anchor_balance)

    @property
    def stated(self) -> liability_sign.WordedBalance:
        """Return the balance as the card's own page states it: "$250.00 owed"."""
        return liability_sign.worded_owed(self.owed)

    @property
    def by_the_bank(self) -> liability_sign.WordedBalance | None:
        """Return the same by the bank's file where :attr:`drop` is measured from that."""
        if self.drop is None or self.drop.by_the_bank is None:
            return None
        return liability_sign.worded_owed(liability_sign.owed(self.drop.by_the_bank))

    @property
    def holds_paid(self) -> bool:
        """Return whether Paid waits for an answer nobody has given."""
        return self.decides and self.already_in is None

    def answer(self, already_in: bool) -> BalanceAnswer:
        """Return the answer the page posts for one of the two choices.

        Args:
            already_in: Which choice.

        Returns:
            The :class:`BalanceAnswer`, naming :attr:`balance`.
        """
        return BalanceAnswer(
            self.balance.anchor_id, already_in,
            filled_in=None if self.drop is None else self.drop.sent,
        )

    def is_answered_by(self, answer: BalanceAnswer) -> bool:
        """Return whether *answer* is about this question and none an older page asked."""
        asked = self.answer(answer.already_in)
        return (
            answer.balance_id == asked.balance_id
            and answer.filled_in == asked.filled_in
        )

    @property
    def unanswered(self) -> str:
        """Return what a save that needs the answer and has none is told."""
        return (
            "Nothing was saved. Say whether this payment is already in the balance "
            f"you typed for this card for {said_as(self.balance.observed_on.civil)}."
        )


class AnswerRefused(PageOutOfDate):
    """A save was refused for what its answer lacks, or says that cannot be so.

    The popup is drawn again on the question with :attr:`facts` above it, which say
    what to do, and nothing was saved.
    """


class AskedBeforePaid(AnswerRefused):
    """Paid was pressed on a payment nobody has been asked about (**ruling#6698**).

    A door with no popup of its own opens it on the question.
    """

    def __init__(self, facts: str = _ASKED_OF_THE_CARD) -> None:
        """Say what is to be answered.

        Args:
            facts: The sentence; the card's where none is given.
        """
        super().__init__(facts)


def said_as(day: date) -> str:
    """Return *day* as the question names one: ``Jan 17``."""
    return f"{day:%b} {day.day}"


def balance_question(
    transfer: Transfer, ctx: BalanceContext,
) -> BalanceQuestion | None:
    """Return the question *transfer* raises, or ``None`` where the app need not ask.

    It is raised by any payment into a card that the card's last typed balance could
    hold: an unpaid one planned as near to it as :class:`~._could_hold.CardReach` says, and a
    paid one its days put there.  Not by one the
    app knows to be after every balance, nor by one closed at ``$0.00``, which moved
    nothing, nor by one cancelled.  The balance the card was opened with is asked about like
    any other (step#7251), but for an old one its opening does not name
    (:func:`~._could_hold.can_be_told_of`).

    Args:
        transfer: The transfer, as stored.
        ctx: A read pass of its owner's, opened since the last write.

    Returns:
        The :class:`BalanceQuestion`, or ``None``.
    """
    last = balance_asked_about(transfer)
    if last is None:
        return None
    if transfer.status_id in settled_status_ids():
        if not _could_be_in(transfer, last):
            return None
        return BalanceQuestion(
            balance=last, already_in=a_balance_has(on_the_card(transfer)),
            decides=True, sent_on=None,
        )
    reach = CardReach.of(transfer.to_account_id, ctx.calendar())
    if not reach.holds_unpaid(last, transfer):
        return None
    drop = drop_asked_of(transfer, last, ctx)
    return BalanceQuestion(
        balance=last,
        already_in=False if transfer.after_balance_id == last.anchor_id else None,
        decides=drop is not None or has_an_amount_of_its_own(transfer),
        sent_on=filled_in_day(transfer, last, ctx.calendar()),
        drop=drop,
    )


def balance_asked_about(transfer: Transfer) -> CashAnchorFact | None:
    """Return the last balance typed for *transfer*'s card, where one can be asked about.

    Args:
        transfer: The transfer.

    Returns:
        The balance; ``None`` where the transfer pays no card, or where no answer about it
        could be recorded (:func:`~._could_hold.can_be_told_of`).
    """
    if not is_revolving(transfer.to_account):
        return None
    last = cash_anchor_facts(transfer.to_account_id)[-1]
    return last if can_be_told_of(transfer.to_account, last) else None


def _could_be_in(transfer: Transfer, balance: CashAnchorFact) -> bool:
    """Return whether the card's last balance could have a paid payment in it.

    By its dates, whatever he said of it, or by the day the card's own line says it was
    sent: $200.00 sent on the day $800.00 was typed for, and posted the day after.  Or
    because a balance does have it, on his word, where the line says it was sent later.  Or
    because he said it does not, of one typed for the day the card was opened: no date of
    the payment's own by then is kept, so its dates put it after once he has.

    Args:
        transfer: A settled transfer.
        balance: The card's last balance.

    Returns:
        ``False`` for one after it, and for a ``$0.00`` close, which holds no record.
    """
    legs = transfer_sides(transfer)
    side = on_the_card(transfer)
    if side is None:
        return False
    first_day = min(days_by_date(legs).arriving.civil, side.in_balances_from)
    return (
        first_day <= balance.observed_on.civil
        or a_balance_has(side)
        or (
            legs[1].after_balance_id == balance.anchor_id
            and not records_reach(transfer.to_account, balance.observed_on.civil)
        )
    )


def on_the_card(transfer: Transfer) -> Side | None:
    """Return the card's side of *transfer*'s payment, ``None`` where it holds no record."""
    payment = payment_of(transfer_sides(transfer)[1])
    return None if payment is None else payment.side


def a_balance_has(side: Side) -> bool:
    """Return whether a balance typed for *side*'s account already has its money.

    The clearing rule's own answer, so what a page asks is what the balance counts.

    Args:
        side: A side the bank was seen to take.
    """
    return coverage_for(side.account_id).anchor_holding(side) is not None
