"""
Shekel Budget App -- an automatic redemption lowers what a card owes, and its payments (step#1038)

task#5579 (ruling#5569 and ruling#5802): the redemptions a card's cash back walk
works out are credits that are no payment on the card's running total, so its
balance, each worked-out payment and the account paying it read them.  Which
redemptions there are, and on which days, is
:mod:`tests.test_services.test_card_rewards`'; this module grades what they do to
the money.  Every figure is computed by hand in the test that asserts it, and
every figure is invented: none is the owner's.

**The one card** is that module's: a Visa holding $3.00 of cash back when its
books open Jan 1 2026, earning 2.00% from Feb 1 and redeeming $25.00 by itself the
day after its cash back reaches $25.00; it closes on the 5th and falls due on the
27th, its minimum the greater of 2% and $25.00.  So $1,100 bought in February
earns $22.00, which takes it to exactly $25.00.  **Paydays are Jan 30, Feb 13,
Feb 27 2026 and every 14 days on, the last saved one May 8**, so the saved
schedule ends May 21 and the first payday past it is May 22.  **Each pass is held
at Feb 5** unless a test says otherwise.

* :class:`TestEverythingOnTheCard` -- a payment each payday, with a crossing and
  without one.
* :class:`TestTheStatement` -- the statement balance, the minimum, and what a
  statement's warning says.
* :class:`TestARecordedRedemption` -- it takes the worked-out one's place.
* :class:`TestPastTheLastSavedPaycheck` -- the estimate, and the day between the
  two.
* :class:`TestTheDaysFacts`, :class:`TestTheCardsColumn` and
  :class:`TestAMovementLeftOut` -- the other readings of the same fold.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.services.balance_at import (
    BalanceContext,
    cash_balance_at,
    cash_balance_without_movement,
    grid_balance_view,
    statement_choices,
    statements_to_fall_due,
)
from app.services.balance_at._cash_day_facts import day_facts
from app.services.balance_at._cash_fold import assembled_fold
from tests._card_charges import envelope_on_card
from tests._card_payments import one_off_payment, payment_price, worked_out_payment
from tests._card_terms import visa_earning_cash_back
from tests._test_helpers import make_expense_template, paycheck_holding
from tests.test_services.test_card_rewards import _bill, _day, _redemption

_ZERO = Decimal("0.00")
_CROSSES = "1100.00"
_FEB_5 = _day(2, 5)
_FEB_13 = _day(2, 13)
_MAR_27 = _day(3, 27)
_MAY_22 = _day(5, 22)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


def _pass(card, as_of=_FEB_5):
    """A fresh read pass of the card's owner held at *as_of*."""
    return BalanceContext.build(card.user_id, as_of=as_of)


def _held(account, *days, as_of=_FEB_5):
    """What *account* holds at the end of each of *days*, on one fresh pass (a card's,
    negative).
    """
    ctx = _pass(account, as_of)
    return [cash_balance_at(account, ctx, day) for day in days]


