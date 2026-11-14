"""Balance-at-T seam -- a card's statements still to fall due, as values.

Plan step ``credit_card:CC-6``, tasks plan#2681, plan#4119 and plan#4185
(rulings plan#4116, plan#4117, plan#4118, plan#4159 and plan#4195).  What
:meth:`~._card_payment.CardPayments.statements_to_fall_due` and
:meth:`~._card_payment.CardPayments.choices_toward` answer, each figure the
card payment rule's (:mod:`._card_payment`); stated here, beside nothing that
prices, so the module that prices stays one concern.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all
money is :class:`~decimal.Decimal`.
"""

import enum
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.enums import CardPaymentModeEnum
from app.utils.money import ZERO


class StatementShortfall(enum.Enum):
    """How short a statement is paid by its due date, as the plan stands.

    Rulings plan#4116 and plan#4118: the card's page warns of the one, and notes
    the other more softly.
    """

    #: Some of its minimum is still to pay: a late payment, a fee and interest.
    BELOW_THE_MINIMUM = "below_the_minimum"
    #: Its minimum is met and some of its balance is still to pay: interest.
    PAID_IN_PART = "paid_in_part"


#: The amounts a statement short of its balance offers to pay, in the order
#: ruling plan#4117 names them: the minimum, the statement balance, everything on
#: the card.
_CHOICE_ORDER = (
    CardPaymentModeEnum.MINIMUM_PAYMENT,
    CardPaymentModeEnum.STATEMENT_BALANCE,
    CardPaymentModeEnum.CARD_BALANCE,
)

_ZERO_MONEY = Decimal("0.00")


def shortfall_of(
    still_to_pay: "dict[CardPaymentModeEnum, Decimal]",
) -> "StatementShortfall | None":
    """Return how short a statement is paid, from what is still to pay of it.

    The one spelling of rulings plan#4116 and plan#4118's line, for
    :attr:`StatementToFallDue.shortfall` and for the producer, which offers
    choices only for a statement paid short.

    Args:
        still_to_pay: What is left of it by its due date as the plan stands,
            by amount (:attr:`StatementToFallDue.still_to_pay`).

    Returns:
        Below the minimum while some of the minimum is left, paid in part
        while some of the statement is, else ``None``.
    """
    if still_to_pay[CardPaymentModeEnum.MINIMUM_PAYMENT] > ZERO:
        return StatementShortfall.BELOW_THE_MINIMUM
    if still_to_pay[CardPaymentModeEnum.STATEMENT_BALANCE] > ZERO:
        return StatementShortfall.PAID_IN_PART
    return None


@dataclass(frozen=True)
class TrueUpDrop:
    """What true-ups lowered the card by, together, with no payment recorded.

    Ruling plan#4159: a true-up corrects the balance, so the statement's
    minimum stands until a payment is recorded, and the warning says how much
    the balance went down, asking that the payment be recorded if it was one.
    Ruling plan#4178: every true-up since the statement's balance was taken is
    added up, and a drop is named only when together they lowered the card, by
    the total, as of the latest.  Each figure is a true-up's correction
    (:attr:`~._assertions.CashAnchorCorrection.delta`): what the owner stated
    over what the records, and the card's rows dated by then, already held.  So
    a payment recorded, or one planned at the owner's own figure and dated by
    the true-up, is inside it and lowers nothing.  A worked-out payment row is
    not: the fold keeps a priced row outside its true-up (:mod:`._card_payment`),
    so money the bank took for one still unmarked is named until the row is
    marked.

    Attributes:
        on: The day of the latest true-up added up.
        by: How much less the card owed for them together, positive.
    """

    on: date
    by: Decimal


@dataclass(frozen=True)
class StatementToFallDue:
    """One of a card's statements still to fall due, against the plan.

    Attributes:
        closes: Its close date: the first day not in its cycle.
        due_on: The due date it is asked for, on or after the pass's day: its
            own, but under a change of terms that cuts a cycle, a later due
            date of an earlier statement whose balance it holds, so one
            statement can be listed under two dates (the module docstring of
            :mod:`._card_payment`).
        balance: What it holds, owed at the end of the day before
            :attr:`closes`, money dated by then counted as held; negative for
            a card in credit.
        minimum: Its minimum payment, worked out from :attr:`balance` by the
            terms in force at its close, as the minimum amount reads it.
        paid_by_due_date: What the plan pays toward it by :attr:`due_on`:
            every transfer or credit into the card dated after its balance was
            taken and by :attr:`due_on`, the rule's X for a payment dated
            :attr:`due_on` (the module docstring of :mod:`._card_payment`).
        still_to_pay: What is left to pay of it by :attr:`due_on` as the plan
            stands, by amount: the figure each mode prices a payment dated
            :attr:`due_on` at, never negative.  One key per member.  Not what
            planning a payment toward it takes, which counts what the card's
            own payment then drops by: :class:`StatementChoices`.
        lowered_by_true_ups: What the true-ups dated after its balance was
            taken, and by the last day the rule reads one for a payment dated
            :attr:`due_on`, lowered what the card owes by, added up
            (:class:`TrueUpDrop`); ``None`` when there is none, or together
            they did not lower it.  It can be set on a statement with no
            :attr:`shortfall`, an unmarked worked-out row having paid it, so a
            reader shows it only beside one.
    """

    closes: date
    due_on: date
    balance: Decimal
    minimum: Decimal
    paid_by_due_date: Decimal
    still_to_pay: "dict[CardPaymentModeEnum, Decimal]"
    lowered_by_true_ups: "TrueUpDrop | None"

    @property
    def shortfall(self) -> "StatementShortfall | None":
        """How short the plan pays it, ``None`` when it pays it in full."""
        return shortfall_of(self.still_to_pay)


@dataclass(frozen=True)
class StatementChoices:
    """What the owner can plan toward a statement by its due date.

    Ruling plan#4195: each amount the card works out is offered at what a
    one-time payment dated the due date must be for that amount to be paid in
    full by then, counting what the card's own payment then drops by
    (:meth:`~._card_payment.CardPayments.choices_toward`).  Its own value
    rather than more fields of :class:`StatementToFallDue`, because it is a
    second question, asked only of a statement the page warns of and of the
    one the door plans toward, and each answer re-prices the card around a
    payment that is not in the plan.

    Attributes:
        offered: Each amount offered, with its figure, in
            :data:`_CHOICE_ORDER`, and only those with something left to pay:
            money that moves is never $0.00 (ruling plan#3854), so with the
            minimum met the minimum is no choice.  None for a statement the
            plan pays in full, though everything on the card can still be
            left to pay: a charge after its close is a later statement's.
            None either where :attr:`due_date_stated`.
        due_date_stated: Whether the card's balance is already stated for
            the due date itself, by a true-up dated that day (the pass's own
            day, as no true-up is dated later) or the books opening then.  A
            payment dated that day would be taken to be inside that figure
            (ruling plan#2963), so planning one pays none of the statement,
            and none can be planned toward it.
    """

    offered: "tuple[tuple[CardPaymentModeEnum, Decimal], ...]"
    due_date_stated: bool

    @property
    def figures(self) -> "dict[CardPaymentModeEnum, Decimal]":
        """Each amount's figure as a choice, ``0.00`` where it is none.

        One key per member: what the card's page draws and posts back, and
        what the door compares that with, so the two read one mapping.
        """
        offered = dict(self.offered)
        return {
            mode: offered.get(mode, _ZERO_MONEY) for mode in CardPaymentModeEnum
        }
