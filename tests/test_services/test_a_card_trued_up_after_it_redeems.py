"""
Shekel Budget App -- a card's balance typed after it redeemed its cash back by itself (step#1038)

task#6167.  A card that redeems by itself does so on its own day, whether or not
anybody has recorded it, and the balance on its site is net of it from then on.  So
a balance typed after that day holds the redemption, and nothing takes it off what
the card owes a second time.  *Until this task one not recorded was dated the
reader's tomorrow, after every true-up: a card trued up to $1,225.00 paid
$1,200.00.*  Every figure is computed by hand in the task's Decision or in the test
that asserts it, and every figure is invented: none is the owner's.

**The one card** is :mod:`tests.test_services.test_card_rewards`': a Visa holding
$3.00 of cash back when its books open Jan 1 2026, earning 2.00% from Feb 1 and
redeeming $25.00 by itself the day after its cash back reaches $25.00; it closes on
the 5th and falls due on the 27th, its minimum the greater of 2% and $25.00.  So
$1,250.00 posted Feb 3 takes it to $28.00, and it redeems $25.00 on Feb 4.  **Paydays
are Jan 30, Feb 13, Feb 27 2026 and every 14 days on**, and each read is on Feb 10
unless a test says otherwise.

* :class:`TestEverythingOnTheCard` -- what is owed, the next payment and the cash
  back, case by case.
* :class:`TestAPaymentOfAStatement` -- the statement balance and the minimum.
* :class:`TestTheBooks` -- the other readers of the line: the day it is on, the
  figure a balance is checked against, the books against the bank, the grid's
  column and the worked-out ledger.
* :class:`TestTheMarker` -- which payment still says the card redeemed by itself.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum, LedgerAccountClassEnum
from app.extensions import db
from app.models.category import Category
from app.services.balance_at import (
    BalanceContext,
    books_lines_on,
    card_books,
    card_rewards,
    cash_balance_at,
    cash_outstanding_difference,
    grid_balance_view,
    payments_lowered_on,
    records_balance_at,
)
from app.services.card_payment_notes import PaymentNote, payment_notes_by_key
from app.services.ledger_lines import category_key, linked_key, worked_out_lines
from app.services.transfer_legs import leg_of
from tests._card_charges import envelope_on_card
from tests._card_items import cash_back_item_for
from tests._card_payments import payment_due, payment_price, worked_out_payment
from tests._card_terms import visa_earning_cash_back
from tests._empty import EMPTY_DICT
from tests._test_helpers import paycheck_holding
from tests._typed_balances import true_up_card
from tests.test_services.test_card_rewards import _auto, _bill, _day, _redemption

_ZERO = Decimal("0.00")
_25 = Decimal("25.00")
_FEB_3, _FEB_4, _FEB_10 = _day(2, 3), _day(2, 4), _day(2, 10)
_FEB_13, _FEB_27 = _day(2, 13), _day(2, 27)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


@dataclass(frozen=True)
class _Case:
    """What happened on the card, and what a read says of it.

    Each amount carries its day: *bought* posted that day, *typed* the balance
    typed for it, *recorded* a redemption a statement shows.
    """

    owes: str
    pays: str
    cash_back: str
    bought: tuple = (("1250.00", _FEB_3),)
    typed: tuple = ()
    recorded: tuple = ()
    read_on: date = field(default=_FEB_10)


_CASES = {
    # 1,250 - 25 on Feb 4 is what was typed, so nothing is corrected.
    "typed after it": _Case(
        "1225.00", "1225.00", "3.00", typed=(("1225.00", _FEB_10),),
    ),
    "typed on its own day": _Case(
        "1225.00", "1225.00", "3.00", typed=(("1225.00", _FEB_4),),
    ),
    # Feb 3's figure is before it, so Feb 4 comes off it.
    "typed the day before": _Case(
        "1225.00", "1225.00", "3.00", typed=(("1250.00", _FEB_3),),
    ),
    "never typed": _Case("1225.00", "1225.00", "3.00"),
    # 3 + 20 = 23 never reaches 25: the typed figure stands as it is.
    "the app knows too little to see it": _Case(
        "1225.00", "1225.00", "23.00",
        bought=(("1000.00", _FEB_3),), typed=(("1225.00", _FEB_10),),
    ),
    # 3 + 20 + 2 = 25 on Feb 8, so Feb 9, before the figure typed.
    "the app sees it later than it was": _Case(
        "1325.00", "1325.00", "0.00",
        bought=(("1000.00", _FEB_3), ("100.00", _day(2, 8))),
        typed=(("1325.00", _FEB_10),),
    ),
    # Accepted as staying wrong: 25 on Feb 11, so Feb 12, after the figure typed.
    "the app sees it only after the figure typed": _Case(
        "1325.00", "1300.00", "25.00",
        bought=(("1000.00", _FEB_3), ("100.00", _day(2, 11))),
        typed=(("1225.00", _FEB_10),), read_on=_day(2, 11),
    ),
    # The card never redeemed and the site says so: the money follows the site.
    "typed as never redeemed": _Case(
        "1250.00", "1250.00", "3.00", typed=(("1250.00", _FEB_10),),
    ),
    "its line comes in after": _Case(
        "1225.00", "1225.00", "3.00",
        typed=(("1225.00", _FEB_10),), recorded=(("25.00", _FEB_4),),
    ),
    "its line comes in after, dated two days later": _Case(
        "1225.00", "1225.00", "3.00",
        typed=(("1225.00", _FEB_10),), recorded=(("25.00", _day(2, 6)),),
    ),
    # Accepted: a line dated after the figure typed moves money, as every one does.
    "its line is dated after the figure typed": _Case(
        "1200.00", "1200.00", "3.00",
        typed=(("1225.00", _day(2, 5)),), recorded=(("25.00", _day(2, 6)),),
    ),
    # 28 - 25 - 3 = 0 on Feb 6, and 1,250 - 25 - 3 = 1,222.
    "the rest redeemed by hand": _Case(
        "1222.00", "1222.00", "0.00",
        typed=(("1222.00", _FEB_10),), recorded=(("3.00", _day(2, 6)),),
    ),
    # 3 + 75 = 78: Feb 4, 5 and 6, and 3,750 - 75 = 3,675.
    "three of them": _Case(
        "3675.00", "3675.00", "3.00",
        bought=(("3750.00", _FEB_3),), typed=(("3675.00", _FEB_10),),
    ),
}


def _pass(card, as_of=_FEB_10):
    """A fresh read pass of the card's owner held at *as_of*."""
    return BalanceContext.build(card.user_id, as_of=as_of)


