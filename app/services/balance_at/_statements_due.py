"""Balance-at-T seam -- a card's statements still to fall due, as values.

Plan step ``credit_card:CC-6``, task#2681, task#4119, task#4185 and
task#4189 (ruling#4116, ruling#4117, ruling#4118, ruling#4159 and ruling#4195).
What :meth:`~._card_payment.CardPayments.statements_to_fall_due` and
:meth:`~._card_payment.CardPayments.choices_toward` answer, and a card
payment's payments to come (:mod:`._card_payment_doors`), each figure the card
payment rule's (:mod:`._card_payment`); stated here, beside nothing that
prices, so the module that prices stays one concern.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all
money is :class:`~decimal.Decimal`.
"""

import enum
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.enums import CardPaymentModeEnum
from app.services.liability_sign import owed
from app.utils.money import ZERO

from ._assertions import CashAnchorCorrection


class StatementShortfall(enum.Enum):
    """How short a statement is paid by its due date, as the plan stands.

    ruling#4116 and ruling#4118: the card's page warns of the one, and notes
    the other more softly.
    """

    #: Some of its minimum is still to pay: a late payment, a fee and interest.
    BELOW_THE_MINIMUM = "below_the_minimum"
    #: Its minimum is met and some of its balance is still to pay: interest.
    PAID_IN_PART = "paid_in_part"


#: The amounts a statement short of its balance offers to pay, in the order
#: ruling#4117 names them: the minimum, the statement balance, everything on
#: the card.
_CHOICE_ORDER = (
    CardPaymentModeEnum.MINIMUM_PAYMENT,
    CardPaymentModeEnum.STATEMENT_BALANCE,
    CardPaymentModeEnum.CARD_BALANCE,
)

_ONE_DAY = timedelta(days=1)
_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class NextCardPayment:
    """A card's payment to come: the day it is dated, and what it pays that day.

    The next one, asked of one payment definition (the Recurring page's Next
    and Amount, :func:`~._card_payment_doors.next_card_payment`) or of every
    payment into the card after a statement's due date, saved or estimated
    (that statement's warning, :attr:`PaidWith.next_payment`); and each of a
    definition's from the pass's day, split at the end of a day
    (:class:`PaymentsThrough`).

    Attributes:
        dated_on: The day the payments asked of are dated.  For the next one,
            the first on or after the day asked from: the pass's day for a
            definition, the day after the due date for a statement.
        amount: What those dated that day pay together.
    """

    dated_on: date
    amount: Decimal


@dataclass(frozen=True)
class PaymentsThrough:
    """A card payment's payments from the pass's day, split at the end of a day.

    What :func:`~._card_payment_doors.card_payments_through` answers, for the
    card's page (ruling#5787 and ruling#5817): what the card owes at the end
    of a day is already net of each payment its running total has taken in by
    then, and the first it takes in after is the one that pays that figure.
    The split is by the day the card takes a payment in, never the day it is
    dated.  A payment dated the pass's day lands the day after (ruling R-G):
    read on a paycheck's last day, the end of today is not net of it, so it
    pays that figure.  And a row typed over and dated by a true-up is inside
    the true-up's balance from its own day (ruling#2963).  So of two rows dated
    the pass's day, read on a paycheck's last, one can be off the figure and
    the other pay it: that day is then on both sides, each at its own rows'
    money.

    Attributes:
        held: What the card holds by the end of the day of the payments dated
            from the pass's day on, ascending (one per day,
            :class:`NextCardPayment`).
        after: The first it takes in after that day; ``None`` when the plan
            holds no row it takes in later.
    """

    held: "tuple[NextCardPayment, ...]"
    after: "NextCardPayment | None"


