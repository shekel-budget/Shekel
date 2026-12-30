"""A pass that holds a purchase nobody has saved gives the balances saving it would (step#7085).

Each case reads every balance of every account, every day from before the purchase to ten weeks
past the last saved paycheck, on a pass that holds the purchase; then saves the same purchase as
the app would hold it on that day, and reads them all again.  The two are equal to the cent.
What the purchase is saved as is the whole of it: bought from checking today, a bill marked
paid today; on a later day, one still to pay; on a card today, a purchase nobody has seen post.

**The days.**  Paydays are Jan 2, 16 and 30, Feb 13 and 27 2026 and every 14 days on, the last
saved one May 8.  Every pass is held at **Feb 5**, a week into the Jan 30 paycheck.  Checking
holds $1,000.00.  Where money is set aside for one-time expenses it is $300.00 in the Jan 30
and the Feb 13 paychecks, so with nothing bought checking holds $1,000.00 on Feb 5, $700.00
from Feb 6 (what is planned leaves tomorrow at the earliest) and $400.00 from Feb 13.  The
card closes on the 5th and falls due on the 27th.  Every figure is worked by hand in the case
that asserts it.
"""

from dataclasses import MISSING, fields, replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum, OneTimeAnswerEnum, TxnTypeEnum
from app.exceptions import ForeignAccountError
from app.extensions import db
from app.models.account import Account
from app.services.balance_at import (
    BalanceContext,
    balance_at,
    card_rewards,
    grid_balance_view,
)
from app.services.cash_ledger import taken_by
from app.services.one_time_answer import state_terms, terms_when_added
from app.services.tried_purchase import tried_purchase
from tests._card_payments import worked_out_payment
from tests._card_terms import a_visa, at_29_percent, visa_earning_cash_back, visa_opened_owing
from tests._cards import add_savings
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._events import bought, paid
from tests._test_helpers import create_loan_account, one_off_row_of, paycheck_holding
from tests._typed_balances import say_checking_holds, true_up_card
from tests._unplanned import bought_once, set_aside

_TODAY = date(2026, 2, 5)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_20 = date(2026, 2, 20)
_MAR_27 = date(2026, 3, 27)

#: Before the first payday, and ten weeks past the end of the last saved paycheck, May 21.
_FIRST, _LAST = date(2026, 1, 1), date(2026, 7, 31)
_EVERY_DAY = [
    _FIRST + timedelta(days=number) for number in range((_LAST - _FIRST).days + 1)
]


def _feb(day):
    """The civil day *day* of February 2026."""
    return date(2026, 2, day)


def _each_day(ctx):
    """``{(account's name, day): what it holds}`` for every account of the pass's owner."""
    accounts = db.session.query(Account).filter_by(user_id=ctx.user_id).order_by(Account.id)
    return {
        (account.name, day): balance_at(account, ctx, day)
        for account in accounts for day in _EVERY_DAY
    }


def _sets_aside(seed_user, *periods, name="Unplanned"):
    """$300.00 for one-time expenses in every paycheck: ``(item, row of each of periods)``."""
    return set_aside(seed_user, *periods, name=name, amount="300.00")


def _held(balances, account, *days):
    """What *account* holds at the end of each of *days*, of *balances*."""
    return [balances[account.name, day] for day in days]


def _dollars(*figures):
    """*figures* as money."""
    return [Decimal(figure) for figure in figures]