def _happened(seed_user, seed_periods, card, case):
    """Put what *case* says happened on *card*, in its order."""
    envelope_on_card(
        seed_user, seed_periods, card,
        *((amount, on, on) for amount, on in case.bought),
    )
    for owed, on in case.typed:
        true_up_card(card, owed, on)
    for amount, on in case.recorded:
        _redemption(seed_user, card, amount, on, shown=True)


class TestEverythingOnTheCard:
    """A payment each payday of everything the card owes."""

    @pytest.mark.parametrize("name", _CASES)
    def test_what_is_owed_the_next_payment_and_the_cash_back(
        self, seed_user, seed_periods, name,
    ):
        """Each case's three figures, worked by hand in the task's Decision."""
        case = _CASES[name]
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _happened(seed_user, seed_periods, card, case)
        ctx = _pass(card, case.read_on)

        assert (
            cash_balance_at(card, ctx, case.read_on),
            payment_price(template, _FEB_13, case.read_on),
            card_rewards(card, ctx).balance,
        ) == (-Decimal(case.owes), Decimal(case.pays), Decimal(case.cash_back))

    def test_cash_back_held_before_the_terms_that_redeem_it(
        self, seed_user, seed_periods,
    ):
        """$2,000 posted Jan 6 at 1.50%: $33.00, redeemed Feb 2 once Feb 1's terms say so.

        2,000.00 - 25.00 = 1,975.00, the figure typed Feb 10, and 33.00 - 25.00 =
        $8.00 of cash back.  The payments planned to Feb 13 pay the $1,975.00 off
        between them.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _CARD)
        _happened(seed_user, seed_periods, card, _Case(
            "", "", "", bought=(("2000.00", _day(1, 6)),),
            typed=(("1975.00", _FEB_10),),
        ))
        ctx = _pass(card)

        rewards = card_rewards(card, ctx)

        assert (rewards.automatic, rewards.balance) == (
            (_auto(2, 2),), Decimal("8.00"),
        )
        assert cash_balance_at(card, ctx, _FEB_10) == Decimal("-1975.00")
        assert cash_balance_at(card, ctx, _FEB_13) == _ZERO
        checking = seed_user["account"]
        assert (
            cash_balance_at(checking, ctx, _FEB_13)
            - cash_balance_at(checking, ctx, _FEB_10)
        ) == Decimal("-1975.00")

    def test_every_later_read_says_the_same(self, seed_user, seed_periods):
        """Read Feb 10, Feb 11 and Feb 12: $1,225.00 to pay and $3.00 of cash back each time."""
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _happened(seed_user, seed_periods, card, _CASES["typed after it"])

        for day in (_FEB_10, _day(2, 11), _day(2, 12)):
            assert payment_price(template, _FEB_13, day) == Decimal("1225.00")
            assert card_rewards(card, _pass(card, day)).balance == Decimal("3.00")


class TestAPaymentOfAStatement:
    """Close Feb 5, valued at the end of Feb 5, due Feb 27."""

    @pytest.mark.parametrize(
        ("mode", "case"),
        [
            # Feb 5 held 1,250 - 25 = 1,225, and 1,225 is left on Feb 10.
            (_STATEMENT, _CASES["typed after it"]),
            # 500 bought since is the next statement's: 1,225 of the 1,725.
            (_STATEMENT, _Case(
                "1725.00", "1225.00", "13.00",
                bought=(("1250.00", _FEB_3), ("500.00", _day(2, 8))),
                typed=(("1725.00", _FEB_10),),
            )),
            # 3 + 50 = 53: Feb 4 and Feb 5, both by the close, which held 2,500 -
            # 50 = 2,450: 2% is 49.00.
            (_MINIMUM, _Case(
                "2450.00", "49.00", "3.00",
                bought=(("2500.00", _FEB_3),), typed=(("2450.00", _FEB_10),),
            )),
        ],
        ids=["the statement", "more bought since", "the minimum"],
    )
    def test_it_asks_what_the_statement_held(
        self, seed_user, seed_periods, mode, case,
    ):
        """Each by hand beside its case, the balance typed Feb 10."""
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, mode, on_due_dates=True)
        _happened(seed_user, seed_periods, card, case)
        ctx = _pass(card)

        assert (
            cash_balance_at(card, ctx, _FEB_10),
            payment_price(template, _FEB_27, _FEB_10),
            card_rewards(card, ctx).balance,
        ) == (-Decimal(case.owes), Decimal(case.pays), Decimal(case.cash_back))


class TestTheBooks:
    """The redemption is one line of the card's books, and every reader of them holds it."""

    @pytest.fixture(name="card")
    def _card(self, seed_user, seed_periods):
        """The card with $1,250.00 posted Feb 3, no balance typed since."""
        card = visa_earning_cash_back(seed_user)
        _happened(seed_user, seed_periods, card, _CASES["never typed"])
        return card

    def test_its_day_lists_it_by_name(self, card):
        """Feb 4: one line, $25.00 into the card, no movement behind it and nothing waiting."""
        (line,) = books_lines_on(card, _pass(card), _FEB_4)

        assert (line.amount, line.movement_id, line.waiting, line.name) == (
            _25, None, False, "Cash back the card redeems by itself",
        )

    def test_the_figure_a_balance_is_checked_against_holds_it(self, card):
        """To type for Feb 10 the records say 1,250 - 25 = $1,225.00; for Feb 3, $1,250.00."""
        ctx = _pass(card)

        assert records_balance_at(card, ctx, _FEB_10).balance == Decimal("-1225.00")
        assert records_balance_at(card, ctx, _FEB_3).balance == Decimal("-1250.00")

    def test_the_books_agree_with_the_bank_that_redeemed(self, card):
        """$1,225.00 typed Feb 10: the books come to $1,225.00 too."""
        true_up_card(card, "1225.00", _FEB_10)

        difference = cash_outstanding_difference(card, _pass(card))

        assert (difference.asserted, difference.books) == (
            Decimal("-1225.00"), Decimal("-1225.00"),
        )

    def test_the_grid_draws_no_row_and_no_timing_for_it(self, card, seed_periods):
        """The Jan 30 column, $1,225.00 typed: $1,250.00 of expenses and $1,225.00 owed.

        The $25.00 between is the redemption alone (ruling#5802): not timing, nor
        a gap between the books and the bank.
        """
        true_up_card(card, "1225.00", _FEB_10)

        column = grid_balance_view(card, _pass(card)).columns[
            paycheck_holding(seed_periods, _FEB_4).id
        ]

        assert (column.balance, column.expense) == (
            Decimal("-1225.00"), Decimal("1250.00"),
        )
        assert (column.period_timing, column.book_vs_bank) == (_ZERO, _ZERO)

    def test_the_ledger_books_it_against_the_cash_back_category(self, card):
        """Feb 4: $25.00 on the card's line and -$25.00 of expense, Uncategorized until picked.

        Once the card's Cash back item is under a category, there.  The card's own
        lines come to its balance on Feb 10 either way.
        """
        def on_feb_4():
            """Each line of the ledger on Feb 4, by its key."""
            return {
                line.key: line.amount for line in worked_out_lines(_pass(card))
                if line.entry_date == _FEB_4
            }

        expense = LedgerAccountClassEnum.EXPENSE
        assert on_feb_4() == {
            linked_key(card): _25, category_key(None, expense): -_25,
        }

        category = Category(
            user_id=card.user_id, group_name="Rewards", item_name="Cash back",
        )
        db.session.add(category)
        db.session.flush()
        cash_back_item_for(card).category_id = category.id
        db.session.commit()

        assert on_feb_4() == {
            linked_key(card): _25, category_key(category.id, expense): -_25,
        }
        ctx = _pass(card)
        assert sum(
            line.amount for line in worked_out_lines(ctx)
            if line.key == linked_key(card) and line.entry_date <= _FEB_10
        ) == cash_balance_at(card, ctx, _FEB_10) == Decimal("-1225.00")

    def test_the_true_up_is_measured_with_it_in(self, card):
        """$1,225.00 typed Feb 10 over 1,250 - 25: the ledger corrects nothing."""
        true_up_card(card, "1225.00", _FEB_10)

        books = card_books(card, _pass(card))

        assert books.redemptions == (_auto(2, 4),)
        assert (books.corrections[-1].observed_on.civil, books.corrections[-1].delta) == (
            _FEB_10, _ZERO,
        )


