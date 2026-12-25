"""Balance-at-T seam -- what a card's payment rule reads of a payment and of each amount.

Plan step ``credit_card:CC-6``, rulings **R-CC22** (the rule) and ruling#2666
(the three amounts).  A payment as the rule reads it (:class:`_Payment`),
built one way for a worked-out row and for an occurrence past the last saved
paycheck that no row answers (:func:`_payment_of`, task#4526), or asked
of a statement's due date (:func:`_asked_of`); the card's terms and its other
records, each read only if something asks (:class:`_CardTerms`); what each amount reads, the rule's
day and A off what was owed on it (:data:`_MODE_RULES`); and what the rule
answers (:class:`_Answer`, :class:`_PricedPayment`).  The rule itself, and
why each day is the one it reads, is :mod:`._card_payment`'s module docstring.

**A module of its own since task#4526**, a pure move but for
:func:`_payment_of`, the builder that task lifted out of the row's: the card's
payments past the last saved paycheck took :mod:`._card_payment` to 1,051
lines against the 1,000-line ceiling.  The dependency runs one way:
:mod:`._card_payment` and :mod:`._card_estimate` import this, and this imports
nothing of either.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property
from typing import NamedTuple

from app import ref_cache
from app.enums import CardItemKindEnum, CardPaymentModeEnum
from app.exceptions import AmountUnresolvable
from app.models.credit_card_params import CreditCardParams
from app.models.transfer_template import TransferTemplate
from app.services.bank_file_coverage import ChargesShown, charges_shown
from app.services.card_apr import CardApr, load_card_aprs
from app.services.card_item import item_rows_on
from app.services.card_statement import (
    close_charged_on,
    close_of_statement_paid_on,
    last_close_before,
    minimum_payment,
)
from app.services.card_terms import load_card_term_versions
from app.services.pay_calendar import DerivedPeriod
from app.services.payoff_row import repeats_on_paydays
from app.services.transfer_legs import PlanItem, TransferLeg
from app.utils.plan_landing import landing_day

from ._card_credits import _Credit

_ONE_DAY = timedelta(days=1)


class _CardTerms:
    """A card's dated terms, its APRs, its own items' rows and what its bank's files show.

    Each read at most once and only if something asks.  One per fold
    (:func:`~._cash_fold._fold_walk`), shared by the card's payment rule
    (:class:`~._card_payment.CardPayments`), its cash back
    (:class:`~._card_rewards.RewardsWalk`) and the interest of its closes
    (:mod:`._card_interest`), so a pass reads each once whichever asks first.

    Attributes:
        card_id: The card's account id.
        user_id: Its owner's.
    """

    def __init__(self, card_id: int, user_id: int) -> None:
        """Hold the card whose terms a statement's rule or its cash back may ask for.

        Args:
            card_id: The card's account id.
            user_id: Its owner's.
        """
        self.card_id = card_id
        self.user_id = user_id

    @cached_property
    def loaded(self) -> "list[CreditCardParams]":
        """The card's terms versions as stated, earliest first; none for a dormant card."""
        return load_card_term_versions(self.card_id)

    @cached_property
    def aprs(self) -> "list[CardApr]":
        """The card's APR series, read once a close finds a balance that accrues."""
        return load_card_aprs(self.card_id)

    @cached_property
    def items(self) -> "dict[int, CardItemKindEnum]":
        """The rows of the card's Cash back, Interest and Fees items, each with its kind."""
        return item_rows_on(self.card_id, self.user_id)

    @cached_property
    def charges_shown(self) -> ChargesShown:
        """What the card's imported files say it was charged, read once a close would charge."""
        return charges_shown(self.card_id)

    def close_charged(self, plan: PlanItem, day: date) -> "date | None":
        """Return the close money out of the card on *day* is the interest of.

        The last on or before the day, or one closing within two days of it
        (:func:`~app.services.card_statement.close_charged_on`), for an entry under the
        card's Interest item alone: a fee is for no close (step#1247's Decisions).

        Args:
            plan: What the money is under: a row, or one side of a transfer, which is
                never one of its items.
            day: The day the card took it in.

        Returns:
            The close; ``None`` for money that is no interest, and for a card with
            no terms, which has no close.
        """
        if isinstance(plan, TransferLeg) or not self.loaded:
            return None
        if self.items.get(plan.id) is not CardItemKindEnum.INTEREST:
            return None
        return close_charged_on(self.loaded, day)

    @property
    def versions(self) -> "list[CreditCardParams]":
        """The card's terms versions, refusing a card that has none.

        Returns:
            The versions, non-empty.

        Raises:
            AmountUnresolvable: A dormant card has no statement to price from,
                a state the setup door refuses.
        """
        if not self.loaded:
            raise AmountUnresolvable(
                f"Card {self.card_id}'s payment is worked out from a statement "
                "and the card has no terms, so it has no statement. State the "
                "card's terms first."
            )
        return self.loaded


