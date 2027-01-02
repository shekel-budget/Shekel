"""How checking goes over the coming months, and what would mend it (step#7651).

**The days** are the shared owner's (``tests/_owner_trying.py``): today is Feb 5, a week into the
Jan 30 paycheck, checking holds $1,000.00 and the last of his eight paychecks ends May 21.  Every
amount below is worked from that, against a Low Balance Threshold of $500.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import OneTimeAnswerEnum
from app.extensions import db
from app.services.months_ahead import (
    CountsOn,
    DayBalance,
    Deposit,
    Dip,
    SpendLess,
    months_ahead,
)
from app.services.pay_period_admin import extend_pay_periods
from tests._card_payments import one_off_payment
from tests._card_terms import a_visa
from tests._cards import add_savings
from tests._empty import EMPTY_TUPLE
from tests._owner_trying import TODAY, OwnerTrying
from tests._test_helpers import (
    all_periods,
    create_transfer,
    generate_row_of,
    make_income_template,
    make_salary_profile,
)
from tests._unplanned import set_aside

_JAN_30 = date(2026, 1, 30)
_FEB_9 = date(2026, 2, 9)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_20 = date(2026, 2, 20)
_FEB_27 = date(2026, 2, 27)
_MAR_2 = date(2026, 3, 2)
_MAR_13 = date(2026, 3, 13)
_MAR_16 = date(2026, 3, 16)
_MAR_27 = date(2026, 3, 27)
_JUL_17 = date(2026, 7, 17)
_JUL_31 = date(2026, 7, 31)

#: Where each of his paychecks begins, from the running one.
_PAYDAYS = [
    _JAN_30, _FEB_13, _FEB_27, _MAR_13, _MAR_27,
    date(2026, 4, 10), date(2026, 4, 24), date(2026, 5, 8),
]


class _Planner(OwnerTrying):
    """The owner on Feb 5, who asks how the coming months go."""

    def pays(self, amount, day):
        """A bill of *amount* due on *day*, still to be paid from checking."""
        return self.adds(self.checking, amount, day)

    def gets(self, amount, day):
        """*amount* that is not pay, still to come into checking on *day*."""
        return self.adds(self.checking, amount, day, is_income=True)

    def asks(self, *, tried=None, low="500.00"):
        """How checking goes, read afresh, with *tried* in the plan or nothing."""
        db.session.expire_all()
        return months_ahead(self.checking, self.opens(tried), Decimal(low))


def _ends(goes):
    """What checking holds as each paycheck ends, as text."""
    return [str(paycheck.end) for paycheck in goes.paychecks]


def _low(goes):
    """Each low stretch: its paydays and how far under each one is, the next good payday, and
    whether moving bills is enough."""
    return [
        (
            [(each.period.start_date, str(each.low_by)) for each in stretch.paychecks],
            None if stretch.next_good is None else stretch.next_good.period.start_date,
            stretch.is_bunched,
        )
        for stretch in goes.low
    ]


def _less(goes):
    """What spending less would take: the amount, the payday it starts, who stays low."""
    less = goes.spend_less
    return None if less is None else (
        str(less.amount), less.starting.start_date,
        None if less.leaves_low is None else less.leaves_low.period.start_date,
    )


@pytest.fixture(name="owner")
def _owner(seed_user, seed_periods):
    """The owner on Feb 5, holding $1,000.00 in checking."""
    return _Planner(seed_user, seed_periods)


@pytest.fixture(name="card")
def _card(seed_user):
    """A card owing nothing."""
    return a_visa(seed_user)


class TestNothingLow:
    """A plan that ends every paycheck at the threshold or over it."""

    def test_nothing_is_said_to_mend(self, owner):
        """$1,000.00 on every day."""
        goes = owner.asks()

        assert _ends(goes) == ["1000.00"] * 8
        assert [each.period.start_date for each in goes.paychecks] == _PAYDAYS
        assert (goes.lowest, goes.first_short) == (DayBalance(TODAY, Decimal("1000.00")), None)
        assert (goes.low, goes.dips, goes.spend_less) == ((), (), None)
        assert goes.once_back_to_zero is None
        assert (goes.is_bigger_problem, goes.is_short) == (False, False)
        assert goes.last_day == date(2026, 5, 21)

    @pytest.mark.parametrize("amount, low_by", [("500.00", None), ("500.01", "0.01")])
    def test_the_threshold_itself_is_not_low(self, owner, amount, low_by):
        """$500.00 left is not low, and $499.99 is, by a cent."""
        owner.pays(amount, _FEB_20)
        owner.gets("500.01", _FEB_27)

        assert _low(owner.asks()) == (
            [] if low_by is None else [([(_FEB_13, low_by)], _FEB_27, True)]
        )


class TestBunchedBills:
    """One low paycheck, and the next one back at the threshold or over it."""

    def test_moving_bills_is_all_it_needs(self, owner):
        """$600.00 due Feb 20 and $600.00 in on Feb 27: 1,000, 400, then 1,000."""
        owner.pays("600.00", _FEB_20)
        owner.gets("600.00", _FEB_27)

        goes = owner.asks()

        assert _ends(goes) == ["1000.00", "400.00"] + ["1000.00"] * 6
        assert _low(goes) == [([(_FEB_13, "100.00")], _FEB_27, True)]
        assert not goes.is_bigger_problem
        assert goes.spend_less is None

    def test_what_it_says_to_move_mends_it(self, owner):
        """The same plan with $100.00 of that bill paid out of the Feb 27 paycheck instead."""
        owner.pays("500.00", _FEB_20)
        owner.pays("100.00", _FEB_27)
        owner.gets("600.00", _FEB_27)

        goes = owner.asks()

        assert _ends(goes) == ["1000.00", "500.00"] + ["1000.00"] * 6
        assert goes.low == EMPTY_TUPLE

    def test_two_apart_give_both_moves_and_how_much_less_to_spend(self, owner):
        """Ends 1,000, 400, 1,000, 0, then 1,000: short by $100.00 and by $500.00.

        Spending less starts with Feb 13's.  By its end that is one paycheck of it, $100.00, and
        by the end of Mar 13's three: 500 / 3 = 166.666..., so $166.67.
        """
        owner.pays("600.00", _FEB_20)
        owner.gets("600.00", _FEB_27)
        owner.pays("1000.00", _MAR_16)
        owner.gets("1000.00", _MAR_27)

        goes = owner.asks()

        assert _ends(goes) == ["1000.00", "400.00", "1000.00", "0.00"] + ["1000.00"] * 4
        assert _low(goes) == [
            ([(_FEB_13, "100.00")], _FEB_27, True),
            ([(_MAR_13, "500.00")], _MAR_27, True),
        ]
        assert not goes.is_bigger_problem
        assert _less(goes) == ("166.67", _FEB_13, None)

    def test_the_paycheck_under_way_can_be_the_low_one(self, owner):
        """$600.00 due Feb 10 and $600.00 in on Feb 13: 400, then 1,000."""
        owner.pays("600.00", _FEB_10)
        owner.gets("600.00", _FEB_13)

        goes = owner.asks()

        assert _low(goes) == [([(_JAN_30, "100.00")], _FEB_13, True)]
        assert goes.spend_less is None


class TestABiggerProblem:
    """What moving bills to the next paycheck does not mend."""

    def test_two_in_a_row(self, owner):
        """Ends 1,000, 400, 249.99, then 949.99: short by $100.00 and by $250.01.

        $125.01 less in each of two paychecks: 250.01 / 2 = 125.005, rounded up.
        """
        owner.pays("600.00", _FEB_20)
        owner.pays("150.01", _MAR_2)
        owner.gets("700.00", _MAR_13)

        goes = owner.asks()

        assert _ends(goes) == ["1000.00", "400.00", "249.99"] + ["949.99"] * 5
        assert _low(goes) == [([(_FEB_13, "100.00"), (_FEB_27, "250.01")], _MAR_13, False)]
        assert goes.is_bigger_problem
        assert _less(goes) == ("125.01", _FEB_13, None)

    def test_spending_that_much_less_mends_it(self, owner):
        """The same plan with $125.01 less going out in every paycheck from Feb 13's.

        1,000 - 474.99 = 525.01, then 525.01 - 25.00 = 500.01.
        """
        owner.pays("474.99", _FEB_20)
        owner.pays("25.00", _MAR_2)
        owner.gets("700.00", _MAR_13)

        goes = owner.asks()

        assert _ends(goes)[:3] == ["1000.00", "525.01", "500.01"]
        assert goes.low == EMPTY_TUPLE

    def test_none_ends_well_after_it(self, owner):
        """$600.00 due in the last paycheck saved, the seventh after this one: 100 / 7."""
        owner.pays("600.00", date(2026, 5, 11))

        goes = owner.asks()

        assert _low(goes) == [([(date(2026, 5, 8), "100.00")], None, False)]
        assert _less(goes) == ("14.29", _FEB_13, None)

    @pytest.mark.parametrize("a_bill, is_bunched", [("100.00", True), ("99.99", False)])
    def test_a_payment_to_a_debt_cannot_wait(
        self, seed_user, owner, card, a_bill, is_bunched,
    ):
        """Ends $100.00 short, and only the bill beside the card's payment can be put off."""
        on_the_card = str(Decimal("600.00") - Decimal(a_bill))
        one_off_payment(seed_user, card, owner.periods[3], on_the_card, _FEB_20)
        owner.pays(a_bill, _FEB_20)
        owner.gets("600.00", _FEB_27)

        goes = owner.asks()

        assert _low(goes) == [([(_FEB_13, "100.00")], _FEB_27, is_bunched)]
        assert _less(goes) == (None if is_bunched else ("100.00", _FEB_13, None))

    def test_nor_is_money_coming_in(self, seed_user, owner, card):
        """$700.00 due on the card Feb 20 and $100.00 in on Feb 24: 400, and nothing to put off."""
        one_off_payment(seed_user, card, owner.periods[3], "700.00", _FEB_20)
        owner.gets("100.00", date(2026, 2, 24))
        owner.gets("600.00", _FEB_27)

        assert _low(owner.asks()) == [([(_FEB_13, "100.00")], _FEB_27, False)]

    def test_money_he_moves_to_savings_can_wait(self, seed_user, owner):
        """$600.00 to savings on Feb 13 is his to put off."""
        create_transfer(
            seed_user, owner.checking, add_savings(seed_user), owner.periods[3],
            amount=Decimal("600.00"),
        )
        db.session.commit()
        owner.gets("600.00", _FEB_27)

        assert _low(owner.asks()) == [([(_FEB_13, "100.00")], _FEB_27, True)]


