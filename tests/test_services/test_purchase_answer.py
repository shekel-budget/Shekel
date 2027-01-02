"""Whether an owner can afford a purchase, and the figures that say why (step#7085).

What a pass holding the purchase gives each day is ``test_a_purchase_being_tried.py``'s.  Here
are the answer and its reason: which day is the lowest, which the first short, what the plan
was already, what Unplanned money covers, the day a card is paid and what savings hold.

**The days** are the shared owner's (``tests/_owner_trying.py``): today is Feb 5, a week into the
Jan 30 paycheck, checking holds $1,000.00 and the last saved paycheck ends May 21.  Where money
is set aside for one-time expenses it is $300.00 in the Jan 30 and the Feb 13 paychecks, so with
nothing else planned checking holds $1,000.00 today, $700.00 from Feb 6 and $400.00 from Feb 13.
His Low Balance Threshold is $500.00.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum, OneTimeAnswerEnum
from app.exceptions import ForeignAccountError
from app.extensions import db
from app.services.months_ahead import DayBalance
from app.services.pay_period_admin import extend_pay_periods
from app.services.purchase_answer import (
    OutOfUnplanned,
    PaycheckEnd,
    Verdict,
    accounts_to_try,
    purchase_answer,
)
from tests._card_payments import payment_due, type_over_payment, worked_out_payment
from tests._card_terms import a_visa
from tests._cards import add_savings
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._owner_trying import TODAY, OwnerTrying
from tests._test_helpers import all_periods, create_account_of_type
from tests._unplanned import set_aside

_FEB_6 = date(2026, 2, 6)
_FEB_8 = date(2026, 2, 8)
_FEB_9 = date(2026, 2, 9)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_20 = date(2026, 2, 20)
_MAR_3 = date(2026, 3, 3)
_MAR_27 = date(2026, 3, 27)
_BOOKS_OPEN = date(2026, 1, 2)

#: The last day of each saved paycheck from the running one on.
_ENDS = [date(2026, 2, 12) + timedelta(days=14 * number) for number in range(8)]


def _held(day, balance):
    """What checking holds at the end of *day*."""
    return DayBalance(day, Decimal(balance))


def _goes(lowest, first_short=None):
    """A plan at its *lowest* and *first_short*, each ``(day, balance)``."""
    return _held(*lowest), None if first_short is None else _held(*first_short)


def _way(plan):
    """The two days of *plan* an answer is told by, as :func:`_goes` states them."""
    return plan.lowest, plan.first_short


class _Asker(OwnerTrying):
    """The owner on Feb 5, who asks whether he can afford something."""

    def asks(self, amount, day=TODAY, *, on=None, picked=None):
        """The answer for *amount* on *day*, from checking or *on* a card, read afresh."""
        db.session.expire_all()
        account = self.checking if on is None else on
        return purchase_answer(
            self.names(account, amount, day, picked), self.opens(), Decimal("500.00"),
        )


@pytest.fixture(name="owner")
def _owner(seed_user, seed_periods):
    """The owner on Feb 5, holding $1,000.00 in checking."""
    return _Asker(seed_user, seed_periods)


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods):
    """$300.00 set aside in the Jan 30 paycheck and in the Feb 13 one."""
    _item, rows = set_aside(seed_user, *seed_periods[2:4], amount="300.00")
    return rows


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A savings account holding $100.00 on every day."""
    account = add_savings(seed_user, observed_on=_BOOKS_OPEN)
    db.session.commit()
    return account


