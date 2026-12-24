"""
Shekel Budget App -- Transfer Service: IS A PAYOFF ALREADY IN THE BALANCE HE TYPED?

A balance typed for a card holds every payment dated on or before it
(ruling#2963), and a payoff sent at the figure the card worked out from that balance
came after it (ruling#4906).  A payoff sent at ANOTHER amount is neither: the
app cannot tell which happened first, so it asks (**ruling#5127**, developer
2026-12-21):

    "Is this payment already in the $800.00 you typed for Jan 17?"

**What either guess cost** (measured at 1acc8d187).  Checking $1,000.00, the card owes
$800.00, the Jan 16 payoff asks $800.00 and $300.00 is sent.  By hand the card is left
owing $500.00, Jan 30 asks $500.00 and checking ends at $200.00.  Balance first, read as
already in it: the card owed $800.00, Jan 30 asked $800.00 and checking read -$100.00.
Payment first ($500.00 typed), read as not in it: Jan 30 asked $200.00 and checking read
$500.00.

**It is asked in two places, of a person typing the amount**: the payment's popup and
the paying account's "Has your bank taken these yet?" list.  Each door says so by
handing the answer in, ``None`` where the person gave none, and an unanswered one is
refused.  A door that hands in nothing -- a bank line, a press of Paid -- asks nothing,
and the dates place the payment as they always did.

**The card's own list says it of any payment already marked paid**
(**ruling#5128**): one its last balance holds is drawn ticked, and unticked it is "not in
it", whatever kind of payment it is (:func:`_paid_by`).

**The answer is the stored key's** (:attr:`~app.models.transfer.Transfer.after_balance_id`,
task#5093): "not in it" names that balance, and every reader, the plan before the
payment is marked included, already reads it.  "Already in it" names none, so the
balance holds the payment by its date.  What the person said has this one home.  What the
page shows of a PAID payment does not: :func:`_its_day_is_by` compares the days itself, and can
part from the clearing rule until step#6237 (finding#6793).
Undoing the payment takes its records and figure away (step#6229) and leaves this key: it
says what a balance the owner typed held, which the undo does not change.

Flask-isolated; it writes one column and neither flushes nor commits.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.enums import SettledDayBasisEnum
from app.exceptions import PageOutOfDate
from app.models.transfer import Transfer
from app.services import liability_sign
from app.services.balance_at import card_books_open_on
from app.services.cash_ledger import (
    AmountRule,
    CashAnchorFact,
    cash_anchor_facts,
    transfer_amount_rule,
)
from app.services.payoff_row import is_payoff_row
from app.services.settle_day import is_evidence, recorded_settle_day
from app.services.transfer_legs import transfer_sides
from app.services.transfer_service._card_dates import named_balance
from app.services.transfer_service._side_days import PairDays
from app.services.transfer_service._status import days_by_date
from app.utils.balance_predicates import settled_status_ids
from app.utils.digit_strings import parse_row_id

_IN = "in"
_OUT = "out"
_JOIN = "-"


@dataclass(frozen=True)
class BalanceAnswer:
    """What a person said: the payment is, or is not, in one typed balance.

    It names the balance the page asked about, so an answer given about a balance that
    is no longer the card's last is refused rather than read as one about the new one.

    Attributes:
        balance_id: The ``budget.account_anchor_history`` row the page named.
        already_in: Whether that balance already includes the payment.
    """

    balance_id: int
    already_in: bool

    @property
    def posted(self) -> str:
        """Return the answer as a form posts it: ``in-12`` or ``out-12``.

        The one spelling, for the templates that draw it and :meth:`read`.
        """
        return f"{_IN if self.already_in else _OUT}{_JOIN}{self.balance_id}"

    @classmethod
    def read(cls, posted: str) -> "BalanceAnswer | None":
        """Return the answer *posted* spells, or ``None`` where it spells none.

        Args:
            posted: A form value.

        Returns:
            The :class:`BalanceAnswer`, or ``None``.
        """
        said, _, number = posted.partition(_JOIN)
        balance_id = parse_row_id(number)
        if said not in (_IN, _OUT) or balance_id is None:
            return None
        return cls(balance_id=balance_id, already_in=said == _IN)


@dataclass(frozen=True)
class BalanceQuestion:
    """The question for one payoff: which balance, and what the app now takes as true.

    Attributes:
        balance: The last balance typed for the card.
        already_in: Whether the app now counts the payment as in it; ``None`` where a
            payoff at the figure asked is still unpaid, which nobody has answered for.
        decides: Whether the answer counts for something as the payment stands: it is
            paid, or an amount is typed over it.  Until then it is asked only of a
            person typing another amount.
    """

    balance: CashAnchorFact
    already_in: bool | None
    decides: bool

    @property
    def owed(self) -> Decimal:
        """Return the balance as it was typed: what the card owes, positive.

        The one flip, :func:`app.services.liability_sign.owed`, which this spelled
        a second time until step#1035.
        """
        return liability_sign.owed(self.balance.anchor_balance)

    def answer(self, already_in: bool) -> BalanceAnswer:
        """Return the answer the page posts for one of the two choices.

        Args:
            already_in: Which choice.

        Returns:
            The :class:`BalanceAnswer`, naming :attr:`balance`.
        """
        return BalanceAnswer(self.balance.anchor_id, already_in)

    @property
    def unanswered(self) -> str:
        """Return what a save with another amount and no answer is told."""
        day = self.balance.observed_on.civil
        return (
            "Nothing was saved. When you type another amount for this payment, say "
            "whether it is already in the balance you typed for this card for "
            f"{day:%b} {day.day}."
        )


#: What an answer about a balance that is no longer the card's last is told.
_ANOTHER_BALANCE = (
    "Nothing was saved: this page was out of date. The balance it asked about is no "
    "longer the last one typed for this card."
)


def balance_question(transfer: Transfer) -> BalanceQuestion | None:
    """Return the question *transfer* raises, or ``None`` where the app need not ask.

    It is raised by a card's payoff row (:func:`~app.services.payoff_row.is_payoff_row`)
    whose card had a balance typed on or after the row's date.  Not by a payment on the
    statement's due date, which its due date places (ruling#2889), nor by one the
    app already knows to be after every balance: dated after the last one, or paid with
    a day after it.  Nor by one closed at ``$0.00``, which moved nothing.

    Args:
        transfer: The transfer, as stored.

    Returns:
        The :class:`BalanceQuestion`, or ``None``.
    """
    if not is_payoff_row(transfer):
        return None
    last = cash_anchor_facts(transfer.to_account_id)[-1]
    if transfer.due_date > last.observed_on.civil:
        return None
    settled = transfer.status_id in settled_status_ids()
    if settled and not _its_day_is_by(transfer, last):
        return None
    decides = settled or transfer_amount_rule(transfer) is AmountRule.OWN
    already_in = True if decides else None
    if transfer.after_balance_id == last.anchor_id:
        already_in = False
    return BalanceQuestion(balance=last, already_in=already_in, decides=decides)


def _its_day_is_by(transfer: Transfer, balance: CashAnchorFact) -> bool:
    """Return whether a paid payment's dates alone put it on or before *balance*'s day.

    Args:
        transfer: A settled transfer.
        balance: The card's last balance.

    Returns:
        ``False`` for a day after it, and for a ``$0.00`` close, which holds no record.
    """
    legs = transfer_sides(transfer)
    if all(leg.record is None for leg in legs):
        return False
    return days_by_date(legs).income.day <= balance.observed_on.civil


def balance_after_this_save(
    transfer: Transfer, updates: "dict[str, object]", stated: PairDays,
) -> int | None:
    """Return the ``after_balance_id`` *transfer* holds as this save's facts go down.

    Asked before the save's first write, so a refusal leaves the transfer untouched.
    An answer that CHANGES what the transfer says comes first; the popup posts the one it
    was drawn with on every save, which states nothing.  Then a day typed for the card in
    this save, which puts the payment inside a balance typed for a later day; and
    otherwise what the transfer says already.

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields.  ``balance_answer`` is present where the door asked
            the question (:func:`~._update.update_transfer`).
        stated: The days the save states, by side.

    Returns:
        The id to store, or ``None``.

    Raises:
        PageOutOfDate: As :func:`_answered`.
    """
    if "balance_answer" in updates:
        after_balance_id = _answered(transfer, updates["balance_answer"])
        if after_balance_id != transfer.after_balance_id:
            return after_balance_id
    if transfer.after_balance_id is not None and _typed_before(
        transfer, stated, named_balance(transfer),
    ):
        return None
    return transfer.after_balance_id


def record_balance_answer(transfer: Transfer, answer: BalanceAnswer) -> None:
    """Store what a person said of *transfer* before it settles in the same act.

    The reconcile list's half: its tick settles by the verb, which reads the stored key.

    Args:
        transfer: The transfer, still unpaid.
        answer: What the person said.

    Raises:
        PageOutOfDate: As :func:`_answered`.
    """
    transfer.after_balance_id = _answered(transfer, answer)


def _answered(transfer: Transfer, answer: BalanceAnswer | None) -> int | None:
    """Return the ``after_balance_id`` *answer* leaves *transfer* with.

    Args:
        transfer: The transfer, before any write.
        answer: What the person said, or ``None``.

    Returns:
        The balance's id for "not in it".  For "already in it" what the transfer said
        before, unless that was this balance: a payment not in Jan 17's balance and in
        Jan 24's still says the first.

    Raises:
        PageOutOfDate: The question stands and has no answer, or the answer is about a
            balance that is not the card's last, or that the payment is after by its
            dates.
    """
    question = balance_question(transfer)
    if answer is None:
        if question is not None and question.already_in is None:
            raise PageOutOfDate(question.unanswered)
        return transfer.after_balance_id
    asked = _paid_by(transfer) if question is None else question.balance
    if asked is None or asked.anchor_id != answer.balance_id:
        raise PageOutOfDate(_ANOTHER_BALANCE)
    if not answer.already_in:
        return answer.balance_id
    if transfer.after_balance_id == answer.balance_id:
        return None
    return transfer.after_balance_id


def _paid_by(transfer: Transfer) -> CashAnchorFact | None:
    """Return the card's last balance where *transfer* was paid by its day, or ``None``.

    What the card's own list may be answered about: any payment into it already marked
    paid that its dates alone put on or before that day.

    Args:
        transfer: The transfer, before any write.

    Returns:
        The balance, or ``None``: off a card, not paid, or paid after it.
    """
    if (
        card_books_open_on(transfer.to_account) is None
        or transfer.status_id not in settled_status_ids()
    ):
        return None
    last = cash_anchor_facts(transfer.to_account_id)[-1]
    return last if _its_day_is_by(transfer, last) else None


def _typed_before(
    transfer: Transfer, stated: PairDays, named: CashAnchorFact,
) -> bool:
    """Return whether a day typed in this save puts the payment before *named*'s day.

    A day typed for the card, or for the paying account while the card borrows its day.

    Args:
        transfer: The transfer.
        stated: The days the save states, by side.
        named: The balance the payment is known not to be in.

    Returns:
        ``True`` for a typed day before it.
    """
    typed = stated.income if stated.income is not None else stated.expense
    if (
        typed is None
        or typed.basis is not SettledDayBasisEnum.ENTERED
        or typed.day >= named.observed_on.civil
    ):
        return False
    return typed is stated.income or not _has_a_day_of_its_own(transfer)


def _has_a_day_of_its_own(transfer: Transfer) -> bool:
    """Return whether the card's own statement, or a person, gave the card's side its day.

    Args:
        transfer: The transfer.

    Returns:
        ``False`` where the card's side borrows its day or holds none.
    """
    record = transfer_sides(transfer)[1].record
    day = None if record is None else recorded_settle_day(record)
    return day is not None and is_evidence(day)


__all__ = [
    "BalanceAnswer",
    "BalanceQuestion",
    "balance_after_this_save",
    "balance_question",
    "record_balance_answer",
]
