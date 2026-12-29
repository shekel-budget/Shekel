"""
Shekel Budget App -- a card payment says how much its automatic redemptions lower it (step#1038)

task#5809, ruling#5805: a payment the card's automatic redemptions lower says by
how much and why, "$25.00 less: the card redeems $25.00 of cash back by itself on
Jan 15"; one they do not lower says nothing.  What each payment asks is
:mod:`tests.test_services.test_card_rewards_lower_what_is_owed`'s; this module
grades the difference, the redemptions named for it and the sentence.  Every
figure is computed by hand in the test that asserts it, and every figure is
invented: none is the owner's.

**The one card** is that module's: a Visa holding $3.00 of cash back when its
books open Jan 1 2026, earning 2.00% from Feb 1 and redeeming $25.00 by itself the
day after its cash back reaches $25.00; it closes on the 5th and falls due on the
27th, its minimum the greater of 2% and $25.00.  **Paydays are Jan 30, Feb 13,
Feb 27 2026 and every 14 days on**, and each pass is held at Feb 5.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import zip_longest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.services import card_payment_notes
from app.services.balance_at import (
    AutomaticRedemption,
    BalanceContext,
    LoweredPayment,
    _cash_fold,
    _lowered_payments,
    payments_lowered_on,
)
from app.services.balance_at._card_credits import _Credit
from app.services.balance_at._card_payment_rule import _PricedPayment
from app.services.cash_ledger import amounts_by_key
from app.services.transfer_legs import leg_of
from tests._card_payments import one_off_payment, payment_due, payment_price, worked_out_payment
from tests._card_terms import visa_earning_cash_back
from tests._empty import EMPTY_DICT
from tests._test_helpers import capture_sql_statements, paycheck_holding, priced_alone
from tests.test_services.test_card_rewards import _auto, _bill, _day

_FEB_5 = _day(2, 5)
_FEB_10 = _day(2, 10)
_FEB_13 = _day(2, 13)
_FEB_27 = _day(2, 27)
_MAR_27 = _day(3, 27)
_APR_27 = _day(4, 27)
_25 = Decimal("25.00")

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


def _pass(card):
    """A fresh read pass of the card's owner held at Feb 5."""
    return BalanceContext.build(card.user_id, as_of=_FEB_5)


def _lowered(card):
    """Each payment lowered on a fresh pass, as ``{its day: (how much less, the redemptions)}``."""
    return {
        each.dated_on: (each.less, each.redemptions)
        for each in payments_lowered_on(card, _pass(card)).values()
    }


def _one_sentence(notes):
    """The sentence of a payment's one note, which lowers it; ``None`` with no note."""
    if not notes:
        return None
    (note,) = notes
    assert not note.raises
    return note.sentence


