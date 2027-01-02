"""What ending a match does to each thing it says something of, as values.

:mod:`._undo_plan` works these out, :mod:`._release` does what they say, and :mod:`._became`
reads what each thing is afterwards, for the question asked before an undo and for its receipt
(step#7253).  No query, no write and no rule here.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from types import MappingProxyType

from app.models.transaction import Transaction
from app.services.money_moved import Share, movement_figure_for
from app.services.transfer_legs import PlanItem


class Afterwards(Enum):
    """What becomes of one thing once the matches naming it, or that made it, have ended.

    Each value is the heading the owner reads it under (ruling#7558).
    """

    #: It was recorded before the match, and reads as he entered it.
    BACK = "Back to what you entered"
    #: Only the match said it was paid.
    UNPAID = "Unpaid again"
    #: The match made it, and nothing else shows it.
    REMOVED = "Removed"
    #: It is there and counts: another bank line shows it, or it is his now.
    STAYS = "Stays, and still counts"


class KeptBy(Enum):
    """What keeps a thing that stays (:attr:`Afterwards.STAYS`)."""

    #: Another bank line shows it, or shows a purchase in it.
    ANOTHER_LINE = "another line"
    #: The match made it and the owner has changed it.
    HIS_CHANGE = "his change"
    #: An envelope the match made, holding something no ending line shows.
    WHAT_IT_HOLDS = "what it holds"


class UndoneKind(Enum):
    """What a thing the ending matches name or made is, which says what its undo takes away."""

    #: A bill, a deposit or a transfer, with its payment; or an envelope.
    PLAN = "plan"
    #: A purchase in an envelope.
    PURCHASE = "purchase"
    #: Another of the bank's charges, which a match added to a bill already Paid (step#8039).
    ADDED_CHARGE = "added charge"


@dataclass(frozen=True)
class Reading:
    """What the pages say of one thing recorded: how much, and when.

    Attributes:
        amount: How much, as its own page shows it: a bill's or a purchase's positive, a
            refund's negative.
        day: The day a purchase was made; the day the bank took a payment.
        posted_on: The day the bank took a purchase, ``None`` while it has not, and for a
            payment, of which the pages say here the bank's day alone.
    """

    amount: Decimal
    day: date
    posted_on: date | None

    @classmethod
    def of(cls, share: Share) -> "Reading":
        """Return what the pages say of *share*, a purchase or a payment recorded.

        Args:
            share: What is recorded.
        """
        taken = None if share.side.bank_day is None else share.side.bank_day.civil
        return cls(
            amount=movement_figure_for(share.plan, share.amount),
            day=share.happened.day if share.is_purchase else taken,
            posted_on=taken if share.is_purchase else None,
        )


@dataclass(frozen=True)
class FreedLine:
    """One bank line waiting to be explained again.

    Attributes:
        posted_on: The day the bank posted it.
        amount: Its amount, positive into the account.
        description: What the bank calls it.
    """

    posted_on: date
    amount: Decimal
    description: str


@dataclass(frozen=True)
class Matched:
    """One thing as the pages show it while its match stands.

    Attributes:
        side_id: The record its match names (``money_moved.Side.id``).
        reading: What they say of it.
        shares_it: Whether its match names something else too, so the line's amount is not
            its own.
    """

    side_id: int
    reading: Reading
    shares_it: bool


@dataclass(frozen=True)
class UndoneItem:
    """One thing the ending matches name or made, and what becomes of it.

    Attributes:
        afterwards: What becomes of it.
        name: What it is called: a purchase's own name after its envelope's, or the bill's,
            deposit's, envelope's or transfer's.
        amount: What the matches' account records of it while they stand, positive into the
            account.  ``0.00`` for an envelope, whose purchases are things of their own.
        plan: What the money was for, which the undo acts on.
        kind: What it is.
        matched: How it is shown while its match stands, ``None`` for an envelope.
        kept_by: What keeps it, where it stays.
    """

    afterwards: Afterwards
    name: str
    amount: Decimal
    plan: PlanItem = field(compare=False, repr=False)
    kind: UndoneKind = UndoneKind.PLAN
    matched: Matched | None = field(default=None, compare=False)
    kept_by: KeptBy | None = field(default=None, compare=False)

    @property
    def purchase_id(self) -> int | None:
        """Return the purchase (``money_moved.Side.id``), ``None`` where it is another kind."""
        return self.matched.side_id if self.kind is UndoneKind.PURCHASE else None


@dataclass(frozen=True)
class UndoPlan:
    """What ending one set of matches does, worked out before anything is written.

    Attributes:
        items: Everything they name, then every envelope they made.  Empty where the undo is
            refused: it changes nothing.
        refusal: Why they may not end, or ``None``.
        lines: The bank lines they name, by the day each posted.
        handed_on: ``{a record of what a match made: the match that takes it over}``, for a
            thing another match still shows.
        his: The records a match made that stay as the owner's own (``money_moved.Side.id``).
        closing: The envelopes matches made that were closed on the day of a line now ending,
            which may take another day from what is left in them.
    """

    items: tuple[UndoneItem, ...] = ()
    refusal: str | None = None
    lines: tuple[FreedLine, ...] = field(default=(), compare=False)
    handed_on: Mapping[int, int] = MappingProxyType({})
    his: frozenset[int] = frozenset()
    closing: tuple[Transaction, ...] = field(default=(), compare=False, repr=False)

    def left(self, afterwards: Afterwards) -> tuple[UndoneItem, ...]:
        """Return the items that end up *afterwards*, in their order.

        Args:
            afterwards: Which of the four.
        """
        return tuple(item for item in self.items if item.afterwards is afterwards)

    @property
    def removed(self) -> tuple[UndoneItem, ...]:
        """Return what goes."""
        return self.left(Afterwards.REMOVED)

    @property
    def removed_cash(self) -> Decimal:
        """Return what the account stops recording as those go, positive into it."""
        return sum((item.amount for item in self.removed), Decimal("0.00"))

    @property
    def unpaid(self) -> tuple[UndoneItem, ...]:
        """Return what is waiting to be paid again."""
        return self.left(Afterwards.UNPAID)

    @property
    def stays(self) -> tuple[UndoneItem, ...]:
        """Return what is there and counts still, though a match recorded or made it."""
        return self.left(Afterwards.STAYS)