@dataclass(frozen=True)
class _Payment:
    """A payment the rule prices: a worked-out row, or one asked of a due date.

    All the rule reads of a payment, so a payment that is no row can be asked
    too (:meth:`~._card_payment.CardPayments.statements_to_fall_due`).

    Attributes:
        mode: The amount it pays.
        dated_on: Its dated day.
        lands_on: The day it joins the card's running total, or would: its
            dated day for a row outside the plan, which never does, and ruling
            R-G's landing for one asked of a due date.
        on_paydays: Whether it repeats on paydays, so that its date is only its
            paycheck's (:func:`~app.services.payoff_row.repeats_on_paydays`).
        counts_to: The latest date money can carry and still shrink it.
        transfer_id: Its row, whose own money is never a credit against it;
            ``None`` for one asked of a due date, which has no money of its own.
        by_arrival: Whether a payment counts from the day it arrived
            (:meth:`~._card_credits._Credit.as_arrived`) and not the day it is
            dated: for what was left at a due date that has passed, and nothing
            else (step#1246's Decision 9).
    """

    mode: CardPaymentModeEnum
    dated_on: date
    lands_on: date
    on_paydays: bool
    counts_to: date
    transfer_id: "int | None"
    by_arrival: bool


class _Answer(NamedTuple):
    """What the rule asks of one payment, and how far it counted the money that lowers it.

    Attributes:
        price: ``max(0, min(A - X, what is left now))``, never negative
            (:mod:`._card_payment`'s rule).
        credits_through: The last day a credit that is no payment can carry
            and lower :attr:`price`, read off the side of the ``min`` that set
            it.  A minimum's own side stops at the rule's day (ruling#4258: a
            redemption after the close is no payment of it), any other
            amount's at the last day money counts against the payment, and the
            ceiling's there or at the day before it lands, the later.
        balance_on: The day whose balance that side read: the rule's day, or for
            the ceiling on everything owed the last true-up before the payment
            lands where that is later.  A statement's ceiling reads what the
            statement held, on the rule's day, and the true-ups since only for
            what they moved.
    """

    price: Decimal
    credits_through: date
    balance_on: date


class _PricedPayment(NamedTuple):
    """A payment the rule has priced, in its place in the walk.

    Attributes:
        credit: The money into the card its price makes, which the next
            payment reads.
        credits_through: :attr:`_Answer.credits_through`.
        balance_on: :attr:`_Answer.balance_on`: the interest owed by then is in the
            price (:mod:`._raised_payments`).
        restated_on: The last day the card's balance was stated by
            :attr:`balance_on` (``date.min`` with none): the price holds
            whatever that figure held, so money dated by it lowered the figure
            typed and not this payment (:mod:`._lowered_payments`).
    """

    credit: _Credit
    credits_through: date
    balance_on: date
    restated_on: date


class _FiledAt(NamedTuple):
    """Where one of a card payment's rows or occurrences sits.

    Attributes:
        paycheck: The paycheck the row is filed in, or the occurrence's row would be.
        place_in_line: Its place in the payment's line, which says how it repeated there
            (step#5218); ``None`` for a row no line has taken in.
    """

    paycheck: DerivedPeriod
    place_in_line: "int | None"


def _payment_of(
    definition: TransferTemplate,
    filed_at: _FiledAt,
    *,
    dated_on: date,
    lands_on: date,
    transfer_id: "int | None",
) -> _Payment:
    """Return the payment one of *definition*'s rows or occurrences is, as the rule reads it.

    **The one builder for a row and an occurrence** (task#4526): a
    worked-out row in the plan or outside it, and an occurrence past the last
    saved paycheck that no row answers (:mod:`._card_estimate`), so the two
    cannot read their mode, their repeat or the last day money counts
    against them two ways.

    Args:
        definition: The payment's definition: its settings name the mode and
            its rule the repeat.
        filed_at: Its paycheck, and its place in the payment's line.
        dated_on: Its dated day.
        lands_on: The day it joins the card's running total.
        transfer_id: Its row's id; ``None`` for an occurrence, which has no
            money of its own.

    Returns:
        The :class:`_Payment`.  The latest date money can carry and still
        shrink it is *dated_on* for a payment on deadlines, and for one
        repeating on paydays the later of *dated_on* and its paycheck's last day
        (:mod:`._card_payment`'s docstring).  A payoff row is never moved
        (ruling#4910), but one can be dated after its paycheck ends: a
        scheduled payment moved there, then kept by the chooser off the new
        line when the card's payment is switched to paydays, holds no place to
        say what it was.  Money dated by its own day is still its to count.
        Its paycheck's last day alone falls before the rule's day there, and
        the money it counts after that day
        (:func:`~._card_credits._counted_after`) would come out negative.
    """
    on_paydays = repeats_on_paydays(definition, filed_at.place_in_line)
    return _Payment(
        mode=ref_cache.card_payment_mode_member(
            definition.card_payment_settings.mode_id,
        ),
        dated_on=dated_on,
        lands_on=lands_on,
        on_paydays=on_paydays,
        counts_to=(
            max(filed_at.paycheck.end_date, dated_on) if on_paydays else dated_on
        ),
        transfer_id=transfer_id,
        by_arrival=False,
    )