class TestThePaycheckUnderWayIsLowToo:
    """Spending less starts in it where what is left in it allows, else in the next."""

    def test_enough_is_left_in_it(self, owner):
        """$600.00 due Feb 10 and $100.00 due Feb 20: 400, 300, then 1,000.

        $100.00 less in this one and in the next lifts them to 500 and 500.
        """
        owner.pays("600.00", _FEB_10)
        owner.pays("100.00", _FEB_20)
        owner.gets("700.00", _FEB_27)

        assert _less(owner.asks()) == ("100.00", _JAN_30, None)

    def test_too_little_is_left_in_it(self, seed_user, owner, card):
        """$600.00 due on the card Feb 10 instead: the next needs $200.00, and this stays low."""
        one_off_payment(seed_user, card, owner.periods[2], "600.00", _FEB_10)
        owner.pays("100.00", _FEB_20)
        owner.gets("700.00", _FEB_27)

        assert _less(owner.asks()) == ("200.00", _FEB_13, _JAN_30)

    def test_it_is_the_only_one_and_nothing_in_it_can_change(self, seed_user, owner, card):
        """Spending less later mends nothing, so nothing is said of it."""
        one_off_payment(seed_user, card, owner.periods[2], "600.00", _FEB_10)
        owner.gets("600.00", _FEB_13)

        goes = owner.asks()

        assert _low(goes) == [([(_JAN_30, "100.00")], _FEB_13, False)]
        assert goes.spend_less is None