class TestEverythingOnTheCard:
    """A payment each payday of everything the card owes."""

    def test_a_crossing_lowers_the_payment_after_it_by_the_threshold(
        self, seed_user, seed_periods,
    ):
        """$1,100 Feb 10: $25.00 on Feb 11, so Feb 13 pays 1,100.00 - 25.00 = $1,075.00.

        Checking gives up the $1,075.00 the card takes in, the card is clear, and
        Feb 27 pays nothing.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, _CROSSES, _day(2, 10))

        assert _held(card, _day(2, 10), _day(2, 11), _FEB_13) == [
            Decimal("-1100.00"), Decimal("-1075.00"), _ZERO,
        ]
        assert payment_price(template, _FEB_13, _FEB_5) == Decimal("1075.00")
        before, after = _held(seed_user["account"], _day(2, 12), _FEB_13)
        assert after - before == Decimal("-1075.00")
        assert payment_price(template, _day(2, 27), _FEB_5) == _ZERO

    def test_redeemed_by_hand_it_pays_the_whole_of_it(self, seed_user, seed_periods):
        """The same card with no threshold: nothing on Feb 11, and Feb 13 pays $1,100.00."""
        card = visa_earning_cash_back(seed_user, threshold_from_feb=False)
        template = worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, _CROSSES, _day(2, 10))

        assert _held(card, _day(2, 11), _FEB_13) == [Decimal("-1100.00"), _ZERO]
        assert payment_price(template, _FEB_13, _FEB_5) == Decimal("1100.00")

    def test_one_inside_the_rows_own_paycheck_counts_too(self, seed_user, seed_periods):
        """$1,100 Feb 12: redeemed Feb 13, the row's own day, so it asks $1,075.00.

        What is owed at the end of Feb 12 is 1,100.00, and an each-payday row
        counts money dated anywhere in its paycheck: 1,100.00 - 25.00.  The card
        ends Feb 13 clear, -1,100.00 + 1,075.00 + 25.00.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, _CROSSES, _day(2, 12))

        assert payment_price(template, _FEB_13, _FEB_5) == Decimal("1075.00")
        assert _held(card, _day(2, 12), _FEB_13) == [Decimal("-1100.00"), _ZERO]

    def test_a_card_it_leaves_in_credit_pays_less_next_time(
        self, seed_user, seed_periods,
    ):
        """$1,100 Feb 10 paid that day: the $25.00 Feb 11 is credit, off Feb 27's payment.

        The card ends Feb 11 $25.00 in credit, so Feb 13 pays nothing; $100 bought
        Feb 20 leaves 100.00 - 25.00 = $75.00 for Feb 27.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, _CROSSES, _day(2, 10))
        one_off_payment(
            seed_user, card, paycheck_holding(seed_periods, _day(2, 10)), _CROSSES, _day(2, 10),
        )
        _bill(seed_user, seed_periods, card, "100.00", _day(2, 20))

        assert _held(card, _day(2, 10), _day(2, 11)) == [_ZERO, Decimal("25.00")]
        assert payment_price(template, _FEB_13, _FEB_5) == _ZERO
        assert payment_price(template, _day(2, 27), _FEB_5) == Decimal("75.00")


class TestTheStatement:
    """A payment on each due date: close Mar 5, valued at the end of Mar 5, due Mar 27."""

    def test_one_after_the_close_comes_off_the_statement_balance(
        self, seed_user, seed_periods,
    ):
        """$800 Feb 10 and $300 Mar 10: 16.00 + 6.00 cross, so $25.00 on Mar 11.

        Mar 5's statement holds $800.00, and Mar 27 asks 800.00 - 25.00 = $775.00.
        Apr 5's then holds 1,100.00 - 25.00 - 775.00 = $300.00, which Apr 27 asks.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
        _bill(seed_user, seed_periods, card, "800.00", _day(2, 10))
        _bill(seed_user, seed_periods, card, "300.00", _day(3, 10))

        assert payment_price(template, _MAR_27, _FEB_5) == Decimal("775.00")
        assert payment_price(template, _day(4, 27), _FEB_5) == Decimal("300.00")

    def test_one_after_the_close_is_no_payment_of_the_minimum(
        self, seed_user, seed_periods,
    ):
        """The same card paid the minimum: max(800.00 x 2%, 25.00) = $25.00, still asked.

        ruling#4258: a redemption lowers what is owed, but a minimum is met by a
        payment; read as one, Mar 27 would ask 25.00 - 25.00 = $0.00.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _MINIMUM, on_due_dates=True)
        _bill(seed_user, seed_periods, card, "800.00", _day(2, 10))
        _bill(seed_user, seed_periods, card, "300.00", _day(3, 10))

        assert payment_price(template, _MAR_27, _FEB_5) == Decimal("25.00")

    def test_one_before_the_close_lowers_the_statements_minimum(
        self, seed_user, seed_periods,
    ):
        """$2,000 Feb 10 earns 40.00: $25.00 on Feb 11, so Mar 5's statement holds $1,975.00.

        Its minimum is 1,975.00 x 2% = $39.50, where 2,000.00 would ask $40.00.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _MINIMUM, on_due_dates=True)
        _bill(seed_user, seed_periods, card, "2000.00", _day(2, 10))

        assert payment_price(template, _MAR_27, _FEB_5) == Decimal("39.50")

    def test_a_statements_warning_counts_it_among_its_credits(
        self, seed_user, seed_periods,
    ):
        """No payment planned: Mar 27 lists $800.00 owed, $25.00 of credits, no payment.

        Left to pay: the minimum $25.00, the statement 800.00 - 25.00 = $775.00,
        the card at the end of Mar 26 1,100.00 - 25.00 = $1,075.00; each is what
        planning it pays it with, no row of the card's own paying less.
        """
        card = visa_earning_cash_back(seed_user)
        _bill(seed_user, seed_periods, card, "800.00", _day(2, 10))
        _bill(seed_user, seed_periods, card, "300.00", _day(3, 10))
        ctx = _pass(card)

        (listed,) = [
            each for each in statements_to_fall_due(card, ctx) if each.due_on == _MAR_27
        ]

        assert listed.balance == Decimal("800.00")
        assert listed.paid_with.payments == _ZERO
        assert listed.paid_with.credits == Decimal("25.00")
        left = {
            _MINIMUM: Decimal("25.00"),
            _STATEMENT: Decimal("775.00"),
            _CARD: Decimal("1075.00"),
        }
        assert listed.still_to_pay == left
        assert dict(statement_choices(card, ctx, listed).offered) == left