class TestTheLine:
    """Yes down to the threshold, low down to $0.00, no under it."""

    @pytest.mark.parametrize("amount, lowest, verdict", [
        ("500.00", "500.00", Verdict.YES),
        ("500.01", "499.99", Verdict.LOW),
        ("1000.00", "0.00", Verdict.LOW),
    ])
    def test_a_plan_that_is_never_short(self, owner, amount, lowest, verdict):
        """$1,000.00 less the purchase, the same on every day from today."""
        answer = owner.asks(amount)

        assert answer.verdict is verdict
        assert _way(answer.checking.with_it) == _goes((TODAY, lowest))
        assert _way(answer.checking.without_it) == _goes((TODAY, "1000.00"))
        assert answer.checking.is_worse_later
        assert answer.in_savings is None

    def test_a_cent_short(self, owner):
        """1000.00 - 1000.01 = -$0.01, today."""
        answer = owner.asks("1000.01")

        assert answer.verdict is Verdict.NO
        assert _way(answer.checking.with_it) == _goes((TODAY, "-0.01"), (TODAY, "-0.01"))
        assert answer.checking.with_it.first_short.short_by == Decimal("0.01")
        assert answer.checking.without_it.lowest.short_by == Decimal("0.00")

    def test_the_answer_is_about_the_owners_own_threshold(self, owner):
        """$700.00 left is a yes at $500.00 and low at $700.01."""
        tried = owner.names(owner.checking, "300.00", TODAY)

        assert [
            purchase_answer(tried, owner.opens(), Decimal(low)).verdict
            for low in ("500.00", "700.01")
        ] == [Verdict.YES, Verdict.LOW]

    def test_it_makes_the_plan_short_later(self, owner):
        """An $800.00 bill on Mar 3 leaves $200.00, and $300.00 on Feb 20 is $100.00 too much."""
        owner.adds(owner.checking, "800.00", _MAR_3)

        answer = owner.asks("300.00", _FEB_20)

        assert answer.verdict is Verdict.NO
        assert _way(answer.checking.with_it) == _goes((_MAR_3, "-100.00"), (_MAR_3, "-100.00"))
        assert _way(answer.checking.without_it) == _goes((_MAR_3, "200.00"))
        assert not answer.checking.is_short_sooner

    def test_short_in_the_middle_of_a_paycheck_alone(self, owner):
        """$950.00 due Feb 8 goes out Feb 9 and $500.00 comes in on Feb 10, inside one paycheck.

        Feb 8 is a Sunday.  With $60.00 bought today: 940, -$10.00 from Feb 9, $490.00 from
        Feb 10.  No paycheck ends short: $490.00 at each, and $550.00 without it.
        """
        owner.adds(owner.checking, "950.00", _FEB_8)
        owner.adds(owner.checking, "500.00", _FEB_10, is_income=True)

        answer = owner.asks("60.00")

        assert answer.verdict is Verdict.NO
        assert _way(answer.checking.with_it) == _goes((_FEB_9, "-10.00"), (_FEB_9, "-10.00"))
        assert _way(answer.checking.without_it) == _goes((_FEB_9, "50.00"))
        assert answer.checking.ends == tuple(
            PaycheckEnd(day, Decimal("490.00"), Decimal("550.00")) for day in _ENDS
        )


@pytest.mark.usefixtures("unplanned")
class TestAPlanAlreadyShort:
    """A $450.00 bill on Mar 3 takes checking from $400.00 to -$50.00 with nothing bought."""

    _WITHOUT_IT = _goes((_MAR_3, "-50.00"), (_MAR_3, "-50.00"))

    @pytest.fixture(autouse=True)
    def _bill(self, owner):
        """The bill, on every case."""
        owner.adds(owner.checking, "450.00", _MAR_3)

    def test_it_is_a_no_though_the_purchase_moves_nothing(self, owner):
        """$80.00 today, inside the $300.00: 920 today, then 700, 400 and -50 as before."""
        answer = owner.asks("80.00")

        assert answer.verdict is Verdict.NO
        assert _way(answer.checking.with_it) == self._WITHOUT_IT
        assert _way(answer.checking.without_it) == self._WITHOUT_IT
        assert not answer.checking.is_worse_later
        assert answer.unplanned == OutOfUnplanned(
            "Unplanned", covered=Decimal("80.00"), left=Decimal("220.00"), is_all=True,
        )

    def test_the_purchase_makes_it_worse(self, owner):
        """$400.00 today is $100.00 past the $300.00: 600, 600, 300, then -$150.00 on Mar 3."""
        answer = owner.asks("400.00")

        assert answer.verdict is Verdict.NO
        assert _way(answer.checking.with_it) == _goes((_MAR_3, "-150.00"), (_MAR_3, "-150.00"))
        assert _way(answer.checking.without_it) == self._WITHOUT_IT
        assert answer.checking.is_worse_later
        assert not answer.checking.is_short_sooner

    def test_the_purchase_makes_it_short_sooner(self, owner):
        """$450.00 on Feb 20, on top of that paycheck's $300.00: -$50.00 then, -$500.00 Mar 3."""
        answer = owner.asks("450.00", _FEB_20)

        assert answer.verdict is Verdict.NO
        assert _way(answer.checking.with_it) == _goes((_MAR_3, "-500.00"), (_FEB_20, "-50.00"))
        assert _way(answer.checking.without_it) == self._WITHOUT_IT
        assert answer.checking.is_short_sooner


