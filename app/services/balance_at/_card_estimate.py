"""Balance-at-T seam -- a card's worked-out payments past the last saved paycheck.

task#4526, ruling#3930 (past the last saved paycheck each
occurrence is priced the way its row would be) and ruling#4547 (a card's
payments are one walk on its own balance).  A card's worked-out payment is
priced off what the card owes, and each priced payment joins what the next
one reads (:mod:`._card_payment`), so no leaf can price one occurrence of it
alone: ``cash_ledger.definition_cash_by_row`` refuses it by name.  Past the last
saved paycheck no row exists for the plan to price, so the card's fold goes on
pricing here, by the same rule and the same loop
(:meth:`~._card_payment.CardPayments.priced_after_the_plan`).

**One walk on the card's own balance.**  Saved rows first, as the plan
prices them, then each occurrence the payment's definition owes on a
projected paycheck that no row answers, in date order, each joining what the
next one reads.  An occurrence is placed and dated by the pass's one walk of
every definition the owner has
(:func:`~._owner_definitions.owed_past_the_schedule`), a repeat
on each statement's due date through the card's due dates the pass attaches
(task#2787), and it is the payment one builder makes of a row too
(:func:`~._card_payment_rule._payment_of`).  It reads the card's running
total extended by the card's own ESTIMATED tier (:mod:`._cash_estimate`): a
bill on the card past the last saved paycheck is owed from the day it lands,
and money into the card there (a fixed payment, a recurring credit) is held
from the day it lands and counted by its date, as the plan's is
(:func:`~._card_credits._planned_credits`).  Each redemption the card makes
by itself there is a credit too, one no definition brings
(:meth:`~._card_rewards.RewardsWalk.past_the_books`, task#5579).  The tier
holds neither those nor the card's own payments
(:meth:`~._cash_estimate.EstimatedCashTier.card_payment_definitions`), so the
card's fold adds both (:meth:`~._cash_fold.AssembledCashFold.through`).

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
figures, and a what-if fold of the card (a paid bill's left-in-credit line) holds a walk
of its own, priced off its own balance.

**A statement's warning reads the walk too** (ruling#4546 and
ruling#4556): it names the first payment into the card after the statement's
due date, saved or estimated, at the figure the card's balance takes in
(:meth:`CardEstimate.payments_after`).  Past the last saved paycheck it reads
as far as the payment's first day there and the money that payment counts,
and no further: that payment is worked out from a balance holding what is
still unpaid of the statement, less that money, so where neither pays
anything nothing is left of the statement, and no later payment pays it.
A Jan 27 statement short, Jan 16's payoff
cancelled, the last saved paycheck ending Jan 29: the estimated Jan 30 payday
is named at the $800.00 it pays, and with $800 sent monthly from Feb 2 it
pays $0.00 and Feb 2's $800.00 is named, as it would be were that paycheck
saved.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import dropwhile
from typing import NamedTuple

from app.models.transfer_template import TransferTemplate
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import ResolvedRecurrence, occurrences
from app.utils.dates import CALENDAR_DATE_MAX
from app.utils.money import ZERO
from app.utils.plan_landing import landing_day

from ._card_credits import _Credit
from ._card_payment import CardPayments
from ._card_payment_rule import _payment_of
from ._card_rewards import RewardsWalk
from ._cash_estimate import (
    EstimatedCashTier,
    EstimatedFlow,
    PricedOccurrence,
    past_the_last_saved_paycheck,
)
from ._definition_walk import UnwrittenOccurrence
from ._owner_definitions import owed_past_the_schedule

_ONE_DAY = timedelta(days=1)


class _EstimatedPayment(NamedTuple):
    """One occurrence of a card's payment past the last saved paycheck, priced.

    Attributes:
        template: The payment's definition.
        unwritten: The occurrence, the paycheck its row would live in, and
            the day its row would be due.
        credit: What it brings the card: its dated day, the day it lands
            and its price.
        counts_to: The last day money can carry and still shrink it
            (:attr:`~._card_payment_rule._Payment.counts_to`): its paycheck's
            end for a payment each payday, its own day for one on the due
            dates.  How far a statement's warning reads the walk past the
            first of them (:meth:`CardEstimate.payments_after`).
    """

    template: TransferTemplate
    unwritten: UnwrittenOccurrence
    credit: _Credit
    counts_to: date


@dataclass(frozen=True)
class _Walked:
    """A card's payments past the last saved paycheck, priced through one day.

    Attributes:
        through: The last occurrence day the walk covered.
        payments: Every occurrence through it, in the order priced.
        beside: The estimate's other money into the card through it, which
            the payments read: a payment where a transfer brings it, a refund
            or a credit where a transaction does (:func:`_the_rest`), and each
            automatic redemption, which is no payment
            (:meth:`~._card_rewards.AutomaticRedemption.as_credit`).
    """

    through: date
    payments: "tuple[_EstimatedPayment, ...]"
    beside: "tuple[_Credit, ...]"


class CardEstimate:
    """One card's worked-out payments past the last saved paycheck, as far as a reader asks.

    Held by the card's :class:`~._cash_fold.AssembledCashFold`
    (:attr:`~._cash_fold.AssembledCashFold.card_estimate`), whose running
    total it extends.  On an account with no worked-out payment into it,
    every answer is empty and nothing is walked.

    Attributes:
        payments: The card's payments as the plan prices them, and the rule.
        tier: The card's ESTIMATED tier, which leaves these payments out.
        rewards: The card's cash back walk, whose automatic redemptions past
            the last saved paycheck the payments read as credits that are no
            payment (task#5579), as the plan's rows read those in the plan
            (:attr:`~._card_payment.CardPayments.redemptions`).
    """

    def __init__(
        self, payments: CardPayments, tier: EstimatedCashTier, rewards: RewardsWalk,
    ) -> None:
        """Bind the walk to the card's priced plan, its estimated tier and its cash back.

        Args:
            payments: The fold's :class:`~._card_payment.CardPayments`.
            tier: The fold's :class:`~._cash_estimate.EstimatedCashTier`,
                bound to the same card and read pass.
            rewards: The fold's :class:`~._card_rewards.RewardsWalk`, built
                from the same walk, plan and tier.
        """
        self.payments = payments
        self.tier = tier
        self.rewards = rewards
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

    def payments_after(self, day: date) -> "list[_Credit]":
        """Return the estimate's payments into the card after *day*, as far as a warning reads.

        A statement's next payment, saved or estimated (ruling#4546 and
        ruling#4556, the module docstring): the card's own payments and the
        estimate's other transfers into it, each at the figure the card's
        running total takes in, a refund or a credit being no payment
        (ruling#4258).  Read through the first payment past the last saved
        paycheck and the money that payment counts
        (:attr:`_EstimatedPayment.counts_to`), and no further, whatever
        *day* is: the caller reads its saved payments to the last saved
        paycheck, so these go on from them as one list.

        Args:
            day: A statement's due date.

        Returns:
            The payments dated after *day* and by that last day, in no set
            order; ``[]`` for a card with no worked-out payment, or one whose
            payment never falls past the last saved paycheck.

        Raises:
            AmountUnresolvable: See :meth:`_walked`.
        """
        first = self._first_day_past_the_plan()
        if first is None:
            return []
        walked = self._walked(first)
        if not walked.payments:
            return []
        read_to = walked.payments[0].counts_to
        return [
            credit
            for credit in (
                *(payment.credit for payment in walked.payments), *walked.beside,
            )
            if credit.is_payment and day < credit.dated_on <= read_to
        ]

    def _first_day_past_the_plan(self) -> "date | None":
        """Return the first day the card's payment falls on past the last saved paycheck.

        Its repeat's first occurrence there (:func:`_first_occurrence_after`),
        which is how far the walk pricing it must run.  A payment each payday
        falls on a payday, whose paycheck is its own, and one on each
        statement's due date is funded by the paycheck holding that date
        (:func:`~app.services.recurrence.follows_card_due_dates`), so an
        occurrence after the last saved paycheck's end is on a projected
        paycheck and one by it on a saved one.

        Returns:
            The earliest such day among the card's worked-out payments;
            ``None`` with none, or for an owner with no saved paycheck.
        """
        ctx = self.tier.ctx
        calendar = ctx.calendar()
        horizon = calendar.horizon()
        if horizon is None:
            return None
        return min(
            (
                first
                for first in (
                    _first_occurrence_after(
                        ctx.resolved_recurrence_of(template.recurrence_rule),
                        calendar, horizon,
                    )
                    for template in self.tier.card_payment_definitions()
                )
                if first is not None
            ),
            default=None,
        )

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
        for payment in self._walked(last_day).payments:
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
                self.payments.terms.card_id, payment.template,
                PricedOccurrence(payment.unwritten, payment.credit.amount),
                is_income=True,
            )
            for payment in self._walked(last_day).payments
        ]
        return [flow for flow in flows if flow.attributed_on <= last_day]

    def _walked(self, through: date) -> _Walked:
        """Return the card's payments through *through*, walking and pricing at most once a reach.

        A walk held through a later day answers; one asked past it walks again
        to the new day and replaces it.  **A walk is a prefix of any longer
        one**, which is what lets one walk answer every shorter ask: a
        payment's price reads balances no later than the day before it lands
        and money dated no later than the later of its paycheck's end and the
        pass's day, and a walk always runs to a paycheck's end no earlier than
        either (:meth:`_reach`), so it reads nothing a longer walk adds.

        Args:
            through: The last day the reader needs an occurrence on, past
                the last saved paycheck.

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
        self._held = (
            self._priced(definitions, reach) if definitions
            else _Walked(through=reach, payments=(), beside=())
        )
        return self._held

    def _reach(self, through: date) -> date:
        """Return how far a walk asked for *through* must run to price what it holds.

        The end of the paycheck holding *through*, the tier's own reach
        (:meth:`~._cash_estimate.EstimatedCashTier.flows_through`), because a
        payment each payday counts money dated anywhere in its paycheck: a
        redemption the day after a payday shrinks that payday's payment.  On a
        pass dated past the last saved paycheck, at least the end of the
        paycheck holding the day after it: an occurrence dated by the pass's
        day lands that next day (ruling R-G) and reads money dated by the
        pass's day.  Inside the saved schedule that paycheck is saved, and
        *through*, past it, is later.

        Args:
            through: The last day the reader needs an occurrence on.

        Returns:
            The last occurrence day to walk.
        """
        ctx = self.tier.ctx
        return ctx.calendar().span_containing(
            max(through, ctx.as_of + _ONE_DAY),
        ).end_date

    def _priced(
        self, definitions: "list[TransferTemplate]", reach: date,
    ) -> _Walked:
        """Return every occurrence of *definitions* through *reach*, priced in date order.

        Args:
            definitions: The card's worked-out payment definitions.
            reach: The last occurrence day to walk.

        Returns:
            The :class:`_Walked`: the priced occurrences, by dated day and
            then definition, and the estimate's other money into the card
            they read, the card's automatic redemptions past the last saved
            paycheck through *reach* among it.
        """
        ctx = self.tier.ctx
        placed = sorted(
            (
                (template, unwritten)
                for template in definitions
                for unwritten in owed_past_the_schedule(template, ctx, through=reach)
            ),
            key=lambda pair: (_dated_on(pair[1]), pair[0].id),
        )
        beside, debits = _the_rest(self.tier.flows_through(reach), ctx.as_of)
        beside.extend(
            redemption.as_credit()
            for redemption in self.rewards.past_the_books(reach)
        )
        payments = [
            _payment_of(
                template, unwritten.period,
                dated_on=_dated_on(unwritten),
                lands_on=landing_day(_dated_on(unwritten), ctx.as_of),
                transfer_id=None,
            )
            for template, unwritten in placed
        ]
        prices = self.payments.priced_after_the_plan(payments, beside, debits)
        return _Walked(
            through=reach,
            payments=tuple(
                _EstimatedPayment(template, unwritten, credit, payment.counts_to)
                for (template, unwritten), payment, credit in zip(
                    placed, payments, prices, strict=True,
                )
            ),
            beside=tuple(beside),
        )


def _first_occurrence_after(
    resolved: ResolvedRecurrence | None, calendar: PayCalendar, day: date,
) -> "date | None":
    """Return a repeat's first occurrence after *day*, from the repeat itself.

    The occurrence engine's own walk
    (:func:`~app.services.recurrence.occurrences`), taken one date at a time
    to the first past *day*, so a repeat that has ended answers ``None``
    rather than walking on.

    Args:
        resolved: The repeat, as the read pass resolves it
            (:meth:`~._context.BalanceContext.resolved_recurrence_of`), its
            card's due dates attached; ``None`` for an owner with no pay
            periods.
        calendar: The owner's pay calendar.
        day: The day the occurrence must be after.

    Returns:
        The occurrence, or ``None`` with none.
    """
    if resolved is None:
        return None
    first = next(
        dropwhile(
            lambda occurrence: occurrence.day <= day,
            occurrences(resolved, calendar, through=CALENDAR_DATE_MAX),
        ),
        None,
    )
    return None if first is None else first.day


def _dated_on(unwritten: UnwrittenOccurrence) -> date:
    """Return the day an occurrence's row would be dated: the due date it would carry.

    The day a saved row of the card's is dated by, its own date
    (:func:`~._cash_plan.dated_on_a_card`, ruling#4823), so an occurrence
    and a saved row read one day.  Its paycheck always holds it
    (:func:`~app.services.recurrence._row_day.date_row`: a cadence funded by
    the paycheck containing its date is due on it, every other on its
    paycheck's payday), so the payer's debit, attributed to its paycheck's
    clamp of it (:attr:`~._cash_estimate.EstimatedFlow.attributed_on`), reads
    that day too.  It read that clamp until task#4588, the saved row's
    old dating, which never moved one.
    """
    return unwritten.due_date


def _the_rest(
    flows: "list[EstimatedFlow]", as_of: date,
) -> "tuple[list[_Credit], list[tuple[date, Decimal]]]":
    """Return the card's other estimated money, in and out, as the rule reads it.

    Money into the card is a credit, held from the day it lands and counted
    by its own date, as :func:`~._card_credits._planned_credits` reads the
    plan's: a payment when a transfer brings it, a refund or a credit when a
    transaction does (ruling#4258).  Money out of the card is owed from
    the day it lands.  Each lands where the tier lands it
    (:meth:`~._cash_estimate.EstimatedFlow.lands_on`).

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
        lands_on = flow.lands_on(as_of)
        if flow.signed > ZERO:
            money_in.append(_Credit(
                dated_on=flow.priced.unwritten.due_date,
                held_from=lands_on,
                amount=flow.signed,
                transfer_id=None,
                is_payment=isinstance(flow.template, TransferTemplate),
                recorded=False,
            ))
        elif flow.signed < ZERO:
            debits.append((lands_on, flow.signed))
    return money_in, debits


__all__ = ["CardEstimate"]
