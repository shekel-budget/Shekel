"""Balance-at-T seam -- one payment into a card, priced off what the card owes.

Plan step ``credit_card:CC-6``, rulings **R-CC22** and ruling#2666.  The card payment
rule, worked: :class:`_CardPricing` prices a payment (:meth:`_CardPricing.answer`), a
run of them in date order (:meth:`_CardPricing.in_date_order`), what is left of a
statement at a day's end and what was left by its due date.  The rule itself, and why
each day is the one it reads, is :mod:`._card_payment`'s module docstring.

**It holds no price.**  Every method takes the payments already priced, so the walk
that prices a card's payments and closes one after another (:mod:`._card_walk`) and
every reader after it (:class:`~._card_payment.CardPayments`) price by one body.  The
walk hands it each close's interest as it is worked out (:meth:`_CardPricing.charged`).

**Past the last saved paycheck it is the same card** (:mod:`._card_estimate`), with the
estimate's payments, purchases and other money joined to it
(:meth:`_CardPricing.past_the_plan`), so a payment and a close there are worked out as
a saved paycheck's are.

**A module of its own since task#6676**, its code moved from :mod:`._card_payment`,
which stood at 987 lines against the 1,000-line ceiling when the card's interest joined
the walk.  The dependency runs one way: :mod:`._card_payment` imports this and this
imports nothing of it.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import takewhile

from app.enums import CardPaymentModeEnum
from app.models.transfer import Transfer
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.unpaid_item import key_of

from ._card_charges import CardCharge
from ._card_credits import _counted_after, _Credit, _money_coming, _payments_apart
from ._card_owed import InterestCharge, _CardOwed
from ._card_payment_rule import (
    _MODE_RULES,
    _Answer,
    _asked_of,
    _CardTerms,
    _end_of_the_statement,
    _FiledAt,
    _Payment,
    _payment_of,
    _PricedPayment,
)
from ._card_rows_known import rows_known_by
from ._cash_plan import _CashPlan

_ONE_DAY = timedelta(days=1)
_ZERO_MONEY = Decimal("0.00")


def row_payment(
    xfer: Transfer, calendar: PayCalendar, *, dated_on: date, lands_on: date,
) -> _Payment:
    """Return the payment one worked-out row is, as the rule reads it.

    Args:
        xfer: The row, whose definition names the mode and the repeat.
        calendar: The owner's pay calendar.
        dated_on: The row's dated day.
        lands_on: The day it joins the card's running total.

    Returns:
        The :class:`~._card_payment_rule._Payment`
        (:func:`~._card_payment_rule._payment_of`), read off the row's definition and
        the paycheck it is filed in.

    Raises:
        RuntimeError: The row names a pay period *calendar* does not hold.
    """
    return _payment_of(
        xfer.template,
        _FiledAt(calendar.require_period(FiledRow.for_row(xfer)), xfer.place_in_line),
        dated_on=dated_on, lands_on=lands_on, item_key=key_of(xfer),
    )


def planned_payments(plan: _CashPlan) -> "tuple[_Payment, ...]":
    """Return the plan's worked-out payments, in the order they are priced.

    Args:
        plan: The card's plan.

    Returns:
        One each, by its dated day, two of one day in the plan's own order, which is
        by row id; none off a card.
    """
    return tuple(
        _payment_of(
            row.side.item.definition,
            _FiledAt(row.side.item.paychecks.planned_for, row.side.item.place_in_line),
            dated_on=row.dated_on, lands_on=row.lands_on, item_key=row.side.item.key,
        )
        for row in sorted(plan.worked_out, key=lambda row: row.dated_on)
    )


@dataclass(frozen=True)
class _CardPricing:
    """The card payment rule over one card's books.

    Attributes:
        terms: The card's terms, read only if a mode asks, and shared with its
            cash back (:class:`~._card_payment_rule._CardTerms`).
        plan: Its plan.
        calendar: The owner's pay calendar.
        owed: What the card owes by day, before its worked-out payments, with the
            interest charged so far.
        payments: Its worked-out payments, in the order they are priced: the plan's
            rows (:func:`planned_payments`), then the estimate's.
        bought: Every charge on it (:class:`~._card_charges.CardCharge`), which a
            close's interest accrues new purchases from.
    """

    terms: _CardTerms
    plan: _CashPlan
    calendar: PayCalendar
    owed: _CardOwed
    payments: "tuple[_Payment, ...]"
    bought: "tuple[CardCharge, ...]"

    def charged(self, charge: InterestCharge) -> "_CardPricing":
        """Return the same card once *charge*, dated after every one it holds, is on it."""
        return replace(
            self, owed=replace(self.owed, charges=(*self.owed.charges, charge)),
        )

    def past_the_plan(
        self,
        payments: "Iterable[_Payment]",
        bought: "Iterable[CardCharge]",
        owed: _CardOwed,
    ) -> "_CardPricing":
        """Return the same card with what the estimate brings it (:mod:`._card_estimate`).

        Args:
            payments: Its worked-out payments past the last saved paycheck, in date
                order, each dated after every one it holds.
            bought: The charges on it there.
            owed: What it owes with the estimate's other money on it
                (:meth:`~._card_owed._CardOwed.past_the_plan`).

        Returns:
            The card.
        """
        return replace(
            self, owed=owed,
            payments=(*self.payments, *payments), bought=(*self.bought, *bought),
        )

    def payments_dated_by(self, day: date) -> "list[_Payment]":
        """Return the worked-out payments dated by *day*, in the order they are priced."""
        return list(takewhile(lambda payment: payment.dated_on <= day, self.payments))

    def in_date_order(
        self, payments: "Sequence[_Payment]", beside: "list[_Credit]",
    ) -> "list[_PricedPayment]":
        """Return *payments* priced in their order, each joining what the next one reads.

        The one loop (:mod:`._card_payment`'s date order).

        Args:
            payments: Worked-out payments, in date order.
            beside: Money every payment reads besides the ones priced here, as it
                reads the plan's own: held from its landing day, counted by its
                date.  The payments dated before them already priced, or money
                planned beside the plan
                (:meth:`~._card_payment.CardPayments.choices_toward`).

        Returns:
            Each payment priced, in *payments*' order.
        """
        priced: "list[_PricedPayment]" = []
        for payment in payments:
            answer = self.answer(
                payment, [*(each.credit for each in priced), *beside],
            )
            priced.append(_PricedPayment(
                credit=_Credit(
                    dated_on=payment.dated_on,
                    held_from=payment.lands_on,
                    amount=answer.price,
                    item_key=payment.item_key,
                    is_payment=True,
                    recorded=False,
                ),
                credits_through=answer.credits_through,
                balance_on=answer.balance_on,
                restated_on=self.owed.last_true_up(answer.balance_on),
            ))
        return priced

    def price(self, payment: _Payment, priced: "list[_Credit]") -> Decimal:
        """Return what one payment is priced at in the plan (:meth:`answer`).

        Args:
            payment: The payment.
            priced: As for :meth:`answer`.

        Returns:
            The price, never negative.

        Raises:
            AmountUnresolvable: See :meth:`answer`.
        """
        return self.answer(payment, priced).price

    def answer(self, payment: _Payment, priced: "list[_Credit]") -> _Answer:
        """Return ``max(0, min(A - X, what is left))`` for one payment.

        :mod:`._card_payment`'s rule, its module docstring.

        Args:
            payment: The payment.
            priced: The worked-out payments the rule may already count, and any
                money planned beside the plan (:meth:`in_date_order`): each is
                held from its landing day and counted by its date.

        Returns:
            The :class:`~._card_payment_rule._Answer`: the price, how far the side
            that set it counted the money that is no payment, and the day whose
            balance it read.

        Raises:
            AmountUnresolvable: A mode that reads a statement, on a card with
                no terms.
        """
        rule = _MODE_RULES[payment.mode]
        valued_on = rule.valued_on(payment.on_paydays, payment.dated_on, self.terms)
        others = self.owed.others_than(payment.item_key, priced)
        if payment.by_arrival:
            others = [credit.as_arrived() for credit in others]
        owed_then = self.owed.owed_by_date(
            payment.item_key, valued_on, others, priced,
        )
        asked = rule.figure(owed_then, valued_on, self.terms) - _counted_after(
            _payments_apart(others)[0] if rule.payments_only else others,
            valued_on, payment.counts_to,
        )

        before_landing = payment.lands_on - _ONE_DAY
        left_through = max(payment.counts_to, before_landing)
        if rule.pays_a_statement:
            left_from = valued_on
            left_now = self.owed.left_of_statement(
                owed_then, others, valued_on,
                paid_through=left_through, stated_through=before_landing,
            )
        else:
            left_from = max(valued_on, self.owed.last_true_up(before_landing))
            left_now = self.owed.owed_without(
                payment.item_key, left_from, priced,
            ) - _money_coming(others, left_from, left_through)
        if left_now < asked:
            return _Answer(max(_ZERO_MONEY, left_now), left_through, left_from)
        return _Answer(
            max(_ZERO_MONEY, asked),
            valued_on if rule.payments_only else payment.counts_to,
            valued_on,
        )

    def rows_known_by(
        self, day: date, closes: date, priced: "list[_Credit]",
    ) -> "list[_Credit]":
        """Return the worked-out rows, those dated by *day* as the end of it knew them.

        What each counts for is :func:`~._card_rows_known.rows_known_by`'s to
        say; this prices them for it as *day* knew them.  Each lands the day
        after, so it reads no true-up and no money after *day*
        (:func:`_known_by`).

        Args:
            day: The day: a due date that has passed, or a day of a cycle.
            closes: The close of the statement it is asked about, by *day*.
            priced: The worked-out rows at their price now, every one dated by
                *day* among them.

        Returns:
            One credit per row of *priced*.
        """
        return rows_known_by(
            day, closes, priced, self.owed,
            lambda: [
                each.credit for each in self.in_date_order(
                    [
                        _known_by(payment, day)
                        for payment in self.payments_dated_by(day)
                    ],
                    [],
                )
            ],
        )

    def left_of_statement(
        self, closes: date, day: date, priced: "list[_Credit]", *, stated_through: date,
    ) -> Decimal:
        """Return what is left at the end of *day* of the statement that closed on *closes*.

        What a cycle's interest accrues on (:mod:`._card_interest`), by the one
        spelling the payment rule reads
        (:meth:`~._card_owed._CardOwed.left_of_statement`), each payment counted
        as what was left at a due date that has passed counts it: from the day it
        arrived (:meth:`~._card_credits._Credit.as_arrived`), and one nobody has
        marked as *day* knew it (:meth:`rows_known_by`).

        Args:
            closes: A close date of the card's.
            day: The day, on or after it.
            priced: The worked-out rows at their price now, every one dated by
                *day* among them.
            stated_through: The last day a balance update can be dated and count:
                *day*, or the day before it
                (:meth:`~._card_interest._AtTheClose.updates_read_through`).

        Returns:
            What is left, negative where more than the statement has gone, which
            is off what has been bought since.
        """
        known = self.rows_known_by(day, closes, priced)
        others = [
            credit.as_arrived() for credit in self.owed.others_than(None, known)
        ]
        return self.owed.left_of_statement(
            self.owed.owed_by_date(None, closes, others, known),
            others, closes, paid_through=day, stated_through=stated_through,
        )

    def rows_by_the_due_date(
        self, due_on: date, on: date, priced: "list[_Credit]",
    ) -> "list[_Credit]":
        """Return the worked-out rows as the end of *due_on* knew them, once it has passed.

        Asked about the statement a payment dated *due_on* pays
        (:func:`~._card_payment_rule._end_of_the_statement`), whose money
        :meth:`left_by_the_due_date` says was left.

        Args:
            due_on: A due date of the card's.
            on: The pass's day.
            priced: The worked-out rows at their price now, every one dated by
                *due_on* among them.

        Returns:
            :meth:`rows_known_by`'s where *on* is after *due_on*; *priced* itself
            before, when the plan's own prices say what will have been paid.
        """
        if on <= due_on:
            return priced
        return self.rows_known_by(
            due_on, _end_of_the_statement(False, due_on, self.terms), priced,
        )

    def left_by_the_due_date(
        self,
        mode: CardPaymentModeEnum,
        due_on: date,
        on: date,
        by_then: "list[_Credit]",
    ) -> Decimal:
        """Return what was left to pay by the end of *due_on*, in one amount.

        ruling#5785: the rule asked of a payment dated *due_on*, read on the earlier
        of the pass's day and *due_on*.  Once that has passed, the payment lands the
        day after it, so a true-up dated by then is read, and money that arrived
        later is not.

        Args:
            mode: The amount.
            due_on: A due date of the card's.
            on: The pass's day.
            by_then: The worked-out rows as that day knew them
                (:meth:`rows_by_the_due_date`).

        Returns:
            The figure, never negative.
        """
        asked = _asked_of(due_on, min(on, due_on), by_arrival=on > due_on)
        return self.price(asked[mode], by_then)


def _known_by(payment: _Payment, day: date) -> _Payment:
    """Return *payment*, dated by *day*, as the end of *day* knew it: landing the day after.

    Args:
        payment: A worked-out payment dated by *day*.
        day: The day.

    Returns:
        The :class:`~._card_payment_rule._Payment`, counting money dated by *day* alone.
    """
    return replace(
        payment, lands_on=day + _ONE_DAY, counts_to=min(payment.counts_to, day),
    )
