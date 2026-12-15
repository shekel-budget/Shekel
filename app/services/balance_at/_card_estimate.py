"""Balance-at-T seam -- a card's worked-out payments past the last saved paycheck.

Task plan#4526, rulings plan#3930 (past the last saved paycheck each
occurrence is priced the way its row would be) and plan#4547 (a card's
payments are one walk on its own balance).  A card's worked-out payment is
priced off what the card owes, and each priced payment joins what the next
one reads (:mod:`._card_payment`), so no leaf can price one occurrence of it
alone: ``cash_ledger.definition_cash`` refuses it by name.  Past the last
saved paycheck no row exists for the plan to price, so the card's fold goes on
pricing here, by the same rule and the same loop
(:meth:`~._card_payment.CardPayments.priced_after_the_plan`).

**One walk on the card's own balance.**  Saved rows first, as the plan
prices them, then each occurrence the payment's definition owes on a
projected paycheck that no row answers, in date order, each joining what the
next one reads.  An occurrence is placed and dated by the seam's one
definition walk (:func:`~._definition_walk.unwritten_occurrences`), a repeat
on each statement's due date through the card's due dates the pass attaches
(plan#2787), and it is the payment one builder makes of a row too
(:func:`~._card_payment_rule._payment_of`).  It reads the card's running
total extended by the card's own ESTIMATED tier (:mod:`._cash_estimate`): a
bill on the card past the last saved paycheck is owed from the day it lands,
and money into the card there (a fixed payment, a recurring credit) is held
from the day it lands and counted by its date, as the plan's is
(:func:`~._card_credits._planned_credits`).  That tier leaves the card's own
payments out (:meth:`~._cash_estimate.EstimatedCashTier
.card_payment_definitions`), so the card's fold adds them, as it adds its
priced rows (:meth:`~._cash_fold.AssembledCashFold.through`).

**Nothing a saved row reads moves.**  The plan's rows are priced before any
of this and from the running total without the estimate, and none of them
could read an estimated item anyway on a pass dated inside the saved
schedule: each estimate lands after the last saved paycheck, while a saved
row reads balances no later than the day before it lands and money dated no
later than its paycheck's end or its own date.

**At most one walk per read pass per balance**, for the farthest day asked,
held on the fold that owns it: a later reader asking past it walks again to
the new day.  The account paying the card reads these figures off the card's
real fold (:meth:`occurrences_of`, reached through a function the fold's
assembly hands its estimated tier), so the payer and the card cannot read two
figures, and a what-if fold of the card (Undo CC's credit line) holds a walk
of its own, priced off its own balance.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

from app.models.transfer_template import TransferTemplate
from app.utils.money import ZERO

from ._card_credits import _Credit
from ._card_payment import CardPayments
from ._card_payment_rule import _payment_of
from ._cash_estimate import (
    EstimatedCashTier,
    EstimatedFlow,
    PricedOccurrence,
    past_the_last_saved_paycheck,
)
from ._definition_walk import (
    UnwrittenOccurrence,
    WalkedPaychecks,
    unwritten_occurrences,
)
from ._landing import landing_day

_ONE_DAY = timedelta(days=1)


class _EstimatedPayment(NamedTuple):
    """One occurrence of a card's payment past the last saved paycheck, priced.

    Attributes:
        template: The payment's definition.
        unwritten: The occurrence, the paycheck its row would live in, and
            the day its row would be due.
        credit: What it brings the card: its dated day, the day it lands
            and its price.
    """

    template: TransferTemplate
    unwritten: UnwrittenOccurrence
    credit: _Credit


@dataclass(frozen=True)
class _Walked:
    """A card's payments past the last saved paycheck, priced through one day.

    Attributes:
        through: The last occurrence day the walk covered.
        payments: Every occurrence through it, in the order priced.
    """

    through: date
    payments: "tuple[_EstimatedPayment, ...]"


class CardEstimate:
    """One card's worked-out payments past the last saved paycheck, as far as a reader asks.

    Held by the card's :class:`~._cash_fold.AssembledCashFold`
    (:attr:`~._cash_fold.AssembledCashFold.card_estimate`), whose running
    total it extends.  On an account with no worked-out payment into it,
    every answer is empty and nothing is walked.

    Attributes:
        payments: The card's payments as the plan prices them, and the rule.
        tier: The card's ESTIMATED tier, which leaves these payments out.
    """

    def __init__(self, payments: CardPayments, tier: EstimatedCashTier) -> None:
        """Bind the walk to the card's priced plan and its estimated tier.

        Args:
            payments: The fold's :class:`~._card_payment.CardPayments`.
            tier: The fold's :class:`~._cash_estimate.EstimatedCashTier`,
                bound to the same card and read pass.
        """
        self.payments = payments
        self.tier = tier
        self._held: "_Walked | None" = None

    def occurrences_of(
        self, template_id: int, through: date,
    ) -> "list[PricedOccurrence]":
        """Return one payment definition's occurrences through *through*, priced.

        What the account paying the card debits (:meth:`~._cash_estimate
        .EstimatedCashTier.flows_through`): the figure the card's running total
        takes in, never priced again.

        Args:
            template_id: The payment's definition, a worked-out payment into
                this card.
            through: The last occurrence day to cover.

        Returns:
            The priced occurrences, ascending by occurrence; ``[]`` for a
            definition that pays another card.
        """
        return [
            PricedOccurrence(payment.unwritten, payment.credit.amount)
            for payment in self._walked(through).payments
            if payment.template.id == template_id
            and payment.unwritten.occurrence <= through
        ]

    def day_nets_through(self, last_day: date) -> "dict[date, Decimal]":
        """Return ``{day: net}`` of the card's own payments landing by *last_day*.

        The card's share of its fold's estimated steps beside the tier's own
        (:meth:`~._cash_estimate.EstimatedCashTier.day_nets_through`), with
        the same two short answers: nothing at or before the pass's day, which
        no plan can land on (ruling R-G), and nothing inside the saved
        schedule.

        Args:
            last_day: The last day a reader of the fold samples.

        Returns:
            One entry per day a payment lands on, money into the card
            positive.
        """
        ctx = self.tier.ctx
        if last_day <= ctx.as_of or not past_the_last_saved_paycheck(ctx, last_day):
            return {}
        nets: "dict[date, Decimal]" = {}
        for payment in self._walked(self._through(last_day)).payments:
            credit = payment.credit
            if credit.held_from <= last_day:
                nets[credit.held_from] = nets.get(credit.held_from, ZERO) + credit.amount
        return nets

    def flows_through(self, last_day: date) -> "list[EstimatedFlow]":
        """Return the card's own payments attributed to a day on or before *last_day*.

        The card's side of each, for a reader listing the estimate's
        occurrences on the card (:meth:`~._cash_fold.AssembledCashFold
        .estimated_flows_through`), at the figure its running total takes in.

        Args:
            last_day: The last day the reader asks about.

        Returns:
            One :class:`~._cash_estimate.EstimatedFlow` per payment, money
            into the card, in the order priced; ``[]`` inside the saved
            schedule.
        """
        if not past_the_last_saved_paycheck(self.tier.ctx, last_day):
            return []
        flows = [
            EstimatedFlow(
                self.payments.card_id, payment.template,
                PricedOccurrence(payment.unwritten, payment.credit.amount),
                is_income=True,
            )
            for payment in self._walked(self._through(last_day)).payments
        ]
        return [flow for flow in flows if flow.attributed_on <= last_day]

    def _through(self, last_day: date) -> date:
        """Return the end of the paycheck holding *last_day*: how far a reader's walk runs.

        The tier's own reach (:meth:`~._cash_estimate.EstimatedCashTier
        .flows_through`), so the card's walk and the payer's cover one span.
        """
        return self.tier.ctx.calendar().span_containing(last_day).end_date

    def _walked(self, through: date) -> _Walked:
        """Return the card's payments through *through*, walking and pricing at most once a reach.

        A walk held through a later day answers; one asked past it walks again
        to the new day and replaces it.  **A walk is a prefix of any longer
        one**, which is what lets one walk answer every shorter ask: a
        payment's price reads balances no later than the day before it lands
        and money dated no later than the later of its paycheck's end and the
        pass's day, so it reads nothing a longer walk adds, provided the walk
        reaches the paycheck holding the day after the pass (:meth:`_reach`).

        Args:
            through: The last occurrence day the reader needs.

        Returns:
            The :class:`_Walked`.

        Raises:
            AmountUnresolvable: A card with no terms and a payment whose
                amount reads a statement; or another of the card's
                definitions states no price for an occurrence.
        """
        reach = self._reach(through)
        if self._held is not None and self._held.through >= reach:
            return self._held
        definitions = self.tier.card_payment_definitions()
        self._held = _Walked(
            through=reach,
            payments=self._priced(definitions, reach) if definitions else (),
        )
        return self._held

    def _reach(self, through: date) -> date:
        """Return how far a walk asked for *through* must run to price what it holds.

        *through*, unless the pass is dated past the last saved paycheck: an
        occurrence dated by the pass's day lands the day after (ruling R-G)
        and reads money dated by the pass's day, so the walk runs at least to
        the end of the paycheck holding that next day.  Inside the saved
        schedule that paycheck is saved, and *through*, past it, is later.

        Args:
            through: The last occurrence day the reader needs.

        Returns:
            The last occurrence day to walk.
        """
        ctx = self.tier.ctx
        next_paycheck = ctx.calendar().span_containing(ctx.as_of + _ONE_DAY)
        if next_paycheck is None:
            return through
        return max(through, next_paycheck.end_date)

    def _priced(
        self, definitions: "list[TransferTemplate]", reach: date,
    ) -> "tuple[_EstimatedPayment, ...]":
        """Return every occurrence of *definitions* through *reach*, priced in date order.

        Args:
            definitions: The card's worked-out payment definitions.
            reach: The last occurrence day to walk.

        Returns:
            The priced occurrences, by dated day and then definition.
        """
        ctx = self.tier.ctx
        occurrences = sorted(
            (
                (template, unwritten)
                for template in definitions
                for unwritten in unwritten_occurrences(
                    template, ctx, through=reach,
                    paychecks=WalkedPaychecks.PROJECTED,
                )
            ),
            key=lambda pair: (_dated_on(pair[1]), pair[0].id),
        )
        beside, debits = _the_rest(self.tier.flows_through(reach), ctx.as_of)
        prices = self.payments.priced_after_the_plan(
            [
                _payment_of(
                    template, unwritten.period,
                    dated_on=_dated_on(unwritten),
                    lands_on=landing_day(_dated_on(unwritten), ctx.as_of),
                    transfer_id=None,
                )
                for template, unwritten in occurrences
            ],
            beside, debits,
        )
        return tuple(
            _EstimatedPayment(template, unwritten, credit)
            for (template, unwritten), credit in zip(occurrences, prices, strict=True)
        )


def _dated_on(unwritten: UnwrittenOccurrence) -> date:
    """Return the day an occurrence's row would be dated: its due date clamped into its paycheck.

    The day a saved row is dated by (:func:`~._cash_plan._planned_day`) and an
    estimated flow attributed to (:attr:`~._cash_estimate.EstimatedFlow
    .attributed_on`), so the payment, the payer's debit and a saved row read
    one day.
    """
    return unwritten.period.attribution_day(unwritten.due_date)


def _the_rest(
    flows: "list[EstimatedFlow]", as_of: date,
) -> "tuple[list[_Credit], list[tuple[date, Decimal]]]":
    """Return the card's other estimated money, in and out, as the rule reads it.

    Money into the card is a credit, held from the day it lands and counted
    by its own date, as :func:`~._card_credits._planned_credits` reads the
    plan's: a payment when a transfer brings it, a refund or a credit when a
    transaction does (ruling plan#4258).  Money out of the card is owed from
    the day it lands.  Each lands where the tier lands it
    (:meth:`~._cash_estimate.EstimatedCashTier.day_nets_through`).

    Args:
        flows: The card's estimated flows, its own payments left out.
        as_of: The read pass's day.

    Returns:
        ``(credits, debits)``: the credits, and each debit as ``(the day it
        lands, its signed amount)``.
    """
    money_in: "list[_Credit]" = []
    debits: "list[tuple[date, Decimal]]" = []
    for flow in flows:
        lands_on = landing_day(flow.attributed_on, as_of)
        if flow.signed > ZERO:
            money_in.append(_Credit(
                dated_on=flow.priced.unwritten.due_date,
                held_from=lands_on,
                amount=flow.signed,
                transfer_id=None,
                is_payment=isinstance(flow.template, TransferTemplate),
            ))
        elif flow.signed < ZERO:
            debits.append((lands_on, flow.signed))
    return money_in, debits


__all__ = ["CardEstimate"]
