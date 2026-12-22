"""
Shekel Budget App -- a card's figures its own page and its Accounts tile both show.

Design 3.9 lists the credit used against the limit and the next payment on the
card's page (ruling#5543, step#1035) and on its /savings tile alike, so each is
worked out here once and both read it:

* **Credit used** (:func:`credit_used`): what the card owes over the credit
  limit of the terms in force (:func:`app.services.card_statement.terms_in_effect`,
  the one walk every reader of the terms takes), and what is left of it.  A
  card with no limit stated has none; the limit is read for this alone
  (:class:`~app.models.credit_card_params.CreditCardParams`).
* **The next payment** (:func:`next_payment`): the card's worked-out payment's
  next, its day and its figure the Recurring page's own
  (:func:`app.services.balance_at.next_card_payment`), and the account it
  comes out of.  The tile names it (ruling#5787).
* **The payment lines** (:func:`payment_lines`): what the card's page states
  under what the card owes (ruling#5787 and ruling#5817), each payment that
  figure is already net of and the one that pays it, off the rows the next
  payment is read off, so the first of them falls on the tile's day.

**A module of its own** because the card's page reads the tile's valuation
rule (:func:`app.services.savings_dashboard_service.tile_reading_on`) while
the tile reads these, so a module holding both would import itself through
that package.

Boundary discipline (``CLAUDE.md``): no Flask import.  All money is
:class:`~decimal.Decimal`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services import card_payoff
from app.services.balance_at import (
    BalanceContext,
    NextCardPayment,
    card_payments_through,
    next_card_payment,
)
from app.services.card_statement import terms_in_effect
from app.utils.money import percent_complete

if TYPE_CHECKING:
    from app.models.card_payment_settings import CardPaymentSettings
    from app.models.credit_card_params import CreditCardParams

#: The step credit used is printed at, a whole percent: the card page's chip
#: and the Accounts tile both state it (:attr:`CreditUsed.whole_percent`).
_WHOLE_PERCENT = Decimal("1")


@dataclass(frozen=True)
class CreditUsed:
    """How much of a card's credit limit what it owes uses, and what is left.

    Attributes:
        limit: The credit limit of the terms in force on the day the figure is
            as of.
        owed: What the card owes then, positive; negative for a card holding a
            credit, which uses none of the limit.
        left: The limit less :attr:`owed`: what can still be charged, as an
            issuer states available credit.  Above the limit for a card in
            credit, and negative for one owing more than its limit.
        percent: :attr:`owed` as a percent of :attr:`limit`, through the app's
            one percent contract (:func:`app.utils.money.percent_complete`):
            ``0`` to ``100``, so a card over its limit reads ``100.00`` and a
            card in credit ``0``; :attr:`left` says by how much it is over.
            At two places, the Accounts tile's meter's width and value; the
            figure printed is :attr:`whole_percent`.
    """

    limit: Decimal
    owed: Decimal
    left: Decimal
    percent: Decimal

    @property
    def whole_percent(self) -> Decimal:
        """:attr:`owed` as a whole percent of :attr:`limit`: the one figure printed.

        The card page's Credit used chip and the Accounts tile's caption and
        meter label each print this (task#5764), so both read one value,
        rounded half up as the one percent contract
        (:func:`app.utils.money.percent_complete`) rounds, here to a whole
        percent.  It rounds the ratio itself once, never :attr:`percent`
        again: $124.95 of a $1,000.00 limit is 12.495%, whose two-place 12.50
        would read 13 where the ratio reads 12.  ``0`` to ``100``, as
        :attr:`percent` is.
        """
        return percent_complete(self.owed, self.limit, _WHOLE_PERCENT)

    @property
    def over_by(self) -> Decimal | None:
        """How far what is owed is over the limit, positive; ``None`` within it.

        A card at its limit is not over it: what is left is ``0.00``.
        """
        if self.left < 0:
            return -self.left
        return None


def credit_used(
    versions: "list[CreditCardParams]", owed: Decimal, day: date,
) -> CreditUsed | None:
    """Return how much of the card's limit *owed* uses on *day*, or ``None``.

    Args:
        versions: The card's terms versions
            (:func:`app.services.card_terms.load_card_term_versions`); none for
            a dormant card.
        owed: What the card owes on *day*, positive when owed
            (:func:`app.services.liability_sign.owed`).
        day: The day *owed* is as of, whose terms state the limit.

    Returns:
        The :class:`CreditUsed`; ``None`` for a dormant card and for terms
        that state no credit limit.
    """
    terms = terms_in_effect(versions, day)
    if terms is None or terms.credit_limit is None:
        return None
    limit = terms.credit_limit
    return CreditUsed(
        limit=limit,
        owed=owed,
        left=limit - owed,
        percent=percent_complete(owed, limit),
    )


@dataclass(frozen=True)
class CardNextPayment:
    """A card's payment to come: its day, its figure and the account it leaves.

    Attributes:
        dated_on: The day its rows still planned are dated, on or after the
            pass's day: for the next payment, the first such day.
        amount: What its rows dated that day ask together, each at the figure
            every reader of it reads.
        leaves: The name of the account the payment comes out of.
        on_paydays: Whether the payment is the card's payoff rows, each dated
            a payday (:data:`app.services.card_payoff.PAYOFF_ROWS`), so the
            card's page names the day a payday; a payment the owner scheduled
            with the card company falls on each statement's due date instead.
    """

    dated_on: date
    amount: Decimal
    leaves: str
    on_paydays: bool


@dataclass(frozen=True)
class CardPaymentLines:
    """The payments a card's page states under what the card owes (ruling#5787, ruling#5817).

    What the card owes is as of the end of a day (the end of the paycheck
    holding today), so it is already net of each payment the card takes in by
    then: the payment that pays it is the first the card takes in after, and
    each one before it has a line of its own, above.  On a payday under the
    payoff rows: $900 owed, $300 bought Jan 20, read Jan 16, the card owes
    $300.00 as of Jan 29, net of today's $900.00, which reaches the card
    tomorrow (ruling R-G); the Jan 30 payday pays the $300.00.

    Attributes:
        taken_off: Each payment dated from the pass's day on that the card
            takes in by the end of the day what it owes is as of, ascending;
            empty with none.
        pays_it: The first it takes in after that day: the one that pays what
            it owes.  ``None`` for a card no payment names, and when the plan
            holds no row it takes in later.
    """

    taken_off: "tuple[CardNextPayment, ...]"
    pays_it: CardNextPayment | None


def next_payment(card: Account, ctx: BalanceContext) -> CardNextPayment | None:
    """Return *card*'s next payment, or ``None``.

    The Recurring page's one answer for its Next and Amount columns
    (:func:`app.services.balance_at.next_card_payment`, task#3700 and
    task#3894), so the card's tile and the Recurring page name one day at one
    figure.  The card page's payment lines (:func:`payment_lines`) start on
    that day, at that figure unless it holds two rows and what the card owes is
    net of one alone.

    Args:
        card: The card, owner-checked by the caller.
        ctx: The read pass, whose day the next row is dated on or after.

    Returns:
        The :class:`CardNextPayment`; ``None`` for a card no payment names
        (:func:`app.services.card_payoff.card_payment_on`), and for one whose
        payment has no row dated on or after the pass's day, which an owner
        with no saved paycheck has none of.

    Raises:
        BaselineMissingError: The pass has no baseline scenario.
        AmountUnresolvable: See
            :func:`app.services.balance_at.next_card_payment`.
    """
    settings = card_payoff.card_payment_on(card.id)
    if settings is None:
        return None
    payment = next_card_payment(settings.template, ctx)
    if payment is None:
        return None
    return _of_the_card(settings, payment)


def payment_lines(
    card: Account, ctx: BalanceContext, through: date,
) -> CardPaymentLines:
    """Return the payments *card*'s page states under what it owes as of *through*.

    The card's payment's payments from the pass's day, split at the end of
    *through* by the day the card takes each in
    (:func:`app.services.balance_at.card_payments_through`).

    Args:
        card: The card, owner-checked by the caller.
        ctx: The read pass, whose day the first payment is dated on or after.
        through: The day what the card owes is as of
            (:attr:`app.services.card_page.CardOwed.on`).

    Returns:
        The :class:`CardPaymentLines`; no line for a card no payment names
        (:func:`app.services.card_payoff.card_payment_on`).

    Raises:
        BaselineMissingError: The pass has no baseline scenario.
        AmountUnresolvable: See
            :func:`app.services.balance_at.next_card_payment`.
    """
    settings = card_payoff.card_payment_on(card.id)
    if settings is None:
        return CardPaymentLines(taken_off=(), pays_it=None)
    split = card_payments_through(settings.template, ctx, through)
    return CardPaymentLines(
        taken_off=tuple(
            _of_the_card(settings, payment) for payment in split.held
        ),
        pays_it=(
            None if split.after is None else _of_the_card(settings, split.after)
        ),
    )


def _of_the_card(
    settings: "CardPaymentSettings", payment: NextCardPayment,
) -> CardNextPayment:
    """Return *payment* with the account it leaves and whether it falls on paydays.

    Args:
        settings: The card's payment settings
            (:func:`app.services.card_payoff.card_payment_on`).
        payment: One of its payments, dated and priced by the seam.

    Returns:
        The :class:`CardNextPayment`.
    """
    choice = card_payoff.current_choice(settings)
    return CardNextPayment(
        dated_on=payment.dated_on,
        amount=payment.amount,
        leaves=settings.template.from_account.name,
        on_paydays=(
            choice is not None
            and card_payoff.PAYMENT_CHOICES[choice] == card_payoff.PAYOFF_ROWS
        ),
    )