class TestARecordedRedemption:
    """The statement's line, once recorded, stands where the worked-out one stood."""

    def test_it_takes_the_worked_out_ones_place(self, seed_user, seed_periods):
        """$1,250 posted Feb 3, read Feb 10: $28.00 of cash back, $25.00 worked out Feb 4.

        The card owes 1,250.00 on Feb 3 and 1,225.00 from Feb 4, and Feb 13 pays
        $1,225.00.  Recorded as credited Feb 4, none is worked out, and every
        figure stands: counted twice, Feb 13 would pay $1,200.00.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        envelope_on_card(seed_user, seed_periods, card, ("1250.00", _day(2, 3), _day(2, 3)))
        feb_3, feb_10 = _day(2, 3), _day(2, 10)
        owed = [Decimal("-1250.00"), Decimal("-1225.00"), Decimal("-1225.00")]

        assert _held(card, feb_3, _day(2, 4), feb_10, as_of=feb_10) == owed
        assert payment_price(template, _FEB_13, feb_10) == Decimal("1225.00")

        _redemption(seed_user, card, "25.00", _day(2, 4), shown=True)

        assert _held(card, feb_3, _day(2, 4), feb_10, as_of=feb_10) == owed
        assert payment_price(template, _FEB_13, feb_10) == Decimal("1225.00")


@pytest.mark.usefixtures("seed_periods")
class TestPastTheLastSavedPaycheck:
    """No row exists past May 21, so the card's fold and its payments are estimated."""

    @staticmethod
    def _spending_each_payday(seed_user):
        """The card paid off each payday, and $1,100 spent on it each payday past May 21."""
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        make_expense_template(
            db.session, seed_user, amount=_CROSSES, name="Rent on the card",
            account=card,
        )
        db.session.commit()
        return card, template

    def test_each_crossing_lowers_the_payment_that_counts_it(self, seed_user):
        """$1,100 on May 22, Jun 5, Jun 19 and Jul 3; redeemed May 23, Jun 20 and Jul 4.

        Cash back: 3.00 + 22.00 = 25.00 May 22; 22.00 Jun 5; 44.00 Jun 19, 19.00
        after Jun 20; 41.00 Jul 3.  Payments: May 22 has nothing owed before it,
        $0.00; Jun 5 pays 1,100.00 - 25.00 (May 23) = $1,075.00; Jun 19 owes
        1,100.00 before it and counts Jun 20's, in its paycheck: $1,075.00; Jul 3
        likewise, Jul 4's.  The card at the end of May 22 owes 1,100.00, of May 23
        1,075.00, of Jun 5 1,100.00, of Jun 19 1,100.00 + 25.00 not yet
        redeemed = 1,125.00, of Jun 20 1,100.00.
        """
        card, template = self._spending_each_payday(seed_user)
        jun_5 = _day(6, 5)

        folded = assembled_fold(card, _pass(card))
        assert [
            (priced.unwritten.days.occurrence, priced.cash)
            for priced in folded.card_estimate.occurrences_of(template.id, _day(7, 3))
        ] == [
            (_MAY_22, _ZERO), (jun_5, Decimal("1075.00")),
            (_day(6, 19), Decimal("1075.00")), (_day(7, 3), Decimal("1075.00")),
        ]
        assert _held(
            card, _MAY_22, _day(5, 23), jun_5, _day(6, 19), _day(6, 20),
        ) == [
            Decimal("-1100.00"), Decimal("-1075.00"), Decimal("-1100.00"),
            Decimal("-1125.00"), Decimal("-1100.00"),
        ]
        before, after = _held(seed_user["account"], _day(6, 4), jun_5)
        assert after - before == Decimal("-1075.00")

    def test_a_pass_asked_near_then_far_answers_as_one_asked_far_then_near(
        self, seed_user,
    ):
        """May 23 then Jun 19 on one pass, and the other way round on another.

        $1,075.00 and $1,125.00 owed, as worked out above.  A walk held for May
        23 and answering Jun 19 would leave out Jun 20's $25.00, so Jun 19 would
        pay $1,100.00 and leave $1,100.00.
        """
        card, _ = self._spending_each_payday(seed_user)
        may_23, jun_19 = _day(5, 23), _day(6, 19)

        assert _held(card, may_23, jun_19) == [Decimal("-1075.00"), Decimal("-1125.00")]
        assert _held(card, jun_19, may_23) == [Decimal("-1125.00"), Decimal("-1075.00")]

    @pytest.mark.parametrize(
        ("bought_on", "owed_on_the_last_saved_day"),
        [(date(2026, 5, 20), "-1075.00"), (date(2026, 5, 21), "-1100.00")],
        ids=["redeemed on the last saved day", "redeemed on the first day past it"],
    )
    def test_one_on_either_side_of_the_last_saved_day_counts_once(
        self, seed_user, seed_periods, bought_on, owed_on_the_last_saved_day,
    ):
        """$1,100 on May 20 or May 21: $25.00 the day after, and May 22 pays $1,075.00.

        On May 21 the plan holds it; on May 22 the estimate does.  Either way the
        card is clear at the end of May 22: held by both it would be $25.00 in
        credit, by neither $25.00 owed.
        """
        card = visa_earning_cash_back(seed_user)
        template = worked_out_payment(seed_user, card, _CARD)
        _bill(seed_user, seed_periods, card, _CROSSES, bought_on)

        (may_22,) = assembled_fold(card, _pass(card)).card_estimate.occurrences_of(
            template.id, _MAY_22,
        )

        assert may_22.cash == Decimal("1075.00")
        assert _held(card, _day(5, 21), _MAY_22) == [
            Decimal(owed_on_the_last_saved_day), _ZERO,
        ]