class TestEverythingOnTheCard:
    """A payment each payday of everything the card owes."""

    def test_each_redemption_lowers_the_one_payment_after_it(
        self, seed_user, seed_periods,
    ):
        """$1,100 Feb 10 and $1,250 Mar 2: $25.00 on Feb 11 and on Mar 3.

        Cash back: 3.00 + 22.00 = 25.00 Feb 10; 0.00 after Feb 11; 25.00 Mar 2.
        Feb 13 asks 1,075.00, not 1,100.00; Feb 27 owes nothing either way;
        Mar 13 asks 1,225.00, not 1,250.00, and names Mar 3's alone, Feb 11's
        having come off Feb 13's.  Mar 27 on ask nothing either way.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "1100.00", _FEB_10)
        _bill(seed_user, seed_periods, card, "1250.00", _day(3, 2))

        assert _lowered(card) == {
            _FEB_13: (_25, (_auto(2, 11),)),
            _day(3, 13): (_25, (_auto(3, 3),)),
        }

    def test_one_later_in_its_paycheck_lowers_it_too(self, seed_user, seed_periods):
        """$1,100 Feb 10 and $1,250 Feb 20: $25.00 on Feb 11 and on Feb 21, both Feb 13's.

        A payment each payday counts money dated anywhere in its paycheck, which
        runs to Feb 26, so Feb 13 asks 1,100.00 - 25.00 - 25.00 = $1,050.00.
        Feb 27 asks the $1,250.00 bought since either way, and says nothing.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "1100.00", _FEB_10)
        _bill(seed_user, seed_periods, card, "1250.00", _day(2, 20))

        assert _lowered(card) == {
            _FEB_13: (Decimal("50.00"), (_auto(2, 11), _auto(2, 21))),
        }

    def test_a_card_in_credit_carries_it_to_the_payment_it_lowers(
        self, seed_user, seed_periods,
    ):
        """$1,100 Feb 10 paid that day, and $100 Feb 20: Feb 27 is the one $25.00 less.

        Feb 13 asks nothing with Feb 11's $25.00 or without it, so it says
        nothing.  Feb 27 asks 100.00 - 25.00 = $75.00, not $100.00.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "1100.00", _FEB_10)
        one_off_payment(
            seed_user, card, paycheck_holding(seed_periods, _FEB_10), "1100.00", _FEB_10,
        )
        _bill(seed_user, seed_periods, card, "100.00", _day(2, 20))

        assert _lowered(card) == {_FEB_27: (_25, (_auto(2, 11),))}

    def test_one_part_taken_is_named_by_both_payments_it_lowers(
        self, seed_user, seed_periods,
    ):
        """$20.00 owed when two come in: $20.00 less on Feb 13, $30.00 less on Feb 27.

        $2,200 Feb 10 takes the cash back to 3.00 + 44.00 = 47.00: $25.00 on Feb
        11, and $150 that day earns 3.00, 22.00 + 3.00 = 25.00: $25.00 on Feb 12.
        $2,330.00 paid Feb 11 leaves 2,350.00 - 2,330.00 = $20.00, so Feb 13
        asks nothing, not $20.00.  $100 on Feb 20 less the 50.00 - 20.00 =
        $30.00 of credit left: Feb 27 asks $70.00, not $100.00.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "2200.00", _FEB_10)
        _bill(seed_user, seed_periods, card, "150.00", _day(2, 11))
        one_off_payment(
            seed_user, card, paycheck_holding(seed_periods, _day(2, 11)), "2330.00", _day(2, 11),
        )
        _bill(seed_user, seed_periods, card, "100.00", _day(2, 20))

        both = (_auto(2, 11), _auto(2, 12))
        assert _lowered(card) == {
            _FEB_13: (Decimal("20.00"), both), _FEB_27: (Decimal("30.00"), both),
        }