class TestTheMarker:
    """ruling#5805: which planned payment says the card redeemed by itself."""

    @staticmethod
    def _lowered(card):
        """Each payment lowered, as ``{its day: (how much less, the redemptions)}``."""
        return {
            each.dated_on: (each.less, each.redemptions)
            for each in payments_lowered_on(card, _pass(card)).values()
        }

    def test_one_already_made_is_marked_in_the_past(self, seed_user, seed_periods):
        """No balance typed: Feb 13 asks 1,250 - 25 = $1,225.00 and says the card redeemed."""
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _happened(seed_user, seed_periods, card, _CASES["never typed"])

        assert self._lowered(card) == {_FEB_13: (_25, (_auto(2, 4),))}
        side = leg_of(payment_due(template, _FEB_13), card.id)
        assert payment_notes_by_key([side], _pass(card)) == {side.cell_key: (
            PaymentNote(
                raises=False,
                sentence=(
                    "$25.00 less: the card redeemed $25.00 of cash back by itself on Feb 4."
                ),
            ),
        )}

    def test_one_the_balance_typed_holds_is_marked_nowhere(
        self, seed_user, seed_periods,
    ):
        """$1,225.00 typed Feb 10: Feb 13 asks it with the redemption or without."""
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _CARD)
        _happened(seed_user, seed_periods, card, _CASES["typed after it"])

        assert self._lowered(card) == EMPTY_DICT

    def test_one_after_the_balance_typed_is_marked_alone(
        self, seed_user, seed_periods,
    ):
        """$1,250 more on Feb 11 redeems $25.00 on Feb 12: Feb 13 names that one, not Feb 4's.

        1,225.00 + 1,250.00 - 25.00 = $2,450.00, where $2,475.00 is asked with no
        redemption by itself.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _happened(seed_user, seed_periods, card, _CASES["typed after it"])
        _bill(seed_user, seed_periods, card, "1250.00", _day(2, 11))

        assert payment_price(template, _FEB_13, _FEB_10) == Decimal("2450.00")
        assert self._lowered(card) == {_FEB_13: (_25, (_auto(2, 12),))}

    def test_a_statement_closed_before_the_balance_typed_still_names_it(
        self, seed_user, seed_periods,
    ):
        """$500 bought Feb 8, $1,725.00 typed: Feb 27 asks $1,225.00, not Feb 4's $1,250.00.

        Its price is the statement's, read before the balance typed, which had the
        redemption in it.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
        _happened(seed_user, seed_periods, card, _Case(
            "", "", "", bought=(("1250.00", _FEB_3), ("500.00", _day(2, 8))),
            typed=(("1725.00", _FEB_10),),
        ))

        assert self._lowered(card) == {_FEB_27: (_25, (_auto(2, 4),))}

    @pytest.mark.parametrize("typed", ["1225.00", "925.00"])
    def test_it_names_it_whatever_the_balance_typed_says(
        self, seed_user, seed_periods, typed,
    ):
        """$1,225.00 typed Feb 10 asks $1,225.00, and $300 paid unrecorded $925.00: $25.00 less.

        The statement held 1,250 - 25 = $1,225.00, and what the balance typed says
        went is the same with the redemption or without (step#6524's third
        decision): $0.00, then $300.00.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
        _happened(seed_user, seed_periods, card, _Case(
            "", "", "", bought=(("1250.00", _FEB_3),), typed=((typed, _FEB_10),),
        ))

        assert payment_price(template, _FEB_27, _FEB_10) == Decimal(typed)
        assert self._lowered(card) == {_FEB_27: (_25, (_auto(2, 4),))}