class TestTheDaysFacts:
    """Each day's tiers still sum to its movement, the redemption among them."""

    def test_it_is_recorded_in_the_books_and_estimated_past_them(
        self, seed_user, seed_periods,
    ):
        """$1,100 Feb 10, then $1,100 each payday past May 21: $25.00 Feb 11 and Jun 6.

        Feb 11 empties the cash back; May 22 and Jun 5 bring 22.00 each, 44.00,
        so the next is Jun 6.  Nothing else moves the card on either day.  Through
        the last saved paycheck it is a line of the books, as a bill counted from
        its date is (task#6167).
        """
        card = visa_earning_cash_back(seed_user)
        _bill(seed_user, seed_periods, card, _CROSSES, _day(2, 10))
        make_expense_template(
            db.session, seed_user, amount=_CROSSES, name="Rent on the card",
            account=card,
        )
        db.session.commit()
        days = [_day(2, 10), _day(2, 11), _day(6, 5), _day(6, 6)]

        facts = day_facts(assembled_fold(card, _pass(card)), days).facts
        booked, estimated = facts[days[1]], facts[days[3]]

        assert (booked.recorded, booked.planned, booked.estimated) == (
            Decimal("25.00"), _ZERO, _ZERO,
        )
        assert (estimated.recorded, estimated.planned, estimated.estimated) == (
            _ZERO, _ZERO, Decimal("25.00"),
        )
        for before, day in ((days[0], days[1]), (days[2], days[3])):
            of_the_day = facts[day]
            assert of_the_day.balance - facts[before].balance == (
                of_the_day.recorded + of_the_day.waiting + of_the_day.asserted
                + of_the_day.planned + of_the_day.estimated
            )


class TestTheCardsColumn:
    """ruling#5802: no row for it anywhere; the card's amount owed holds it."""

    def test_the_balance_moves_by_it_and_no_other_figure_does(
        self, seed_user, seed_periods,
    ):
        """The Jan 30 column: $1,100 of expenses, no income, no timing, $1,075.00 owed.

        The card owed nothing before it, so its rows explain -1,100.00 of the
        -1,075.00 it moved by, and the $25.00 between is the redemption alone.
        """
        card = visa_earning_cash_back(seed_user)
        _bill(seed_user, seed_periods, card, _CROSSES, _day(2, 10))
        period = paycheck_holding(seed_periods, _day(2, 10))
        ctx = _pass(card)

        view = grid_balance_view(card, ctx)
        column = view.columns[period.id]

        assert column.balance == Decimal("-1075.00")
        assert (column.income, column.expense) == (_ZERO, Decimal("1100.00"))
        assert (column.period_timing, column.book_vs_bank) == (_ZERO, _ZERO)
        assert not view.row_flags(ctx.reported_periods()).period_timing


class TestAMovementLeftOut:
    """The what-if a paid bill's left-in-credit line asks works its own redemptions out."""

    def test_without_the_purchase_that_crossed_none_is_redeemed(
        self, seed_user, seed_periods,
    ):
        """$1,100 posted Feb 10, read Feb 12: $25.00 on Feb 13, $1,075.00 owed.

        Without the purchase the card owes nothing and holds $3.00 of cash back,
        so Feb 13 redeems none: kept, it would leave $25.00 in credit.
        """
        card = visa_earning_cash_back(seed_user)
        envelope_on_card(seed_user, seed_periods, card, (_CROSSES, _day(2, 10), _day(2, 10)))
        ctx = _pass(card, _day(2, 12))
        (share,) = assembled_fold(card, ctx).walk.moved

        assert cash_balance_at(card, ctx, _FEB_13) == Decimal("-1075.00")
        assert cash_balance_without_movement(
            card, ctx, _FEB_13, share.side.id,
        ) == _ZERO