class _Owner:
    """The owner on Feb 5, who tries a purchase and then makes it.

    Attributes:
        checking: His checking account, holding $1,000.00.
        periods: His saved paychecks, payday ascending.
    """

    def __init__(self, seed_user, periods):
        """Stand on the owner's seeded books."""
        self._seeded = seed_user
        self.checking = seed_user["account"]
        self.periods = periods

    def opens(self, tried=None):
        """A read pass held at Feb 5, on what is stored now."""
        return BalanceContext.build(self._seeded["user"].id, as_of=_TODAY, tried=tried)

    def types_what_checking_holds(self, holds):
        """Type *holds* for checking on Feb 5."""
        say_checking_holds(self._seeded, holds, _TODAY)

    def balances(self):
        """Every balance with nothing being tried, read afresh."""
        db.session.expire_all()
        return _each_day(self.opens())

    def trying(self, account, amount, day, picked=None):
        """The pass that holds a purchase of *amount* from *account* on *day*, read afresh."""
        db.session.expire_all()
        return self.opens(tried_purchase(account, Decimal(amount), day, self.opens(), picked))

    def tries(self, account, amount, day):
        """Every balance with a purchase of *amount* from *account* on *day* being tried."""
        return _each_day(self.trying(account, amount, day))

    def adds(self, account, amount, day, *, is_envelope=False):
        """The same purchase added for real, as the app's form adds it on Feb 5, still to pay."""
        period = paycheck_holding(self.periods, day)
        row = one_off_row_of(
            period, name="Bought", amount=amount, is_envelope=is_envelope, due_date=day,
            user_id=self._seeded["user"].id, account_id=account.id,
            scenario_id=self._seeded["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=self._seeded["categories"]["Groceries"].id,
        )
        state_terms(row, terms_when_added(
            is_income=False, payday=period.start_date, today=_TODAY,
        ))
        db.session.commit()
        return row

    def swipes(self, card, amount):
        """The same purchase made on *card* on Feb 5, which nobody has seen post."""
        row = self.adds(card, amount, _TODAY, is_envelope=True)
        bought(row, Decimal(amount), _TODAY)
        db.session.commit()


@pytest.fixture(name="owner")
def _owner(seed_user, seed_periods):
    """The owner on Feb 5, holding $1,000.00 in checking."""
    return _Owner(seed_user, seed_periods)


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods):
    """$300.00 set aside in the Jan 30 paycheck and in the Feb 13 one."""
    _item, rows = _sets_aside(seed_user, *seed_periods[2:4])
    return rows


@pytest.mark.usefixtures("unplanned")
class TestFromChecking:
    """What checking holds on each day, bought today or later."""

    @pytest.mark.parametrize("amount, from_tomorrow, from_feb_10, from_feb_13", [
        # $80.00 is inside the $300.00, so 300 - 80 = $220.00 of it is still held from Feb 6:
        # 1000 - 220 = 780; the $80.00 goes on Feb 10, 700; Feb 13's $300.00, 400.
        ("80.00", "780.00", "700.00", "400.00"),
        # $400.00 is $100.00 more than was set aside, so none is held: 1000; 600; 300.
        ("400.00", "1000.00", "600.00", "300.00"),
    ])
    def test_later_in_this_paycheck_it_comes_out_of_unplanned(
        self, owner, amount, from_tomorrow, from_feb_10, from_feb_13,
    ):
        """Bought Feb 10: as an expense added for that day, still to pay."""
        tried = owner.tries(owner.checking, amount, _FEB_10)
        owner.adds(owner.checking, amount, _FEB_10)

        assert tried == owner.balances()
        assert _held(
            tried, owner.checking, _TODAY, _feb(6), _feb(9), _FEB_10, _FEB_13,
        ) == _dollars("1000.00", from_tomorrow, from_tomorrow, from_feb_10, from_feb_13)

    def test_in_a_paycheck_not_begun_it_is_on_top_of_unplanned(self, owner):
        """$80.00 on Feb 20: all $300.00 of each paycheck stays held, 400 - 80 = $320.00."""
        tried = owner.tries(owner.checking, "80.00", _FEB_20)
        owner.adds(owner.checking, "80.00", _FEB_20)

        assert tried == owner.balances()
        assert _held(tried, owner.checking, _feb(6), _FEB_13, _feb(19), _FEB_20) == _dollars(
            "700.00", "400.00", "400.00", "320.00",
        )

    @pytest.mark.parametrize("is_typed_today", [True, False])
    @pytest.mark.parametrize("amount, today, from_tomorrow", [
        # 1000 - 80 today, and 300 - 80 = $220.00 held from tomorrow: 920 - 220.
        ("80.00", "920.00", "700.00"),
        # 1000 - 400 today, and nothing left to hold.
        ("400.00", "600.00", "600.00"),
    ])
    def test_today_it_is_gone_today_as_one_marked_paid_is(
        self, owner, is_typed_today, amount, today, from_tomorrow,
    ):
        """On top of a balance typed today too, which a purchase made after it is not in."""
        if is_typed_today:
            owner.types_what_checking_holds("1000.00")
        tried = owner.tries(owner.checking, amount, _TODAY)
        paid(owner.adds(owner.checking, amount, _TODAY), on=_TODAY)
        db.session.commit()

        assert tried == owner.balances()
        assert _held(tried, owner.checking, _feb(4), _TODAY, _feb(6)) == _dollars(
            "1000.00", today, from_tomorrow,
        )

    def test_one_still_to_pay_today_differs_today_alone(self, owner):
        """An unpaid $80.00 bill leaves tomorrow at the earliest, so today it hides $80.00.

        That is why the purchase is no unpaid row: with $50.00 in checking today and pay
        tomorrow, the bill would read as never short.
        """
        tried = owner.tries(owner.checking, "80.00", _TODAY)
        owner.adds(owner.checking, "80.00", _TODAY)
        unpaid = owner.balances()

        assert {
            key: (tried[key], unpaid[key]) for key in tried if tried[key] != unpaid[key]
        } == {(owner.checking.name, _TODAY): (Decimal("920.00"), Decimal("1000.00"))}