def moved_by_true_ups(
    corrections: "Sequence[CashAnchorCorrection]", after: date, through: date,
) -> Decimal:
    """Return what the true-ups dated after *after*, by *through*, moved what is owed by.

    Added up (ruling#4178), so a typo a later one fixes moves nothing.  A
    correction's delta is in the held sign, so this is the one sign flip of
    their sum.

    Args:
        corrections: The card's true-ups' corrections, the fold's own
            (:attr:`~._card_payment.CardPayments.corrections`).
        after: The day before the first that counts.
        through: The last day that counts.

    Returns:
        Positive when together they raised what the card owes, negative when
        they lowered it, zero with none.
    """
    return owed(sum(
        (
            correction.delta for correction in corrections
            if after < correction.observed_on.civil <= through
        ),
        ZERO,
    ))


@dataclass(frozen=True)
class TrueUpDrop:
    """What true-ups lowered the card by, together, with no payment recorded.

    ruling#4159: a true-up corrects the balance, so the statement's
    minimum stands until a payment is recorded, and the warning says how much
    the balance went down, asking that the payment be recorded if it was one.
    ruling#4178: every true-up since the statement's balance was taken is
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

    @classmethod
    def between(
        cls, corrections: "Sequence[CashAnchorCorrection]",
        valued_on: date, lands_on: date,
    ) -> "TrueUpDrop | None":
        """Return what the true-ups the payment rule reads after *valued_on* lowered the card by.

        ruling#4159 and ruling#4178 (:mod:`._card_payment`'s docstring).  The
        window is the rule's own: after the statement's balance was taken, and
        by the day before the asked payment lands, the last day the rule reads
        a true-up for it.  The corrections in it are added up, so a typo a
        later true-up fixes, or a charge that posts after one, lowers nothing
        (:func:`moved_by_true_ups`).

        Args:
            corrections: The card's true-ups' corrections, the fold's own
                (:attr:`~._card_payment.CardPayments.corrections`).
            valued_on: The day the statement's balance is taken at.
            lands_on: The day a payment asked of its due date lands (ruling
                R-G).

        Returns:
            The drop, dated the latest true-up in the window; ``None`` when
            there is none, or together they did not lower the card.
        """
        through = lands_on - _ONE_DAY
        moved = moved_by_true_ups(corrections, valued_on, through)
        if moved >= ZERO:
            return None
        return cls(
            on=max(
                correction.observed_on.civil for correction in corrections
                if correction.observed_on.civil <= through
            ),
            by=-moved,
        )


@dataclass(frozen=True)
class PaidWith:
    """What the plan pays a statement with: the money by its due date, and after.

    task#4189: the card's page names the payments by the due date apart
    from the money in that is no payment (L4), and the payment after the due
    date that pays the statement late (L3, task#4119's spec: "the payment that
    pays it falls after the due date").

    Attributes:
        payments: The transfers into the card dated after its balance was
            taken and by its due date; once that has passed, those that
            arrived then (:attr:`~._card_credits._Credit.arrived_on`), as
            :attr:`next_payment` reads them too, and a worked-out one nobody
            has marked for what is known to have gone by then
            (:mod:`._card_rows_known`).
        credits: The other money into the card in that window, a refund or a
            redemption, which lowers what is owed, and so the statement
            balance's and the card's figures, but is no payment toward the
            minimum (ruling#4258).
        next_payment: The first payment into the card dated after its due
            date, saved or estimated (ruling#4546 and ruling#4556): the
            day, and what the transfers into the card dated that day pay
            together, each at the figure the card's balance takes in, a
            refund being no payment and a $0.00 row none either
            (ruling#3854).  Past the last saved paycheck it is read only as far
            as the card payment's first day there and the money that payment
            counts (:meth:`~._card_estimate.CardEstimate.payments_after`).
            ``None`` with none.
    """

    payments: Decimal
    credits: Decimal
    next_payment: "NextCardPayment | None"

    @property
    def credits_named(self) -> "Decimal | None":
        """The credits, for a reader that names them apart: ``None`` where none.

        The warning says "Refunds and other credits ($10.00) don't count toward
        the minimum" only where there is some (ruling#4272), so the
        payments' sentence reads as ruled otherwise (ruling#4116's example).
        """
        return self.credits if self.credits > ZERO else None


@dataclass(frozen=True)
class StatementToFallDue:  # pylint: disable=too-many-instance-attributes
    """One of a card's statements still to fall due, against the plan.

    Pylint: ``too-many-instance-attributes`` (8/7) -- the eight are one
    statement as the card payment rule answers it, and each is read on its
    own: its close, due date, balance and minimum, the money that pays it,
    what is left of it read on the pass's day and at its due date's end, and
    what true-ups lowered the card by.  The eighth, :attr:`left_by_due_date`
    (ruling#5785), is the second read of the rule :attr:`still_to_pay` is
    the first, and no reader reads the two together: the card's page says
    what is left to pay off one and whether the minimum was met and grace
    kept off the other, and the warnings read only the first.  Nesting them
    would add a level to every reader and group nothing any reads as a unit.

    Attributes:
        closes: Its close date: the last day of its cycle.
        due_on: The due date it is asked for, on or after the pass's day: its
            own, but under a change of terms that cuts a cycle, a later due
            date of an earlier statement whose balance it holds, so one
            statement can be listed under two dates (the module docstring of
            :mod:`._card_payment`).
        balance: What it holds, owed at the end of :attr:`closes`, money
            dated by then counted as held; negative for a card in credit.
        minimum: Its minimum payment, worked out from :attr:`balance` by the
            terms in force at its close, as the minimum amount reads it.
        paid_with: The payments and the credits by :attr:`due_on`, and the
            first payment after it (:class:`PaidWith`).  The payments are the
            minimum's X for a payment dated :attr:`due_on`; together with the
            credits they are the statement balance's (the module docstring of
            :mod:`._card_payment`, ruling#4258).
        still_to_pay: What is left to pay of it as the plan stands, read on
            the pass's day, by amount: the figure each mode prices a payment
            dated :attr:`due_on` at, never negative.  Until :attr:`due_on` has
            passed, what is left by then.  After it, a payment asked of it
            lands tomorrow (ruling R-G), so it counts the money in since,
            late payments included: what the card's page says is left to pay,
            where :attr:`left_by_due_date` says what was left by then.  One key
            per member.  Not what planning a payment toward it takes, which
            counts what the card's own payment then drops by:
            :class:`StatementChoices`.
        left_by_due_date: What was left to pay of it at the end of
            :attr:`due_on`, by amount (ruling#5785): the same rule read on
            the earlier of the pass's day and :attr:`due_on`.  So until then
            it is :attr:`still_to_pay` itself.  After it a true-up dated by
            :attr:`due_on` counts, and a refund made by then, and a payment that
            had reached the card by then, whatever day its row is dated
            (finding#6106, :attr:`~._card_credits._Credit.arrived_on`); one that
            arrived later never does.  A worked-out payment nobody has marked
            counts for what is known to have gone by then, a true-up after
            :attr:`due_on` read for that alone (finding#6531,
            :mod:`._card_rows_known`).  :attr:`balance` still goes by the row's day, so a
            payment dated by the close that arrived after :attr:`due_on` is off
            the balance and leaves the statement unpaid here.
            :attr:`minimum_met`, :attr:`grace_kept` and :attr:`shortfall` read
            it.
        lowered_by_true_ups: What the true-ups dated after its balance was
            taken, and by the last day the rule reads one for a payment dated
            :attr:`due_on`, lowered what the card owes by, added up
            (:class:`TrueUpDrop`); ``None`` when there is none, or together
            they did not lower it.  It can be set on a statement with no
            :attr:`shortfall`, an unmarked worked-out row having paid it, and
            then the row reads $0.00, so checking reads high by as much until
            it is marked.  A warning states it beside its shortfall
            (ruling#4159); the card's page states it of its latest statement
            whenever it is set (ruling#5786).
    """

    closes: date
    due_on: date
    balance: Decimal
    minimum: Decimal
    paid_with: PaidWith
    still_to_pay: "dict[CardPaymentModeEnum, Decimal]"
    left_by_due_date: "dict[CardPaymentModeEnum, Decimal]"
    lowered_by_true_ups: "TrueUpDrop | None"

    @property
    def minimum_met(self) -> bool:
        """Whether its minimum was paid by the end of :attr:`due_on` (ruling#5785).

        None of the minimum's figure left then (:attr:`left_by_due_date`):
        payments by then are its X (ruling#4258), and what was left of the
        statement then caps it, so true-ups that lowered the card by all of it
        meet it, whatever was bought since its close (step#6524), and a
        payment made after the due date never does.  Before the due date, the
        plan's answer.
        """
        return self.left_by_due_date[CardPaymentModeEnum.MINIMUM_PAYMENT] <= ZERO

    @property
    def grace_kept(self) -> bool:
        """Whether it was paid in full by the end of :attr:`due_on`, so the next cycle keeps grace.

        Ruling **R-CC2**'s test, as ruling#5785 reads it: none of the
        statement balance's figure left then (:attr:`left_by_due_date`).
        Payments in by then and refunds and true-ups dated by then count, as
        each lowers what is owed, and a payment that arrived late never does,
        though its row was dated in time (finding#6106).  True-ups
        that lowered the card by all that was left of it keep it, with purchases
        made since still owed (step#6524): no interest is charged, whether the
        drop was a payment or a statement entered too high.
        Before the due date, the plan's answer.  The card's page states it of
        its latest statement (ruling#5543, step#1035).
        """
        return self.left_by_due_date[CardPaymentModeEnum.STATEMENT_BALANCE] <= ZERO

    @property
    def shortfall(self) -> "StatementShortfall | None":
        """How short it is paid by :attr:`due_on`, ``None`` when paid in full."""
        if not self.minimum_met:
            return StatementShortfall.BELOW_THE_MINIMUM
        if not self.grace_kept:
            return StatementShortfall.PAID_IN_PART
        return None


@dataclass(frozen=True)
class StatementChoices:
    """What the owner can plan toward a statement by its due date.

    ruling#4195: each amount the card works out is offered at what a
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
            money that moves is never $0.00 (ruling#3854), so with the
            minimum met the minimum is no choice.  None for a statement the
            plan pays in full, though everything on the card can still be
            left to pay: a charge after its close is a later statement's.
            None either where :attr:`due_date_stated`.
        due_date_stated: Whether the card's balance is already stated for
            the due date itself, by a true-up dated that day (the pass's own
            day, as no true-up is dated later) or the books opening then.  A
            payment dated that day would be taken to be inside that figure
            (ruling#2963), so planning one pays none of the statement,
            and none can be planned toward it.
        above_what_is_left: For each amount offered at more than is left of
            it (:attr:`StatementToFallDue.still_to_pay`), by how much:
            task#4189, from task#4185's review, so the page says why its figure
            is above the statement's.  Only the card's own rows paying less once
            the payment is planned can make it: with none that counts it, a
            payment lowers what is left one for one.  No key for an amount
            offered at what is left.
        enough_for_the_minimum: The minimum's offer where it is below the
            minimum less the payments by the due date, the minimum's X
            (task#4189, ruling#4258): less of
            the statement is owed now than is left of its minimum, which
            ruling#4159 leaves standing: the rule's ceiling binds, which it can
            only after the close, the minimum being clamped to the balance it
            is taken from: a true-up or the books opening then, or a refund,
            which lowers what is owed but is no payment (ruling#4258) (the
            card trued up to $10.00 on a $25.00 minimum, nothing paid).  The
            offer, and not what is left, is what meets the minimum, the card's
            own rows paying less once it is planned (ruling#4195).
            ``None`` otherwise.
    """

    offered: "tuple[tuple[CardPaymentModeEnum, Decimal], ...]"
    due_date_stated: bool
    above_what_is_left: "dict[CardPaymentModeEnum, Decimal]"
    enough_for_the_minimum: "Decimal | None"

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