class TestTheDaysLookedAt:
    """Every day from today to the end of the 13th paycheck counted from the purchase's."""

    def test_a_short_day_before_a_purchase_months_ahead(self, owner):
        """-$100.00 on Feb 20, $1,900.00 from Feb 27, and $50.00 bought on Apr 14."""
        owner.adds(owner.checking, "1100.00", _FEB_20)
        owner.adds(owner.checking, "2000.00", date(2026, 2, 27), is_income=True)

        answer = owner.asks("50.00", date(2026, 4, 14))

        short = _goes((_FEB_20, "-100.00"), (_FEB_20, "-100.00"))
        assert answer.verdict is Verdict.NO
        assert (_way(answer.checking.with_it), _way(answer.checking.without_it)) == (short, short)
        assert answer.checking.is_worse_later

    def test_one_near_the_last_paycheck_saved(self, owner):
        """Bought May 10: the days end where the saved paychecks do, May 21."""
        answer = owner.asks("300.00", date(2026, 5, 10))

        assert answer.checking.last_day == date(2026, 5, 21)
        assert answer.checking.ends == tuple(
            PaycheckEnd(
                day, Decimal("700.00" if day == _ENDS[-1] else "1000.00"), Decimal("1000.00"),
            )
            for day in _ENDS
        )

    @pytest.mark.parametrize("day, last_day, verdict", [
        # Jan 30 is the first of 13 paychecks, and the last begins 12 x 14 days on, Jul 17.
        (TODAY, date(2026, 7, 30), Verdict.YES),
        (date(2026, 2, 12), date(2026, 7, 30), Verdict.YES),
        # Counted from Feb 13's, the last begins Jul 31, the day of the bill.
        (_FEB_13, date(2026, 8, 13), Verdict.NO),
    ])
    def test_the_thirteenth_paycheck_is_the_last(
        self, seed_user, owner, day, last_day, verdict,
    ):
        """A $950.00 bill on Jul 31 leaves $50.00, which $100.00 bought makes -$50.00."""
        extend_pay_periods(seed_user["user"].id, 10)
        db.session.commit()
        later = _Asker(seed_user, all_periods(seed_user["user"].id))
        later.adds(owner.checking, "950.00", date(2026, 7, 31))

        answer = later.asks("100.00", day)

        assert answer.checking.last_day == last_day
        assert answer.verdict is verdict


class TestWhatUnplannedCovers:
    """How much of the purchase that money pays for, and what is left of it."""

    @pytest.mark.usefixtures("unplanned")
    @pytest.mark.parametrize("amount, covered, left, is_all", [
        ("300.00", "300.00", "0.00", True),
        ("300.01", "300.00", "0.00", False),
        ("100.00", "100.00", "200.00", True),
    ])
    def test_all_of_it_or_part(self, owner, amount, covered, left, is_all):
        """Of the $300.00 in the running paycheck."""
        assert owner.asks(amount).unplanned == OutOfUnplanned(
            "Unplanned", Decimal(covered), Decimal(left), is_all,
        )

    def test_none_of_it_where_the_rest_is_spent(self, owner, unplanned):
        """All $300.00 is spent already, so it covers $0.00 and $0.00 is left."""
        spend_on_payday(unplanned[0], "300.00")

        assert owner.asks("20.00").unplanned == OutOfUnplanned(
            "Unplanned", Decimal("0.00"), Decimal("0.00"), is_all=False,
        )

    @pytest.mark.usefixtures("unplanned")
    @pytest.mark.parametrize("day, picked", [
        (_FEB_20, None),
        (TODAY, OneTimeAnswerEnum.ON_TOP),
        (date(2026, 3, 2), OneTimeAnswerEnum.COMES_OUT),
    ])
    def test_nothing_is_said_where_it_covers_none(self, owner, day, picked):
        """On top by itself and by his word, and in a paycheck with nothing set aside."""
        assert owner.asks("20.00", day, picked=picked).unplanned is None

    @pytest.mark.usefixtures("unplanned")
    def test_nor_where_that_paychecks_is_closed(self, seed_user, owner):
        """What was left went on to the Feb 13 paycheck, so this one holds nothing now."""
        press_carry_forward(seed_user, *owner.periods[2:4])

        assert owner.asks("20.00").unplanned is None

    @pytest.mark.usefixtures("unplanned")
    def test_he_takes_it_out_of_a_paycheck_not_begun(self, owner):
        """$80.00 on Feb 20 out of the Feb 13 paycheck's $300.00: 700, then 400 to the end."""
        answer = owner.asks("80.00", _FEB_20, picked=OneTimeAnswerEnum.COMES_OUT)

        assert answer.unplanned == OutOfUnplanned(
            "Unplanned", Decimal("80.00"), Decimal("220.00"), is_all=True,
        )
        assert answer.checking.with_it.lowest == _held(_FEB_20, "400.00")
        assert answer.checking.without_it.lowest == _held(_FEB_13, "400.00")
        assert not answer.checking.is_worse_later