class TestMoneySetAsideInMoreThanOneRow:
    """It takes from the money set aside as a saved expense does, last of all of them."""

    def test_two_rows_in_one_paycheck(self, seed_user, owner):
        """The first with 300 - 20 = $280.00 to use, and another $300.00 set up since.

        A $250.00 repair takes $250.00 of the first.  $100.00 tried takes the $30.00 left of it
        and $70.00 of the second, so 300 - 70 = $230.00 is held: 1000 - 20 - 250 - 230 = $500.00
        from Feb 6, and $400.00 once the $100.00 goes on Feb 10.
        """
        running = owner.periods[2]
        first_item, (first,) = _sets_aside(seed_user, running)
        spend_on_payday(first, "20.00")
        first_item.archive(_TODAY)
        db.session.commit()
        _item, (second,) = _sets_aside(seed_user, running, name="Surprises")
        repair = bought_once(
            seed_user, running, "Repair", planned="250.00", is_envelope=False,
        )

        trying = owner.trying(owner.checking, "100.00", _FEB_10)
        assert [
            [(one.expense, one.amount) for one in taken_by(row, trying.amounts())]
            for row in (first, second)
        ] == [
            [(repair, Decimal("250.00")), (trying.tried, Decimal("30.00"))],
            [(trying.tried, Decimal("70.00"))],
        ]
        tried = _each_day(trying)
        owner.adds(owner.checking, "100.00", _FEB_10)

        assert tried == owner.balances()
        assert _held(tried, owner.checking, _feb(6), _FEB_10) == _dollars("500.00", "400.00")

    def test_what_the_last_paycheck_carried_in(self, seed_user, owner):
        """300 + 300 = $600.00 held in this one, and $400.00 of it bought Feb 10.

        1000 - 200 = $800.00 from Feb 6, and $400.00 from Feb 10.
        """
        ended, running = owner.periods[1:3]
        _sets_aside(seed_user, ended, running)
        press_carry_forward(seed_user, ended, running)

        tried = owner.tries(owner.checking, "400.00", _FEB_10)
        owner.adds(owner.checking, "400.00", _FEB_10)

        assert tried == owner.balances()
        assert _held(tried, owner.checking, _feb(6), _FEB_10) == _dollars("800.00", "400.00")

    @pytest.mark.usefixtures("unplanned")
    def test_one_closed_that_carried_the_rest_on(self, seed_user, owner):
        """This paycheck's is closed, so $80.00 of it bought Feb 10 carries $80.00 less on.

        Nothing is held from Feb 6, $1,000.00; $920.00 from Feb 10; and the Feb 13 one holds
        300 + 220 = $520.00, so $400.00, as it would be with nothing bought.
        """
        press_carry_forward(seed_user, *owner.periods[2:4])

        tried = owner.tries(owner.checking, "80.00", _FEB_10)
        owner.adds(owner.checking, "80.00", _FEB_10)

        assert tried == owner.balances()
        assert _held(tried, owner.checking, _feb(6), _FEB_10, _FEB_13) == _dollars(
            "1000.00", "920.00", "400.00",
        )


