"""Balance-at-T seam -- what a card owes at the end of a day, as its payment rule reads it.

Plan step ``credit_card:CC-6``, ruling **R-CC22**.  The rule prices a worked-out
payment off what the card owes on a day (:mod:`._card_payment`'s A and B), read
off the card's running total WITHOUT its worked-out rows: each row already priced
is laid on top, the payment's own recorded money is taken back out, and money dated
by the day and not yet held is taken off.  :class:`_CardOwed` is those readings,
the last day the balance was stated, which says which day B is read on for
everything on the card, and what is left of a statement, which the rule and the
interest a cycle is charged (:mod:`._card_interest`) both read.
Which day each amount reads, and why, is :mod:`._card_payment`'s module docstring.

**A module of its own since task#6595**, a pure move: :mod:`._card_payment` stood
at 995 lines against the 1,000-line ceiling.  The dependency runs one way:
:mod:`._card_payment` imports this, and this imports nothing of it.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.cash_ledger import CashLedgerWalk
from app.services.liability_sign import owed
from app.utils.money import ZERO

from ._assertions import CashAnchorCorrection
from ._card_credits import _counted_after, _Credit, _is_own, _money_coming
from ._fold import sample_cumulative
from ._statements_due import moved_by_true_ups


@dataclass(frozen=True)
class _CardOwed:
    """What one card owes, by day, before its worked-out rows and with those priced so far.

    Attributes:
        walk: The card's walk: the running total's seed, and the days its
            balance was stated for.
        steps: Its running total's steps, before any worked-out row
            (:attr:`~._card_payment.CardPayments.steps`).
        others: Every credit into it that is not a worked-out row of the plan.
        corrections: Its true-ups' corrections
            (:attr:`~._card_payment.CardPayments.corrections`).
    """

    walk: CashLedgerWalk
    steps: "list[tuple[date, Decimal]]"
    others: "list[_Credit]"
    corrections: "list[CashAnchorCorrection]"

    def last_true_up(self, day: date) -> date:
        """Return the last day the card's balance was stated, by *day*.

        Args:
            day: The latest day it can be.

        Returns:
            That day, the account's first statement among them, on the day it
            was stated for (never ``budget.account_openings``' day, which a
            restated opening moves); ``date.min`` with none.
        """
        return max(
            (
                fact.observed_on.civil for fact in self.walk.anchor_facts
                if fact.observed_on.civil <= day
            ),
            default=date.min,
        )

    def owed_without(
        self,
        own: "int | None",
        day: date,
        priced: "list[_Credit]",
        debits: "Sequence[tuple[date, Decimal]]",
    ) -> Decimal:
        """Return what the card owes at the end of *day*, a payment's own money out.

        The running total before the worked-out rows (:attr:`steps`),
        then the rows already priced and the money the total does not hold.

        Args:
            own: The payment's :attr:`~._card_payment_rule._Payment.transfer_id`, whose recorded
                money is taken back out.
            day: The day.
            priced: The worked-out rows already priced.
            debits: Money out of the card the running total does not hold,
                each ``(the day it lands, its signed amount)``.

        Returns:
            What is owed, negative for a card in credit.
        """
        before_the_rows = sample_cumulative(
            self.walk.opening.opening_equity, self.steps, [day],
        )[day]
        held = before_the_rows + sum(
            (
                credit.amount for credit in priced
                if credit.held_from <= day
            ),
            ZERO,
        ) + sum((amount for lands_on, amount in debits if lands_on <= day), ZERO)
        own_money_inside = sum(
            (
                credit.amount for credit in self.others
                if _is_own(credit, own) and credit.held_from <= day
            ),
            ZERO,
        )
        return owed(held) + own_money_inside

    def others_than(
        self, own: "int | None", priced: "list[_Credit]",
    ) -> "list[_Credit]":
        """Return every credit a payment may count: all but its own money.

        Args:
            own: The payment's :attr:`~._card_payment_rule._Payment.transfer_id`.
            priced: The worked-out rows already priced.

        Returns:
            The credits.
        """
        return [
            credit for credit in self.others + priced
            if not _is_own(credit, own)
        ]

    def owed_by_date(
        self,
        own: "int | None",
        day: date,
        others: "list[_Credit]",
        priced: "list[_Credit]",
        debits: "Sequence[tuple[date, Decimal]]",
    ) -> Decimal:
        """Return what the card owes on the rule's day, by date: A before its figure.

        What :meth:`owed_without` holds at the end of *day*, less the money
        dated by then that it does not hold yet (:mod:`._card_payment`'s A).

        Args:
            own: The payment's :attr:`~._card_payment_rule._Payment.transfer_id`.
            day: The rule's day.
            others: The credits the payment may count (:meth:`others_than`).
            priced: The worked-out rows already priced.
            debits: See :meth:`owed_without`.

        Returns:
            What is owed, negative for a card in credit.
        """
        return self.owed_without(own, day, priced, debits) - _money_coming(
            others, day, day,
        )

    def left_of_statement(
        self,
        held: Decimal,
        others: "list[_Credit]",
        closes: date,
        *,
        paid_through: date,
        stated_through: date,
    ) -> Decimal:
        """Return what is left of the statement closing on *closes*.

        ``held - money in since, dated by paid_through + min(0, moved)``, where
        ``moved`` is what the true-ups dated after the close, by
        *stated_through*, moved what is owed by, added up (ruling#4178).  **The one
        spelling of it** (step#6524): a payment of the statement, the ceiling of
        its minimum and the interest a cycle is charged read this.  A purchase
        recorded since the close is in none of its terms, being a later
        statement's to pay (ruling#2888); and a net rise by the true-ups is one
        nobody recorded, so it counts for nothing here.  A rise after a drop
        takes back as much of the drop, a typo put right and a purchase nobody
        recorded reading alike (:mod:`._card_payment`'s docstring).

        Args:
            held: What the statement held (:meth:`owed_by_date` on its close).
            others: The credits that can pay it.
            closes: Its close.
            paid_through: The last day a credit can carry and count.
            stated_through: The last day a true-up can be dated and count.

        Returns:
            What is left, negative where more than the statement has gone.
        """
        moved = moved_by_true_ups(self.corrections, closes, stated_through)
        return held - _counted_after(others, closes, paid_through) + min(ZERO, moved)