class TestWhatItCountsOn:
    """Money that is not pay, without which the paycheck after a low one is low too."""

    def test_a_refund(self, owner):
        """$600.00 due Feb 20 and $250.00 in on Feb 27: 400, then 650, and 400 without it."""
        owner.pays("600.00", _FEB_20)
        owner.gets("250.00", _FEB_27)

        stretch, = owner.asks().low

        assert stretch.next_good.end == Decimal("650.00")
        assert stretch.counts_on == CountsOn(
            (Deposit("Bought", Decimal("250.00"), _FEB_27),), end_without=Decimal("400.00"),
        )

    def test_every_one_in_that_paycheck_the_largest_first(self, owner):
        """$80.00 on Feb 27 and $90.00 on Mar 2 take 400 to 570, and neither alone to 500."""
        owner.pays("600.00", _FEB_20)
        owner.gets("80.00", _FEB_27)
        owner.gets("90.00", _MAR_2)

        stretch, = owner.asks().low

        assert stretch.counts_on == CountsOn(
            (
                Deposit("Bought", Decimal("90.00"), _MAR_2),
                Deposit("Bought", Decimal("80.00"), _FEB_27),
            ),
            end_without=Decimal("400.00"),
        )

    def test_not_his_pay_nor_what_it_would_do_without(self, seed_user, owner):
        """$600.00 due Feb 20, then his job's pay in the Feb 27 paycheck with $50.00 beside it.

        The pay alone takes 400 over $500.00, so the $50.00 is not what it counts on.
        """
        owner.pays("600.00", _FEB_20)
        owner.gets("50.00", _MAR_2)
        paycheck = make_income_template(db.session, seed_user)
        make_salary_profile(seed_user, db.session).template_id = paycheck.id
        db.session.flush()
        generate_row_of(paycheck, owner.periods[4])
        db.session.commit()

        stretch, = owner.asks().low

        assert stretch.next_good.period.start_date == _FEB_27
        assert stretch.next_good.end > Decimal("550.00")
        assert stretch.counts_on is None