class TestOnACardToday:
    """A purchase nobody has seen post: on top of any balance typed for the card."""

    @pytest.mark.usefixtures("unplanned")
    def test_it_is_owed_on_top_of_the_balance_typed_today(self, seed_user, owner):
        """$200.00 typed today and $80.00 tried: the card owes $280.00, paid on Feb 13.

        Checking holds 300 - 80 = $220.00 from Feb 6, so $780.00, and on Feb 13 gives up the
        next $300.00 and the $280.00: $200.00.  With nothing bought it is 700 - 300 - 200, the
        same: the money was set aside for it.
        """
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        true_up_card(card, "200.00", _TODAY)
        without = owner.balances()

        tried = owner.tries(card, "80.00", _TODAY)
        owner.swipes(card, "80.00")

        assert tried == owner.balances()
        assert _held(tried, card, _feb(4), _TODAY, _feb(12), _FEB_13) == _dollars(
            "0.00", "-280.00", "-280.00", "0.00",
        )
        assert _held(tried, owner.checking, _TODAY, _feb(6), _FEB_13) == _dollars(
            "1000.00", "780.00", "200.00",
        )
        assert _held(without, owner.checking, _feb(6), _FEB_13) == _dollars("700.00", "200.00")

    def test_its_cash_back_waits_for_it_to_post(self, seed_user, owner):
        """$1,100.00 at 2.00% is $22.00, earned tomorrow and not today.

        With the $3.00 the card holds that is $25.00 at the end of Feb 6, which the card redeems
        on Feb 7: $1,100.00 is owed on Feb 5 and 6, and $1,075.00 from Feb 7.
        """
        card = visa_earning_cash_back(seed_user)
        trying = owner.trying(card, "1100.00", _TODAY)

        assert card_rewards(card, trying).balance == Decimal("3.00")
        tried = _each_day(trying)
        owner.swipes(card, "1100.00")

        assert tried == owner.balances()
        assert _held(tried, card, _TODAY, _feb(6), _feb(7)) == _dollars(
            "-1100.00", "-1100.00", "-1075.00",
        )

    def test_on_the_day_the_card_was_added_it_counts_from_the_next(self, seed_user, owner):
        """Added today owing $250.00: the $80.00 is owed from Feb 6, the first day it can be."""
        card = visa_opened_owing(seed_user, "250.00", _TODAY)
        db.session.commit()

        tried = owner.tries(card, "80.00", _TODAY)
        owner.swipes(card, "80.00")

        assert tried == owner.balances()
        assert _held(tried, card, _TODAY, _feb(6)) == _dollars("-250.00", "-330.00")

    def test_a_bill_there_today_would_have_cost_nothing(self, seed_user, owner):
        """$200.00 typed today is taken to hold a bill dated today, so it moves $0.00.

        Tried, the same $80.00 is owed on every day from today.  Nothing pays this card.
        """
        card = visa_earning_cash_back(seed_user)
        true_up_card(card, "200.00", _TODAY)
        without = owner.balances()

        tried = owner.tries(card, "80.00", _TODAY)
        owner.adds(card, "80.00", _TODAY)

        assert owner.balances() == without
        assert tried == {
            (name, day): held - Decimal("80.00")
            if name == card.name and day >= _TODAY else held
            for (name, day), held in without.items()
        }


class TestOnACardLater:
    """An expense planned on the card for that day: its statement, its payment and its interest."""

    @pytest.mark.parametrize("bought_on, redeemed_on, paid_on", [
        # The day the statement closes, so it is on that statement, due Mar 27.
        (date(2026, 3, 5), date(2026, 3, 6), _MAR_27),
        # The day after, so it is on the one closing Apr 5, due Apr 27.
        (date(2026, 3, 6), date(2026, 3, 7), date(2026, 4, 27)),
    ])
    def test_the_statement_it_is_on_is_the_one_that_pays_it(
        self, seed_user, owner, bought_on, redeemed_on, paid_on,
    ):
        """$1,100.00 earns $22.00, which with $3.00 is redeemed the next day: $1,075.00 to pay."""
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
        )

        tried = owner.tries(card, "1100.00", bought_on)
        owner.adds(card, "1100.00", bought_on)

        assert tried == owner.balances()
        day_before = paid_on - timedelta(days=1)
        assert _held(tried, card, bought_on, redeemed_on, day_before, paid_on) == _dollars(
            "-1100.00", "-1075.00", "-1075.00", "0.00",
        )
        assert _held(tried, owner.checking, day_before, paid_on) == _dollars("1000.00", "-75.00")

    def test_paid_the_minimum_it_is_charged_interest(self, seed_user, owner):
        """$800.00 on Mar 3 at 29%, and $25.00 of it paid on Mar 27.

        The Mar 5 statement is not paid in full, so the $775.00 left accrues on all 31 days of
        the cycle closing Apr 5: x 0.024925941 = 19.317604, owed from that day.
        775.00 + 19.32 = $794.32.
        """
        card = at_29_percent(a_visa(seed_user))
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT, on_due_dates=True,
        )
        bought_on = date(2026, 3, 3)

        tried = owner.tries(card, "800.00", bought_on)
        owner.adds(card, "800.00", bought_on)

        assert tried == owner.balances()
        assert _held(
            tried, card, bought_on, _MAR_27, date(2026, 4, 4), date(2026, 4, 5),
        ) == _dollars("-800.00", "-775.00", "-775.00", "-794.32")
        assert _held(tried, owner.checking, _MAR_27) == _dollars("975.00")


