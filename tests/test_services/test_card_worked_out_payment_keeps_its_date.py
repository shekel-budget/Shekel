"""A worked-out payment marked Paid on the card's page keeps the day its fold dates it.

Two ways mark it there: a tick on the card's "Has your bank taken these yet?" list
(**credit_card:CC-6**, ruling#3046), and since step#7183 a Yes to the page's own question, which
takes the payment off that list while the card's balance is lower than its records come to.
Both leave the money on the payment's own day and not on the statement's.

**The example** is ``test_card_reconcile_tick_keeps_its_date``'s: $800 dated Jan 3 on a card
closing on the 5th and due on the 27th.  **Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and
Feb 27.**  Checking opens at $1,000.00.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.transfer import Transfer
from app.services import cash_ledger, transfer_service
from app.services.balance_at import BalanceContext
from app.services.cash_anchor_service import answer_for_the_last_balance
from app.services.transfer_service import still_asked
from tests._card_charges import plan_charge
from tests._card_payments import due_date_payment, payday_payoff, payment_due
from tests._card_terms import a_visa
from tests._empty import EMPTY_LIST
from tests._events import HowKnown
from tests._reconcile_ticks import panel_of, sides_of, tick_and_save
from tests._test_helpers import freeze_today, outstanding_set_of
from tests._typed_balances import true_up_card
from tests.test_services.test_card_reconcile_tick_keeps_its_date import (
    _FEB_1,
    _FEB_2,
    _JAN_3,
    _JAN_15,
    _JAN_16,
    _JAN_19,
    _JAN_20,
    _JAN_21,
    _JAN_27,
    _JAN_29,
    _JAN_30,
    _MODULE_TODAY,
    _card_at,
    _checking_at,
)


def _worked_out_offers(statement):
    """Each worked-out payment *statement*'s panel offers: ``(transfer id, (day, figure))``."""
    return [
        (group.settle.key[0], (group.settle.attributed_on, group.settle.amount))
        for group in outstanding_set_of(statement).groups
        if isinstance(group.settle.key, tuple)
    ]


def _the_page_asks(card):
    """The one payment *card*'s page asks about, once its list leaves it out."""
    [asked] = still_asked(card, BalanceContext.build(card.user_id)).asks({})
    return asked


def _say_yes(card, asked):
    """Answer Yes to *asked* on the card's page, with its day and amount as filled in."""
    answer_for_the_last_balance(
        card, cash_ledger.governing_anchor(card.id).anchor_id,
        {asked.transfer_id: replace(
            asked.answer(True), sent_on=asked.yes.sent_on, amount=asked.yes.sent,
        )},
    )