class TestTheStatement:
    """A payment on each due date: close Mar 5, valued at the end of Mar 5, due Mar 27."""

    def test_one_after_the_close_lowers_the_statement_balance(
        self, seed_user, seed_periods,
    ):
        """$800 Feb 10 and $300 Mar 10 cross: Mar 27 asks $775.00, not $800.00.

        Apr 27 asks the $300.00 bought since either way, and says nothing.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
        _bill(seed_user, seed_periods, card, "800.00", _FEB_10)
        _bill(seed_user, seed_periods, card, "300.00", _day(3, 10))

        assert _lowered(card) == {_MAR_27: (_25, (_auto(3, 11),))}

    def test_a_minimum_comes_down_by_its_share_and_names_what_it_was_worked_out_over(
        self, seed_user, seed_periods,
    ):
        """$2,000 Feb 10 and $400 Mar 10: $25.00 on Feb 11 and on Mar 11.

        Cash back: 3.00 + 40.00 = 43.00, 18.00 after Feb 11, 26.00 Mar 10.
        Mar 27's minimum is of what was owed at the close: 1,975.00 x 2% =
        $39.50, not 2,000.00 x 2% = $40.00, $0.50 less.  Mar 11's $25.00 came
        after the close and is no payment of a minimum, so it is not named.  Apr
        27's is of 1,975.00 + 400.00 - 25.00 - 39.50 = 2,310.50, $46.21, not
        2,400.00 - 40.00 = 2,360.00, $47.20: $0.99 less, and both are in it.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _MINIMUM, on_due_dates=True)
        _bill(seed_user, seed_periods, card, "2000.00", _FEB_10)
        _bill(seed_user, seed_periods, card, "400.00", _day(3, 10))

        assert _lowered(card) == {
            _MAR_27: (Decimal("0.50"), (_auto(2, 11),)),
            _APR_27: (Decimal("0.99"), (_auto(2, 11), _auto(3, 11))),
        }

    def test_a_minimum_held_to_what_is_left_names_one_after_the_close(
        self, seed_user, seed_periods,
    ):
        """$30 Feb 10 and $1,070 Mar 10: Mar 27 pays the $5.00 left, not the $25.00 minimum.

        Cash back: 3.00 + 0.60 + 21.40 = 25.00 Mar 10, so $25.00 on Mar 11.  The
        statement holds $30.00, minimum $25.00, and 30.00 - 25.00 = $5.00 of it is
        left: $20.00 less.  Apr 27's minimum is $25.00 of 1,070.00 or of 1,075.00.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _MINIMUM, on_due_dates=True)
        _bill(seed_user, seed_periods, card, "30.00", _FEB_10)
        _bill(seed_user, seed_periods, card, "1070.00", _day(3, 10))

        assert _lowered(card) == {_MAR_27: (Decimal("20.00"), (_auto(3, 11),))}


def test_a_payment_the_redemptions_raise_says_nothing(seed_user, seed_periods):
    """Feb 13's row kept at Mar 2: Feb 27's asks $25.00 less, and the kept one $25.00 more.

    $500 Feb 10 and $600 Mar 4: cash back 3.00 + 10.00 + 12.00 = 25.00, so $25.00
    on Mar 5, in the paycheck of Feb 27, whose payment counts it: $475.00, not
    $500.00.  The kept row counts money dated by Mar 2 alone, so it asks the
    500.00 - 475.00 = $25.00 left, not $0.00.  Mar 13 then owes 1,100.00 - 25.00 -
    475.00 - 25.00 = $575.00, not $600.00, and names the same redemption, the kept
    row having given back what Feb 27's came down by.
    """
    card = visa_earning_cash_back(seed_user)
    template = worked_out_payment(seed_user, card, _CARD)
    # Written past the door, which moves no payoff row (ruling#4910): the state one
    # cancelled, filed in another paycheck by a rebuild and set back to unpaid is in.
    payment_due(template, _FEB_13).stated_due_date = _day(3, 2)
    db.session.commit()
    _bill(seed_user, seed_periods, card, "500.00", _FEB_10)
    _bill(seed_user, seed_periods, card, "600.00", _day(3, 4))

    assert [
        payment_price(template, day, as_of=_FEB_5) for day in (_FEB_27, _day(3, 2), _day(3, 13))
    ] == [Decimal("475.00"), _25, Decimal("575.00")]
    assert _lowered(card) == {
        _FEB_27: (_25, (_auto(3, 5),)), _day(3, 13): (_25, (_auto(3, 5),)),
    }


@dataclass(frozen=True)
class _Priced:
    """A card's payments priced by hand, as the comparison reads them."""

    redemptions: tuple
    priced_rows: list

    @classmethod
    def of(cls, redemptions, rows, *, restated_on=(), lands_on=()):
        """Each of *rows*, ``(amount, counted through)``, as a priced payment, ids from 1.

        *restated_on* and *lands_on* give each its last true-up and its landing
        day, in order: no true-up and Mar 1 where they stop.
        """
        return cls(tuple(redemptions), [
            _PricedPayment(
                credit=_Credit(
                    dated_on=landing or _day(3, 1), held_from=landing or _day(3, 1),
                    amount=Decimal(amount), transfer_id=number, is_payment=True,
                    recorded=False,
                ),
                credits_through=through, balance_on=through,
                restated_on=restated or date.min,
            )
            for number, ((amount, through), restated, landing) in enumerate(
                zip_longest(rows, restated_on, lands_on), start=1,
            )
        ])


def test_a_true_up_settles_a_redemption_and_what_it_took_off_a_payment():
    """$25.00 redeemed Mar 5 and Mar 20, a true-up on Mar 8 between two payments.

    Mar 6's asks $25.00 less for Mar 5's.  Mar 27's is priced from the balance
    typed Mar 8, which holds both, so its $25.00 less is Mar 20's alone: counted
    against the $25.00 Mar 6's came down by, Mar 20's would look used up, and with
    the true-up unread Mar 5's would be named beside it.
    """
    through = (_day(3, 6), _day(3, 27))
    lands_on = (_day(3, 6), _day(3, 27))
    restated_on = (date.min, _day(3, 8))

    def rows(redemptions, *amounts):
        """The two payments at *amounts*."""
        return _Priced.of(
            redemptions, zip(amounts, through),
            restated_on=restated_on, lands_on=lands_on,
        )

    assert {
        number: each.redemptions
        for number, each in _lowered_payments.payments_lowered_by(
            rows([_auto(3, 5), _auto(3, 20)], "475.00", "275.00"),
            rows([], "500.00", "300.00"),
        ).items()
    } == {1: (_auto(3, 5),), 2: (_auto(3, 20),)}