class TestTheDays:
    """A balance is judged by its paycheck's end, and told by its days."""

    def test_a_dip_that_is_back_by_its_paychecks_end(self, owner):
        """$950.00 due Sunday Feb 8 goes out Feb 9, and $500.00 comes in Feb 10: 50, then 550."""
        owner.pays("950.00", date(2026, 2, 8))
        owner.gets("500.00", _FEB_10)

        goes = owner.asks()

        assert goes.low == EMPTY_TUPLE
        assert goes.dips == (Dip(_FEB_9, _FEB_9, DayBalance(_FEB_9, Decimal("50.00"))),)
        assert goes.lowest == DayBalance(_FEB_9, Decimal("50.00"))

    def test_two_dips_in_one_paycheck(self, owner):
        """400 on Feb 17 and 18, 900 on the 19th, 300 from the 20th, 250 from the 23rd, 950."""
        owner.pays("600.00", date(2026, 2, 17))
        owner.gets("500.00", date(2026, 2, 19))
        owner.pays("600.00", _FEB_20)
        owner.pays("50.00", date(2026, 2, 23))
        owner.gets("700.00", date(2026, 2, 25))

        assert owner.asks().dips == (
            Dip(
                date(2026, 2, 17), date(2026, 2, 18),
                DayBalance(date(2026, 2, 17), Decimal("400.00")),
            ),
            Dip(
                _FEB_20, date(2026, 2, 24),
                DayBalance(date(2026, 2, 23), Decimal("250.00")),
            ),
        )

    def test_the_days_of_a_paycheck_that_ends_low_are_no_dip(self, owner):
        """$600.00 due Feb 20 and $600.00 in on Mar 2: low from Feb 20 to Mar 1.

        Feb 13's paycheck ends low.  Feb 27's does not, and its first three days are under.
        """
        owner.pays("600.00", _FEB_20)
        owner.gets("600.00", _MAR_2)

        goes = owner.asks()

        assert _low(goes) == [([(_FEB_13, "100.00")], _FEB_27, True)]
        assert goes.dips == (
            Dip(_FEB_27, date(2026, 3, 1), DayBalance(_FEB_27, Decimal("400.00"))),
        )


class TestMoneyFromSavings:
    """What brings checking back to $0.00, and how it goes then."""

    def test_enough_for_the_worst_day_by_the_first(self, owner):
        """$1,200.00 due Feb 20 and $100.00 due Mar 2, then $900.00 in on Mar 13.

        Ends 1,000, -200, -300, then 600: $300.00, needed by Feb 20.  With it they are 1,000,
        100, 0, 900: two in a row still under $500.00, short by 400 and by 500.
        """
        owner.pays("1200.00", _FEB_20)
        owner.pays("100.00", _MAR_2)
        owner.gets("900.00", _MAR_13)

        goes = owner.asks()

        assert _ends(goes) == ["1000.00", "-200.00", "-300.00"] + ["600.00"] * 5
        assert goes.first_short == DayBalance(_FEB_20, Decimal("-200.00"))
        assert (goes.lowest.day, goes.lowest.short_by) == (_MAR_2, Decimal("300.00"))
        then = goes.once_back_to_zero
        assert _ends(then) == ["1000.00", "100.00", "0.00"] + ["900.00"] * 5
        assert then.each_day[date(2026, 2, 19)] == Decimal("1000.00")
        assert (then.first_short, then.once_back_to_zero) == (None, None)
        assert _low(then) == [([(_FEB_13, "400.00"), (_FEB_27, "500.00")], _MAR_13, False)]
        assert _less(then) == ("400.00", _FEB_13, None)

    def test_it_can_leave_only_bunched_bills(self, owner):
        """$1,300.00 due Feb 20, $700.00 in on Feb 27: -300 and 400 on; with $300.00, 0 and 700."""
        owner.pays("1300.00", _FEB_20)
        owner.gets("700.00", _FEB_27)

        goes = owner.asks()

        assert goes.is_bigger_problem
        assert _less(goes) == ("800.00", _FEB_13, None)
        then = goes.once_back_to_zero
        assert _ends(then) == ["1000.00", "0.00"] + ["700.00"] * 6
        assert _low(then) == [([(_FEB_13, "500.00")], _FEB_27, True)]
        assert not then.is_bigger_problem