def _day_before_the_row(_on_paydays: bool, dated_on: date, _terms: _CardTerms) -> date:
    """Return the rule's day for the balance: the end of the day before the row."""
    return dated_on - _ONE_DAY


def _end_of_the_statement(on_paydays: bool, dated_on: date, terms: _CardTerms) -> date:
    """Return the rule's day for a statement: its close, whose end-of-day balance it holds.

    A row repeating on paydays pays the last statement to close STRICTLY before
    its day.  Any other row's day is a deadline (:mod:`._card_payment`'s
    docstring).
    """
    if on_paydays:
        return last_close_before(terms.versions, dated_on)
    return close_of_statement_paid_on(terms.versions, dated_on)


def _what_is_owed(owed_then: Decimal, _valued_on: date, _terms: _CardTerms) -> Decimal:
    """Return the balance or the statement balance: what was owed on the rule's day."""
    return owed_then


def _the_statement_minimum(
    owed_then: Decimal, valued_on: date, terms: _CardTerms,
) -> Decimal:
    """Return the minimum of the statement closing on *valued_on*, its balance *owed_then*."""
    return minimum_payment(terms.versions, valued_on, owed_then)


@dataclass(frozen=True)
class _ModeRule:
    """What one mode reads: the rule's day, A from what was owed on it, and X.

    Attributes:
        valued_on: Whether the payment repeats on paydays, its dated day and
            the card's terms to the rule's day.
        figure: What was owed on that day, that day and the terms, to A.
        payments_only: Whether X counts payments alone: a minimum is met by
            a payment, and a refund lowers what is owed but is none
            (ruling#4258), so it shrinks A, and the ceiling, but not X.
        pays_a_statement: Whether what it pays is a statement, so that its
            ceiling is what is left of that statement
            (:meth:`~._card_owed._CardOwed.left_of_statement`), and not
            everything the card owes, later purchases too.
    """

    valued_on: "Callable[[bool, date, _CardTerms], date]"
    figure: "Callable[[Decimal, date, _CardTerms], Decimal]"
    payments_only: bool
    pays_a_statement: bool


# One entry per amount, keyed by the member.  A member added to the enum raises
# at this lookup instead of pricing as whichever arm happened to be last.
_MODE_RULES = {
    CardPaymentModeEnum.CARD_BALANCE: _ModeRule(
        _day_before_the_row, _what_is_owed,
        payments_only=False, pays_a_statement=False,
    ),
    CardPaymentModeEnum.STATEMENT_BALANCE: _ModeRule(
        _end_of_the_statement, _what_is_owed,
        payments_only=False, pays_a_statement=True,
    ),
    CardPaymentModeEnum.MINIMUM_PAYMENT: _ModeRule(
        _end_of_the_statement, _the_statement_minimum,
        payments_only=True, pays_a_statement=True,
    ),
}


def _asked_of(
    due_on: date, on: date, *, by_arrival: bool = False,
) -> "dict[CardPaymentModeEnum, _Payment]":
    """Return the payments a statement's due date asks, one per amount.

    The payment :mod:`._card_payment`'s statements still to fall due are priced
    by: no row, dated the due date, repeating on no payday, counting money
    dated by the due date, and landing where ruling R-G lands a row dated that
    day.

    Args:
        due_on: The due date.
        on: The pass's day.
        by_arrival: :attr:`_Payment.by_arrival`.

    Returns:
        One :class:`_Payment` per member.
    """
    lands_on = landing_day(due_on, on)
    return {
        mode: _Payment(
            mode=mode, dated_on=due_on, lands_on=lands_on,
            on_paydays=False, counts_to=due_on, transfer_id=None,
            by_arrival=by_arrival,
        )
        for mode in CardPaymentModeEnum
    }