class TestAWorkedOutPaymentIntoTheCard:
    """Marked Paid there, a worked-out payment keeps the day its fold dates it (ruling#3046).

    $800 on the card Jan 3, and the bank takes $500 of the payment.  **Where $300 is typed**
    the balance is $500 lower than the records come to, so the card's page asks about the
    payment, filled in with $500, and its list leaves it out (step#7183).  **Where $800 is
    typed**, since $500 not entered yet was bought too, nothing is unexplained: the list
    offers the payment, and he ticks it with $500 typed.  Either way it is dated its own day.

    **The control** is the statement's day on both accounts (measured on this tree before
    the fix).
    """

    @staticmethod
    def _books(seed_user, card, transfer, days, as_of=_JAN_21):
        """How each side of *transfer* is dated, and both balances at the end of *days*."""
        db.session.expire_all()
        sides = sides_of(transfer)
        return (
            {side: sides[side][:2] for side in sides},
            [_card_at(seed_user, card, day, as_of) for day in days],
            [_checking_at(seed_user, day, as_of) for day in days],
        )

    def _payoff_of_jan_16(self, seed_user, seed_periods, typed):
        """The payoff's card, with *typed* for Jan 20; ``(card, its statement)``."""
        card = a_visa(seed_user)
        payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        true_up_card(card, typed, _JAN_20)
        return card, panel_of(seed_user, card)

    def _row_moved_to_jan_30(self, seed_user, seed_periods, monkeypatch, typed):
        """The Jan 27 scheduled row moved Jan 22 into Jan 30's paycheck, *typed* for Feb 1.

        Moved before that paycheck starts, it takes its first day, Jan 30 (ruling#4823), the
        day its fold dates and prices it by.  The move's day is held, because a move dates
        the row by it; the tick's is the one this directory holds.

        Returns:
            ``(card, its statement, the row)``.
        """
        card = a_visa(seed_user)
        template = due_date_payment(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        row = payment_due(template, _JAN_27)
        freeze_today(monkeypatch, date(2026, 1, 22))
        transfer_service.update_transfer(
            row.id, row.user_id, pay_period_id=seed_periods[2].id,
        )
        db.session.commit()
        freeze_today(monkeypatch, _MODULE_TODAY)
        assert (row.due_date, row.occurs_on) == (_JAN_30, _JAN_27)
        true_up_card(card, typed, _FEB_1)
        return card, panel_of(seed_user, card), row

    def test_the_payoff_row_keeps_its_date(self, seed_user, seed_periods):
        """The Jan 16 payoff row, $800 typed for Jan 20, ticked at $500: dated Jan 16.

        Offered at min(800 owed at the end of Jan 15, 800 left now) = $800.00 by
        Jan 16.  Ticked at $500: the card owes 800 - 500 = $300.00 from Jan 16 and the
        $800.00 typed from Jan 20, and checking is 1,000 - 500 = $500.00 from Jan 16.  The
        control: dated Jan 20, the card owing $800.00 Jan 16-19, interest on money paid,
        and checking $1,000.00 through Jan 19.
        """
        card, statement = self._payoff_of_jan_16(seed_user, seed_periods, "800.00")
        [(transfer_id, offer)] = _worked_out_offers(statement)
        assert offer == (_JAN_16, Decimal("800.00"))

        assert tick_and_save(
            statement, transfers={transfer_id},
            typed={transfer_id: Decimal("500.00")},
        ) == 1
        assert self._books(
            seed_user, card, db.session.get(Transfer, transfer_id),
            (_JAN_15, _JAN_16, _JAN_19, _JAN_20),
        ) == (
            {
                card.id: (_JAN_16, HowKnown.BALANCE),
                seed_user["account"].id: (_JAN_16, HowKnown.WORKED_OUT),
            },
            [
                Decimal("-800.00"), Decimal("-300.00"), Decimal("-300.00"),
                Decimal("-800.00"),
            ],
            [
                Decimal("1000.00"), Decimal("500.00"), Decimal("500.00"),
                Decimal("500.00"),
            ],
        )

    def test_the_payoff_row_the_page_asks_about(self, seed_user, seed_periods):
        """$300 typed for Jan 20 instead: a Yes on the page dates it Jan 16 too.

        800 - 300 = $500.00 is unexplained, under the $800.00 the payment was set to pay, so
        the box holds $500.00, on Jan 16.  The card owes 800 - 500 = $300.00 from Jan 16,
        which the Jan 20 balance states, and checking is 1,000 - 500 = $500.00 from Jan 16.
        He says the day there, where a tick says none.
        """
        card, statement = self._payoff_of_jan_16(seed_user, seed_periods, "300.00")
        assert _worked_out_offers(statement) == EMPTY_LIST
        asked = _the_page_asks(card)
        assert (asked.yes.sent, asked.yes.sent_on) == (Decimal("500.00"), _JAN_16)

        _say_yes(card, asked)
        assert self._books(
            seed_user, card, db.session.get(Transfer, asked.transfer_id),
            (_JAN_15, _JAN_16, _JAN_19, _JAN_20),
        ) == (
            {
                card.id: (_JAN_16, HowKnown.BALANCE),
                seed_user["account"].id: (_JAN_16, HowKnown.OWNER),
            },
            [
                Decimal("-800.00"), Decimal("-300.00"), Decimal("-300.00"),
                Decimal("-300.00"),
            ],
            [
                Decimal("1000.00"), Decimal("500.00"), Decimal("500.00"),
                Decimal("500.00"),
            ],
        )

    def test_one_moved_to_a_later_paycheck_takes_that_paychecks_day(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """The row moved to Jan 30, $800 typed for Feb 1, ticked at $500: dated Jan 30.

        Offered at min(800 on the Jan 5 statement, 800 left now) = $800.00 by Jan 30.  Ticked
        at $500, read Feb 2: the card owes $800.00 on Jan 29, 800 - 500 = $300.00 from
        Jan 30 and the $800.00 typed from Feb 1; checking is $1,000.00 on Jan 29 and $500.00
        from Jan 30.  The controls: offered by Jan 27, the date a move left until
        ruling#4823, a day the fold never used; dated the statement's day, Feb 1, the card
        owing $800.00 on Jan 30.
        """
        card, statement, row = self._row_moved_to_jan_30(
            seed_user, seed_periods, monkeypatch, "800.00",
        )
        assert _worked_out_offers(statement) == [
            (row.id, (_JAN_30, Decimal("800.00"))),
        ]

        assert tick_and_save(
            statement, transfers={row.id}, typed={row.id: Decimal("500.00")},
        ) == 1
        assert self._books(
            seed_user, card, row, (_JAN_29, _JAN_30, _FEB_1), _FEB_2,
        ) == (
            {
                card.id: (_JAN_30, HowKnown.BALANCE),
                seed_user["account"].id: (_JAN_30, HowKnown.WORKED_OUT),
            },
            [Decimal("-800.00"), Decimal("-300.00"), Decimal("-800.00")],
            [Decimal("1000.00"), Decimal("500.00"), Decimal("500.00")],
        )

    def test_one_moved_that_the_page_asks_about(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """$300 typed for Feb 1 instead: a Yes on the page dates it Jan 30 too.

        800 - 300 = $500.00 is unexplained, so the box holds $500.00, on Jan 30.  The card
        owes $800.00 on Jan 29 and 800 - 500 = $300.00 from Jan 30, which the Feb 1 balance
        states; checking is $1,000.00 on Jan 29 and $500.00 from Jan 30.
        """
        card, statement, row = self._row_moved_to_jan_30(
            seed_user, seed_periods, monkeypatch, "300.00",
        )
        assert _worked_out_offers(statement) == EMPTY_LIST
        asked = _the_page_asks(card)
        assert (asked.transfer_id, asked.yes.sent, asked.yes.sent_on) == (
            row.id, Decimal("500.00"), _JAN_30,
        )

        _say_yes(card, asked)
        assert self._books(
            seed_user, card, row, (_JAN_29, _JAN_30, _FEB_1), _FEB_2,
        ) == (
            {
                card.id: (_JAN_30, HowKnown.BALANCE),
                seed_user["account"].id: (_JAN_30, HowKnown.OWNER),
            },
            [Decimal("-800.00"), Decimal("-300.00"), Decimal("-300.00")],
            [Decimal("1000.00"), Decimal("500.00"), Decimal("500.00")],
        )
