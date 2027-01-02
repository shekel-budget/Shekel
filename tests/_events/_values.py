"""What a test says about money that moved: plain values, in the event model's words.

The words are those of ``docs/design/event_model.md``: an *event* is one real thing that
happened (a purchase, a bill's payment, a transfer); a *side* is one account its money moved
through; a *share* is how much of it was for which plan.  Nothing here names a table or a
column.

**An event has two days.**  A purchase is made, and a bill paid, on one day, and the money
reaches the bank on another.  The day it happened is always known, as the two Decisions of
2027-01-01 on step#6537 say it is (:attr:`Event.happened_on`).  The day the bank took it is not:
a payment marked Paid is given one day until step#6238 parts the two, and that day is when he
paid.  Asking for the bank's raises :class:`WrongDay`, which names the other word: a check that
means the wrong day fails where it is written, and not in the step that stops Paid from writing
the bank's day (step#6238).
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum


class HowKnown(Enum):
    """How the day the bank took the money is known."""

    #: A bank line showed it.
    BANK = "bank"
    #: It was inside a balance the owner entered, so it moved on or before that day.  On a
    #: credit card the day is the item's own date, and not the balance's.
    BALANCE = "balance"
    #: The owner said so.
    OWNER = "owner"
    #: The app filled it in as the money went on a credit card: the item's own date, where a
    #: press or a tick named no day.  Nobody said he paid that day, on the card or once the
    #: payment is moved to another account (the Decisions on step#6537).
    FILLED_IN = "filled in"
    #: Nothing of the side's own says so: it is worked out from the transfer's other side,
    #: or from the day the transfer happened.
    WORKED_OUT = "worked out"


class Kind(Enum):
    """What sort of event it is."""

    PURCHASE = "purchase"
    PAYMENT = "payment"
    TRANSFER = "transfer"


class WrongDay(AssertionError):
    """A check asked for a day nobody gave that event.

    An ``AssertionError``, so the test FAILS on it: the check says something untrue about
    what is stored, which is a wrong assertion and not a broken fixture.
    """


@dataclass(frozen=True)
class BankDay:
    """The day the bank took or gave a side's money, and how that is known."""

    day: date
    known: HowKnown


@dataclass(frozen=True)
class NotHeld:
    """In place of a day nobody gave: what to ask instead."""

    why: str


@dataclass(frozen=True)
class Plan:
    """The plan a share is for: a row of the budget, or a transfer.

    Attributes:
        id: The row's id, or the transfer's.
        is_transfer: Which of the two *id* names.
    """

    id: int
    is_transfer: bool = False


@dataclass(frozen=True)
class Side:
    """One account an event's money moved through.

    Attributes:
        account_id: The account.
        in_balance_id: The balance the owner said the money was in, or ``None``.
        held_bank_day: What was given for :attr:`bank_day`.
        after_balance_id: The last balance the money was said not to be in yet, or not to be
            out of yet, or ``None``.  Only a transfer's side has one: a plan not paid yet can
            say it too, and that is the transfer's own.
    """

    account_id: int
    in_balance_id: int | None
    held_bank_day: BankDay | NotHeld | None
    after_balance_id: int | None = None

    @property
    def bank_day(self) -> BankDay | None:
        """The day the bank took the money, or ``None`` while it has not.

        Raises:
            WrongDay: The day stored is the day the payment happened.
        """
        if isinstance(self.held_bank_day, NotHeld):
            raise WrongDay(self.held_bank_day.why)
        return self.held_bank_day


@dataclass(frozen=True)
class Share:
    """How much of an event was for one plan.

    Attributes:
        plan: The plan.
        amount: How much, in the plan's direction: a refund is negative.
    """

    plan: Plan
    amount: Decimal


@dataclass(frozen=True)
class Record:
    """What the app keeps about an event beside the money: whose, by whom, and its handle.

    Attributes:
        ref: What the app's doors and pages name a purchase or a payment by, or ``None``
            for a transfer, which they name by the transfer itself.
        version: The counter a stale form is caught by, or ``None`` for a transfer, whose
            counter is the transfer's own.
        owner_id: Whose money moved.
        recorded_by_id: Who recorded it: the owner, or a companion.
    """

    ref: int | None
    version: int | None
    owner_id: int
    recorded_by_id: int


@dataclass(frozen=True)
class Event:
    """One real thing that happened to the owner's money.

    Attributes:
        record: What the app keeps about it beside the money.
        kind: What sort of event it is.
        description: What it is called, which for a transfer is what its plan is called.
        sides: One for a purchase or a payment.  For a transfer, the account the money left
            and then the one it reached.
        shares: The plans it was for, and how much was for each.
        happened_on: The day it happened.  A purchase's is the owner's own, or its bank line's
            where the bank had taken the money before then (the Decision on step#6463).  A
            payment's is the earlier of his own and the day its line says the money was spent,
            and a transfer's the same by the account it left; where neither says, the day its
            account has for it (the Decisions on step#6537).
    """

    record: Record
    kind: Kind
    description: str
    sides: tuple[Side, ...]
    shares: tuple[Share, ...]
    happened_on: date

    @property
    def ref(self) -> int | None:
        """What a door or a page names it by: :attr:`Record.ref`."""
        return self.record.ref

    @property
    def side(self) -> Side:
        """The one side of a purchase or a payment."""
        assert len(self.sides) == 1, (
            f"a {self.kind.value} with {len(self.sides)} sides has no one side: "
            "ask side_on(event, account)"
        )
        return self.sides[0]

    @property
    def counted_on(self) -> date | None:
        """The day the account of a purchase or a payment counts the money from, if it has yet.

        The bank's day, or the one day the owner gave a payment.
        """
        held = self.side.held_bank_day
        if isinstance(held, NotHeld):
            return self.happened_on
        return None if held is None else held.day

    @property
    def amount(self) -> Decimal:
        """How much moved: every share of it together."""
        return sum((share.amount for share in self.shares), Decimal("0.00"))


@dataclass(frozen=True)
class Match:
    """The owner's word, or an import's, that bank lines and events are the same money.

    Attributes:
        account_id: The account whose lines they are.
        line_ids: The bank lines.
        event_refs: The purchases and payments, by :attr:`Event.ref`.
        transfer_ids: The transfers whose side on the account it is.
        filed_at_import: Whether an import made the match with no press.
    """

    account_id: int
    line_ids: frozenset[int]
    event_refs: frozenset[int]
    transfer_ids: frozenset[int]
    filed_at_import: bool


@dataclass(frozen=True)
class Made:
    """The app's record of one thing a match brought into being, which undoing it takes back.

    A match can create the purchase it names, the envelope that holds it, a deposit's own
    row, a row for a difference, or a transfer.

    Attributes:
        line_ids: The bank lines of the match that has the record.
        account_id: The account whose lines they are.
        owner_id: Whose it is.
        what: What it made: the plan, a row or a transfer, or a purchase by its
            :attr:`Event.ref`.
        by_hand_at: When a person first changed anything the match made, or ``None``.
    """

    line_ids: frozenset[int]
    account_id: int
    owner_id: int
    what: Plan | int
    by_hand_at: datetime | None