class TestOnACard:
    """Judged by the account that pays the card, on the day its payment takes the purchase."""

    @pytest.fixture(name="card")
    def _card(self, seed_user):
        """A card closing on the 5th and due on the 27th, owing nothing."""
        return a_visa(seed_user)

    def test_it_leaves_checking_with_the_cards_payment(self, seed_user, owner, card):
        """$600.00 today, and the whole card is paid on Feb 13: $400.00 from then."""
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        answer = owner.asks("600.00", on=card)

        assert answer.verdict is Verdict.LOW
        assert answer.checking.account == owner.checking
        assert _way(answer.checking.with_it) == _goes((_FEB_13, "400.00"))
        assert answer.card_paid_on == _FEB_13

    @pytest.fixture(name="paid_by_statement")
    def _paid_by_statement(self, seed_user, card):
        """The card, each statement paid on its due date."""
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
        )
        return card

    @pytest.mark.parametrize("day, paid_on, lowest", [
        # The day the statement closes, so it is on that one, due Mar 27.
        (date(2026, 3, 5), _MAR_27, (_MAR_27, "700.00")),
        # The day after, so it is on the next, due Apr 27.
        (date(2026, 3, 6), date(2026, 4, 27), (date(2026, 4, 27), "700.00")),
        # On the one closing May 5, due May 27: past May 21, the last day looked at.
        (date(2026, 4, 6), None, (TODAY, "1000.00")),
    ])
    def test_the_statement_it_is_on(self, owner, paid_by_statement, day, paid_on, lowest):
        """$300.00 on a card that pays each statement on its due date."""
        answer = owner.asks("300.00", day, on=paid_by_statement)

        assert answer.card_paid_on == paid_on
        assert _way(answer.checking.with_it) == _goes(lowest)

    def test_a_shortage_it_puts_off_is_still_a_no(self, seed_user, owner, card):
        """$1,050.00 set aside in this paycheck, and $500.00 coming in on Feb 10.

        Without it: 1000 - 1050 = -$50.00 on Feb 6 and $450.00 from Feb 10.  With $80.00 of that
        put on the card, 1000 - 970 = $30.00 on Feb 6, $530.00 on Feb 10, and $450.00 once the
        card is paid on Feb 13: no day is short, and the plan is short all the same.
        """
        set_aside(seed_user, owner.periods[2], amount="1050.00")
        owner.adds(owner.checking, "500.00", _FEB_10, is_income=True)
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        answer = owner.asks("80.00", on=card)

        assert answer.verdict is Verdict.NO
        assert _way(answer.checking.with_it) == _goes((_FEB_6, "30.00"))
        assert _way(answer.checking.without_it) == _goes((_FEB_6, "-50.00"), (_FEB_6, "-50.00"))

    def test_a_low_balance_it_puts_off_is_a_yes(self, seed_user, owner, card):
        """$550.00 set aside in this paycheck, and $500.00 coming in on Feb 10.

        Without it: 1000 - 550 = $450.00 on Feb 6, under the $500.00, and $950.00 from Feb 10.
        With $80.00 of that put on the card, 1000 - 470 = $530.00 on Feb 6 and $950.00 once the
        card is paid: where the purchase leaves checking is never low.
        """
        set_aside(seed_user, owner.periods[2], amount="550.00")
        owner.adds(owner.checking, "500.00", _FEB_10, is_income=True)
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        answer = owner.asks("80.00", on=card)

        assert answer.verdict is Verdict.YES
        assert _way(answer.checking.with_it) == _goes((_FEB_6, "530.00"))
        assert _way(answer.checking.without_it) == _goes((_FEB_6, "450.00"))

    @pytest.mark.usefixtures("unplanned")
    def test_paid_the_day_after_it_is_covered(self, seed_user, owner):
        """A card due on the 6th, $80.00 on it today, all of it out of Unplanned.

        From Feb 6 checking holds $80.00 less set aside and has paid the card $80.00: $700.00,
        as it would with nothing bought, so its balance alone names no day.
        """
        card = a_visa(seed_user, due_day=6)
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.CARD_BALANCE, on_due_dates=True,
        )

        answer = owner.asks("80.00", on=card)

        assert answer.card_paid_on == _FEB_6
        assert _way(answer.checking.with_it) == _way(answer.checking.without_it)
        assert not answer.checking.is_worse_later

    def test_a_payment_he_typed_over_does_not_take_it(self, seed_user, owner, card):
        """Feb 13's is $25.00 of his own, so Feb 27's is the first to pay any of it.

        Without it he pays $25.00 the card does not owe, and with it $300.00 less that.
        """
        payment = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        type_over_payment(payment_due(payment, _FEB_13), "25.00")

        answer = owner.asks("300.00", on=card)

        assert answer.card_paid_on == date(2026, 2, 27)
        assert _way(answer.checking.with_it) == _goes((date(2026, 2, 27), "700.00"))
        assert _way(answer.checking.without_it) == _goes((_FEB_13, "975.00"))

    def test_a_card_paid_from_savings_is_judged_by_them(self, seed_user, owner, card, savings):
        """$100.00 there and $130.00 on the card: -$30.00 on Feb 13, and no other savings."""
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.CARD_BALANCE, paid_from=savings,
        )

        answer = owner.asks("130.00", on=card)

        assert answer.verdict is Verdict.NO
        assert answer.checking.account == savings
        assert _way(answer.checking.with_it) == _goes((_FEB_13, "-30.00"), (_FEB_13, "-30.00"))
        assert answer.in_savings is None

    def test_a_purchase_from_checking_names_no_card_payment(self, seed_user, owner, card):
        """It leaves on its own day, whatever the card is paid."""
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        owner.swipes(card, "40.00")

        assert owner.asks("300.00").card_paid_on is None