def test_only_a_payment_lowered_by_one_it_counted_is_named():
    """$25.00 redeemed Mar 5 and three payments: $20.00 less, $5.00 more, then $4.00 less.

    The second counted the redemption, $5.00 of it still to come off, and asks
    more: it says nothing.  The third counted money through Mar 2 alone, so no
    redemption lowers it: the second, raised, does.  Priced by hand here, a shape
    a plan reaches only with a minimum, a kept row and a close between them.
    """
    through = (_day(3, 12), _day(3, 12), _day(3, 2))

    assert _lowered_payments.payments_lowered_by(
        _Priced.of([_auto(3, 5)], zip(("480.00", "30.00", "21.00"), through)),
        _Priced.of([], zip(("500.00", "25.00", "25.00"), through)),
    ) == {
        1: LoweredPayment(
            dated_on=_day(3, 1), less=Decimal("20.00"), redemptions=(_auto(3, 5),),
        ),
    }


class TestTheSecondPricing:
    """The payments are priced again once a pass, and only with a redemption in the plan."""

    @staticmethod
    def _repricings(monkeypatch):
        """A list growing by one each time the card's payments are priced as if none were made."""
        asked = []
        # Pylint: ``protected-access`` -- the second pricing itself, counted.
        real = _cash_fold._payments_unredeemed  # pylint: disable=protected-access

        def counted(folded):
            """The real pricing, counted by its account."""
            asked.append(folded.account_id)
            return real(folded)

        monkeypatch.setattr(_cash_fold, "_payments_unredeemed", counted)
        return asked

    def test_once_a_pass_and_with_no_statement(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Asked twice after the prices are read, it is worked out once and reads no table."""
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "1100.00", _FEB_10)
        asked = self._repricings(monkeypatch)
        ctx = _pass(card)
        # The grid prices its rows before it asks what lowered them.
        assert priced_alone(
            amounts_by_key, payment_due(template, _FEB_13), ctx.amounts(),
        ) == Decimal("1075.00")

        (first, second), statements = capture_sql_statements(
            lambda: [payments_lowered_on(card, ctx) for _ in range(2)],
        )

        assert len(first) == 1
        assert second is first
        assert asked == [card.id]
        assert not statements

    def test_never_below_the_threshold_nor_on_checking(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """$1,000 earns 20.00: 23.00 of cash back, below the $25.00.  Checking redeems nothing."""
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "1000.00", _FEB_10)
        asked = self._repricings(monkeypatch)

        for account in (card, seed_user["account"]):
            assert payments_lowered_on(account, _pass(card)) == EMPTY_DICT
        assert not asked

    def test_never_on_a_card_redeemed_by_hand(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """No threshold: $2,000 earns 30.00 at 1.50%, 33.00 in all, and it stays on the card."""
        card = visa_earning_cash_back(seed_user, threshold_from_feb=False)
        worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "2000.00", _FEB_10)
        asked = self._repricings(monkeypatch)

        assert payments_lowered_on(card, _pass(card)) == EMPTY_DICT
        assert not asked


class TestTheSentence:
    """What the marker says, on both sides of the payment."""

    @staticmethod
    def _notes(card, row):
        """The sentence on *row*'s two sides, checking's then the card's, on a fresh pass."""
        sides = [
            leg_of(row, account_id)
            for account_id in (row.from_account_id, row.to_account_id)
        ]
        notes = card_payment_notes.payment_notes_by_key(sides, _pass(card))
        return [_one_sentence(notes[side.cell_key]) for side in sides]

    def test_one_redemption_is_said_in_the_ruled_words_on_both_sides(
        self, seed_user, seed_periods,
    ):
        """Feb 13's says ruling#5805's sentence; Feb 27's, not lowered, says nothing."""
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "1100.00", _FEB_10)

        assert self._notes(card, payment_due(template, _FEB_13)) == [
            "$25.00 less: the card redeems $25.00 of cash back by itself on Feb 11.",
        ] * 2
        assert self._notes(card, payment_due(template, _FEB_27)) == [None, None]

    def test_a_bill_and_an_extra_payment_say_nothing(self, seed_user, seed_periods):
        """Only the card's worked-out payment can: a one-off into the card asks its own figure."""
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, "1100.00", _FEB_10)
        extra = one_off_payment(
            seed_user, card, paycheck_holding(seed_periods, _FEB_13), "10.00", _FEB_13,
        )

        assert self._notes(card, extra) == [None, None]

    def test_more_than_three_are_said_together(self, seed_user, seed_periods):
        """Five by the close: $125.00 in 5 redemptions, Feb 11 to Feb 19.

        $2,000 Feb 10 takes the cash back to 43.00, and $1,250 on Feb 12, 14, 16
        and 18 puts back the 25.00 each redemption took: Feb 11, 13, 15, 17 and
        19.  The statement's minimum is (7,000.00 - 125.00) x 2% = $137.50, not
        $140.00.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _MINIMUM, on_due_dates=True)
        _bill(seed_user, seed_periods, card, "2000.00", _FEB_10)
        for day in (12, 14, 16, 18):
            _bill(seed_user, seed_periods, card, "1250.00", _day(2, day))

        assert self._notes(card, payment_due(template, _MAR_27))[0] == (
            "$2.50 less: the card redeems $125.00 of cash back by itself in "
            "5 redemptions from Feb 11 to Feb 19."
        )

    def test_two_and_three_are_each_named_and_another_year_is_said(self):
        """A payment of Jan 8 2027, read Dec 1 2026: Dec 24 and 30 carry their year.

        Jan 2 is in the payment's own, so it carries none.
        """
        redemptions = (
            AutomaticRedemption(on=date(2026, 12, 24), amount=_25),
            AutomaticRedemption(on=date(2026, 12, 30), amount=_25),
            AutomaticRedemption(on=date(2027, 1, 2), amount=Decimal("50.00")),
        )

        def said(count, less):
            """The sentence naming the first *count* of them."""
            # The words alone, over days no one saved schedule here holds.
            return card_payment_notes.lowered_in_words(
                LoweredPayment(
                    dated_on=date(2027, 1, 8), less=Decimal(less),
                    redemptions=redemptions[:count],
                ),
                date(2026, 12, 1),
            )

        assert said(2, "50.00") == (
            "$50.00 less: the card redeems $25.00 of cash back by itself on "
            "Dec 24, 2026 and $25.00 on Dec 30, 2026."
        )
        assert said(3, "100.00") == (
            "$100.00 less: the card redeems $25.00 of cash back by itself on "
            "Dec 24, 2026, $25.00 on Dec 30, 2026 and $50.00 on Jan 2."
        )

    def test_those_made_and_those_to_come_are_each_said_in_their_tense(self):
        """Read on Feb 10: by that day the card redeemed, and after it the card redeems.

        One made: past.  One made and one to come: both, what is redeemed said once.
        Three made and one to come are four, so the three are summed.
        """
        redemptions = tuple(_auto(2, day) for day in (4, 5, 10, 21))

        def said(*chosen):
            """The sentence naming *chosen* of them."""
            return card_payment_notes.lowered_in_words(
                LoweredPayment(
                    dated_on=_FEB_13, less=_25,
                    redemptions=tuple(redemptions[at] for at in chosen),
                ),
                _FEB_10,
            )

        made = "$25.00 less: the card redeemed $25.00 of cash back by itself on "
        assert said(0) == f"{made}Feb 4."
        assert said(2) == f"{made}Feb 10."
        assert said(0, 3) == f"{made}Feb 4 and redeems $25.00 on Feb 21."
        assert said(0, 1, 2, 3) == (
            "$25.00 less: the card redeemed $75.00 of cash back by itself in 3 "
            "redemptions from Feb 4 to Feb 10 and redeems $25.00 on Feb 21."
        )
