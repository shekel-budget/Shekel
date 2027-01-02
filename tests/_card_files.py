"""A card, the bank files brought in for it and the balances typed for it, as a test says them.

For the tests of a card's day the bank has closed (step#7917).  Every day is in January or
February 2026, whose paydays are Jan 2, 16 and 30 and Feb 13 and 27, and every figure is
dollars owed.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.enums import StatusEnum
from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.statement_match import skip_line
from tests._card_charges import groceries_envelope
from tests._card_payments import one_off_payment
from tests._card_terms import a_visa
from tests._events import Event, Match, bought, matched, transferred
from tests._statement_rows import a_bank_line, seed_import
from tests._test_helpers import add_txn, paycheck_holding
from tests._typed_balances import last_balance_typed, true_up_card


def jan(day: int) -> date:
    """The *day* of January 2026."""
    return date(2026, 1, day)


def feb(day: int) -> date:
    """The *day* of February 2026."""
    return date(2026, 2, day)


@dataclass(frozen=True)
class CardWithFiles:
    """A card of the seeded owner's, and what happens to it.  Every act commits.

    Attributes:
        seed_user: The seeded user bundle.
        periods: The owner's saved paychecks.
        card: The card.
    """

    seed_user: dict[str, Any]
    periods: list[Any]
    card: Account

    def pass_at(self, as_of: date = jan(31)) -> BalanceContext:
        """A fresh read pass held at *as_of*."""
        return BalanceContext.build(self.card.user_id, as_of=as_of)

    def owed(self, *days: date, as_of: date = jan(31)) -> list[str]:
        """What the card owes at the end of each of *days*, as one fresh pass reads it."""
        ctx = self.pass_at(as_of)
        return [str(-cash_balance_at(self.card, ctx, day)) for day in days]

    def types(self, owed: str, on: date) -> None:
        """He types *owed* as the card's balance for *on*."""
        true_up_card(self.card, owed, on)

    def charged(self, owed: str) -> None:
        """*owed* charged to the card on Jan 3, before its first file begins."""
        add_txn(
            db.session, self.seed_user, self.periods[0], "Groceries", Decimal(owed),
            status_enum=StatusEnum.DONE, settled_amount=Decimal(owed),
            due_date=jan(3), account=self.card, settled_on=jan(3),
        )
        db.session.commit()

    def bill(self, amount: str, on: date) -> Transaction:
        """A bill of *amount* that lives on the card, dated *on* and not paid."""
        row = add_txn(
            db.session, self.seed_user, paycheck_holding(self.periods, on),
            "Phone", Decimal(amount), due_date=on, account=self.card,
        )
        db.session.commit()
        return row

    def buys(self, *purchases: tuple[str, date]) -> list[Event]:
        """Each ``(amount, the day)`` bought on the card, or given back below zero.

        From one envelope on checking, and none seen to post.
        """
        envelope = groceries_envelope(self.seed_user, self.periods[1], "500.00")
        made = [
            bought(envelope, Decimal(amount), on, account=self.card)
            for amount, on in purchases
        ]
        db.session.commit()
        return made

    def sends(self, amount: str, on: date, *, not_in_the_balance: bool = False) -> Transfer:
        """*amount* sent to the card from checking and marked Paid on *on*.

        *not_in_the_balance* where he says the last balance typed does not have it.
        """
        payment = one_off_payment(self.seed_user, self.card, self.periods[1], amount, on)
        if not_in_the_balance:
            transfer_service.update_transfer(
                payment.id, payment.user_id, balance_answer=transfer_service.BalanceAnswer(
                    last_balance_typed(self.card).id, False,
                ),
            )
        transferred(payment, on=on)
        db.session.commit()
        return payment

    def file(
        self, owed: str | None, *lines: tuple, through: date, begins: date = jan(5),
    ) -> list[BankStatementLine]:
        """Bring in the card's file for *begins* to *through*, and return its lines in order.

        *owed* is what it says at the end of its last day, or ``None`` for one that says
        no balance.  Each line is ``(day, what it moved the card by)``, a purchase negative,
        and for a payment whose line says the day it was sent, that day third.
        """
        statement = seed_import(
            self.card, stated=None if owed is None else str(-Decimal(owed)),
            effective_on=None if owed is None else through,
            period=(begins, through), file_name=f"{begins} to {through}.csv",
        )
        stored = [
            a_bank_line(
                self.seed_user, statement, amount=amount, posted_on=day,
                sequence_in_group=place, transaction_on=sent[0] if sent else None,
            )
            for place, (day, amount, *sent) in enumerate(lines)
        ]
        db.session.commit()
        return stored

    def skips(self, line: BankStatementLine) -> None:
        """He skips *line*."""
        skip_line(line.id, self.card.user_id, self.card.id)
        db.session.commit()

    def types_0_and_30_posts_that_evening(
        self, *, through: date = jan(24), then_types: str | None = None,
    ) -> Match:
        """$0.00 typed for Jan 20, and its file to *through* with a $30.00 bill late that day.

        The bill is matched: the bank's $30.00 of Jan 20 stands where a file closes the day.
        *then_types* is what he types for the day again, once the bill has posted.
        """
        late = self.bill("30.00", jan(20))
        self.types("0.00", jan(20))
        if then_types is not None:
            self.types(then_types, jan(20))
        [line] = self.file("30.00", (jan(20), "-30.00"), through=through)
        return answered(line, late)

    def types_600_with_200_sent_and_30_posts_that_evening(self) -> None:
        """$800.00 owed, $200.00 sent Jan 17, $600.00 typed for it, and a $30.00 bill late.

        Both are matched in the file of Jan 21: the bill's line is of Jan 17, and the
        payment's of Jan 19, saying it was sent on the 17th.
        """
        self.charged("800.00")
        payment, bill = self.sends("200.00", jan(17)), self.bill("30.00", jan(17))
        self.types("600.00", jan(17))
        late, paid_in = self.file(
            "630.00", (jan(17), "-30.00"), (jan(19), "200.00", jan(17)), through=jan(21),
        )
        answered(paid_in, payment)
        answered(late, bill)


def visa_with_files(seed_user: dict[str, Any], periods: list[Any]) -> CardWithFiles:
    """A Visa owing nothing, its books open before every day here, committed."""
    card = a_visa(seed_user)
    db.session.commit()
    return CardWithFiles(seed_user, periods, card)


def answered(line: BankStatementLine, *what: Any) -> Match:
    """Match *line* to *what* (:func:`tests._events.matched`), committed."""
    match = matched(line, *what)
    db.session.commit()
    return match