class TestWhichSideItIsOn:
    """The side adding it for real would put it on, unless its owner says otherwise."""

    @pytest.mark.parametrize("day, picked, comes_out_of_its_paycheck", [
        (_TODAY, None, True),
        (_feb(12), None, True),
        (_FEB_13, None, False),
        (_TODAY, OneTimeAnswerEnum.ON_TOP, False),
        (_FEB_13, OneTimeAnswerEnum.COMES_OUT, True),
    ])
    def test_the_paycheck_it_comes_out_of(self, owner, day, picked, comes_out_of_its_paycheck):
        """Out of the running paycheck's money, on top of the money of one that begins Feb 13."""
        tried = tried_purchase(owner.checking, Decimal("80.00"), day, owner.opens(), picked)

        assert tried.comes_out_of == (
            paycheck_holding(owner.periods, day).id if comes_out_of_its_paycheck else None
        )

    @pytest.mark.usefixtures("unplanned")
    def test_the_switch_moves_the_balance(self, owner):
        """$80.00 on Feb 10 on top of the $300.00: 700 - 80 = $620.00, not $700.00."""
        on_top = owner.trying(
            owner.checking, "80.00", _FEB_10, OneTimeAnswerEnum.ON_TOP,
        )

        assert balance_at(owner.checking, on_top, _FEB_10) == Decimal("620.00")


class TestNothingElseMoves:
    """The purchase is on its own pass and nowhere else."""

    @staticmethod
    def _stored():
        """Every row of every table, by its table."""
        db.session.expire_all()
        return {
            table.fullname: db.session.execute(
                table.select().order_by(*table.primary_key.columns),
            ).all()
            for table in db.metadata.sorted_tables
        }

    @pytest.mark.usefixtures("unplanned")
    def test_nothing_is_written(self, seed_user, owner):
        """Every balance read with it, and the session flushed: each row is as it was."""
        card = visa_earning_cash_back(seed_user)
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        before = self._stored()

        for account in (seed_user["account"], card):
            owner.tries(account, "80.00", _TODAY)
        db.session.commit()

        assert self._stored() == before

    @pytest.mark.usefixtures("unplanned")
    def test_the_pass_without_it_answers_as_before(self, owner):
        """Two passes open at once, the first read before and after the second.

        1000 - 300 = $700.00 on Feb 6 without it, and 1000 - 400 = $600.00 with it.
        """
        plain = owner.opens()
        before = _each_day(plain)
        trying = owner.opens(tried_purchase(owner.checking, Decimal("400.00"), _TODAY, plain))
        tried = _each_day(trying)

        assert _held(tried, owner.checking, _feb(6)) == _dollars("600.00")
        assert _held(before, owner.checking, _feb(6)) == _dollars("700.00")
        assert _each_day(plain) == before
        assert not [
            kept.name for kept in fields(BalanceContext)
            if kept.default_factory is not MISSING
            and getattr(plain, kept.name) is getattr(trying, kept.name)
        ]

    def test_the_budget_grid_has_no_column_for_it(self, owner):
        """A reader that files money by its row fails on it, and never leaves it out."""
        with pytest.raises(AttributeError, match="TriedPurchase"):
            grid_balance_view(owner.checking, owner.trying(owner.checking, "80.00", _TODAY))


class TestWhatIsRefused:
    """A purchase no pass is opened with, each refused before a balance is read."""

    def test_another_owners_account(self, owner, seed_second_user):
        """No pass folds an account of somebody else's."""
        ours = tried_purchase(owner.checking, Decimal("80.00"), _TODAY, owner.opens())

        with pytest.raises(ForeignAccountError, match="given a purchase to try"):
            owner.opens(replace(ours, account=seed_second_user["account"]))

    def test_a_day_that_has_passed(self, owner):
        """Feb 4, on a pass held at Feb 5; Feb 5 itself is the first that is taken."""
        yesterday = tried_purchase(owner.checking, Decimal("80.00"), _feb(4), owner.opens())

        with pytest.raises(ValueError, match="2026-02-04 is before 2026-02-05"):
            owner.opens(yesterday)

    @pytest.mark.parametrize("day", [date(2026, 1, 1), date(2026, 5, 22)])
    def test_a_day_no_saved_paycheck_covers(self, owner, day):
        """The day before the first payday, and the day after the last paycheck ends."""
        with pytest.raises(ValueError, match="No saved paycheck covers"):
            tried_purchase(owner.checking, Decimal("80.00"), day, owner.opens())

    @pytest.mark.parametrize("add_account", [
        add_savings, lambda seed_user: create_loan_account(seed_user, db.session),
    ])
    def test_an_account_nothing_is_bought_from(self, seed_user, owner, add_account):
        """Savings and a loan: a purchase is made from checking or on a card."""
        account = add_account(seed_user)

        with pytest.raises(ValueError, match="from checking or on a card"):
            tried_purchase(account, Decimal("80.00"), _TODAY, owner.opens())