class TestWithAPurchaseInThePlan:
    """The purchase is money going out that he can still put off."""

    def test_putting_it_off_is_moving_it(self, owner):
        """$600.00 bought Feb 20, and nothing else in that paycheck to move."""
        owner.gets("600.00", _FEB_27)

        goes = owner.asks(tried=owner.names(owner.checking, "600.00", _FEB_20))

        assert _low(goes) == [([(_FEB_13, "100.00")], _FEB_27, True)]

    def test_not_in_another_paycheck(self, seed_user, owner, card):
        """Bought Feb 5, it is none of what can wait in the Feb 13 paycheck."""
        one_off_payment(seed_user, card, owner.periods[3], "500.00", _FEB_20)
        owner.gets("500.00", _FEB_27)

        goes = owner.asks(tried=owner.names(owner.checking, "100.00", TODAY))

        assert _low(goes) == [([(_FEB_13, "100.00")], _FEB_27, False)]

    def test_what_unplanned_money_covers_is_counted_once(self, seed_user, owner, card):
        """$600.00 bought today out of $300.00 set aside, and $550.00 due on the card Feb 10.

        1,000 - 600 - 550 = -$150.00, $650.00 under.  What can wait is the $600.00 alone: the
        $300.00 is part of it now.
        """
        set_aside(seed_user, owner.periods[2], amount="300.00")
        one_off_payment(seed_user, card, owner.periods[2], "550.00", _FEB_10)
        owner.gets("1000.00", _FEB_13)
        tried = owner.names(
            owner.checking, "600.00", TODAY, OneTimeAnswerEnum.COMES_OUT,
        )

        assert _low(owner.asks(tried=tried)) == [([(_JAN_30, "650.00")], _FEB_13, False)]


class TestHowFarItLooks:
    """Six months of paychecks, and one more only to see whether the last is followed by a good
    one."""

    @pytest.fixture(name="later")
    def _later(self, seed_user, seed_periods):
        """The same owner with ten more paychecks saved: the thirteenth begins Jul 17."""
        assert len(seed_periods) == 10
        extend_pay_periods(seed_user["user"].id, 10)
        db.session.commit()
        return _Planner(seed_user, all_periods(seed_user["user"].id))

    def test_the_last_one_is_low_and_the_next_is_good(self, later):
        """$600.00 due Jul 20, and $600.00 in on Jul 31, the first day past those looked at."""
        later.pays("600.00", date(2026, 7, 20))
        later.gets("600.00", _JUL_31)

        goes = later.asks()

        assert (len(goes.paychecks), goes.last_day) == (13, date(2026, 7, 30))
        assert max(goes.each_day) == date(2026, 7, 30)
        assert _low(goes) == [([(_JUL_17, "100.00")], _JUL_31, True)]

    def test_the_last_one_is_low_and_so_is_the_next(self, later):
        """$500.00 more is due Jul 31: two in a row.

        Spending less is for those looked at alone: 100 / 12 by the thirteenth, and not the
        600 / 13 the one past it would ask.
        """
        later.pays("600.00", date(2026, 7, 20))
        later.pays("500.00", _JUL_31)

        goes = later.asks()

        assert _low(goes) == [([(_JUL_17, "100.00"), (_JUL_31, "600.00")], None, False)]
        assert goes.spend_less == SpendLess(
            Decimal("8.34"), goes.paychecks[1].period, leaves_low=None,
        )

    def test_one_low_past_them_alone_is_not_told(self, later):
        """$600.00 due Jul 31, in the fourteenth."""
        later.pays("600.00", _JUL_31)

        goes = later.asks()

        assert (goes.low, goes.spend_less) == ((), None)