class TestWhatSavingsHold:
    """Said on a no alone, and never a yes."""

    @pytest.mark.usefixtures("savings")
    def test_a_no_stays_a_no(self, owner):
        """$50.00 short with $100.00 in savings."""
        answer = owner.asks("1050.00")

        assert (answer.verdict, answer.in_savings) == (Verdict.NO, Decimal("100.00"))

    @pytest.mark.usefixtures("savings")
    def test_a_yes_does_not_mention_them(self, owner):
        """$900.00 left."""
        assert owner.asks("100.00").in_savings is None

    def test_he_has_none(self, seed_user, owner):
        """A second checking account and a brokerage are no savings, nor is one he archived."""
        for kind in ("Checking", "Brokerage"):
            create_account_of_type(
                seed_user, db.session, kind, f"Other {kind}",
                anchor_balance=Decimal("100.00"), observed_on=_BOOKS_OPEN,
            )
        add_savings(seed_user, "Closed", observed_on=_BOOKS_OPEN).is_active = False
        db.session.commit()

        assert owner.asks("1050.00").in_savings is None

    def test_the_least_they_hold_together(self, seed_user, owner, savings):
        """Two accounts of $100.00 each, low on different days.

        One gives up $50.00 on Feb 20 and takes it back on Feb 25; the other gives up $40.00 on
        Mar 3.  Together 200, 150, 200, then 160: $150.00, not the 50 + 60 = $110.00 each is
        down to on its own worst day.
        """
        other = add_savings(seed_user, "Rainy days", observed_on=_BOOKS_OPEN)
        db.session.commit()
        owner.adds(other, "50.00", _FEB_20)
        owner.adds(other, "50.00", date(2026, 2, 25), is_income=True)
        owner.adds(savings, "40.00", _MAR_3)

        assert owner.asks("1050.00").in_savings == Decimal("150.00")


class TestWhatHeCanBuyFrom:
    """The accounts a purchase can be tried from (``accounts_to_try``)."""

    def test_checking_first_and_then_his_cards(self, seed_user, owner):
        """By his own order within each; no savings, no loan, none he archived."""
        card = a_visa(seed_user)
        card.sort_order = -1
        other = create_account_of_type(seed_user, db.session, "Checking", "Bills")
        add_savings(seed_user)
        create_account_of_type(seed_user, db.session, "Mortgage", "House")
        create_account_of_type(
            seed_user, db.session, "Checking", "Closed",
        ).is_active = False
        db.session.commit()

        assert accounts_to_try(seed_user["user"].id) == [owner.checking, other, card]

    def test_nobody_elses(self, owner, seed_second_user):
        """Each owner's own."""
        assert accounts_to_try(seed_second_user["user"].id) == [seed_second_user["account"]]
        assert owner.checking not in accounts_to_try(seed_second_user["user"].id)


class TestWhatIsRefused:
    """No answer is given for a purchase no plan of his could hold."""

    def test_another_owners_account(self, owner, seed_second_user):
        """The pass is his and the account is not."""
        with pytest.raises(ForeignAccountError):
            owner.asks("80.00", on=seed_second_user["account"])

    def test_a_card_nothing_pays(self, seed_user, owner):
        """Read as reaching checking on no day, it would be affordable at any amount."""
        with pytest.raises(RuntimeError, match="has no payment"):
            owner.asks("80.00", on=a_visa(seed_user))
