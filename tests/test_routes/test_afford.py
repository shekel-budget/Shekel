"""The page "Can I afford it?" (step#7085): a purchase typed, and the answer read.

What the answer IS, on every day of a plan, is ``test_services/test_purchase_answer.py``'s.
These cases are the page's: the words each answer is told in, the form sent as it is drawn, what
it says of a box that is wrong, who may open it, and that asking stores nothing.

The owner is ``tests/_owner_trying.py``'s and every clock stands at Feb 5 2026, a week into the
Jan 30 paycheck.  Checking holds $1,000.00, his Low Balance Threshold is $500, and the last
paycheck saved ends May 21, so an answer looks at every day from Feb 5 to then.
"""

import re
from datetime import date

import pytest
import sqlalchemy as sa

from app import ref_cache
from app.enums import CardPaymentModeEnum, OneTimeAnswerEnum
from app.extensions import db
from app.models.account import Account
from app.services.pay_period_admin import extend_pay_periods
from tests._card_payments import payment_due, type_over_payment, worked_out_payment
from tests._card_terms import a_visa, at_29_percent, visa_earning_cash_back
from tests._cards import add_savings
from tests._carried_envelopes import spend_on_payday
from tests._form_controls import rendered_form_controls
from tests._owner_trying import TODAY, OwnerTrying
from tests._test_helpers import create_account_of_type, freeze_today
from tests._unplanned import set_aside
from tests.test_routes._afford_page import AffordPage, shown

_FEB_6 = date(2026, 2, 6)
_FEB_10 = date(2026, 2, 10)
_FEB_20 = date(2026, 2, 20)
_MAR_3 = date(2026, 3, 3)
_MAR_10 = date(2026, 3, 10)
_NOTHING_SAVED = "Nothing is saved. Your plan is as it was."


@pytest.fixture(autouse=True)
def _feb_5(monkeypatch):
    """Hold every clock at Feb 5 2026."""
    freeze_today(monkeypatch, TODAY)


@pytest.fixture(name="owner")
def _owner(seed_user, seed_periods):
    """The owner on Feb 5, holding $1,000.00 in checking."""
    return OwnerTrying(seed_user, seed_periods)


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods):
    """$300.00 set aside in the Jan 30 paycheck and in the Feb 13 one."""
    _item, rows = set_aside(seed_user, *seed_periods[2:4], amount="300.00")
    return rows


@pytest.fixture(name="card")
def _card(seed_user):
    """A card owing nothing, paid all of what it owes on each payday."""
    card = a_visa(seed_user)
    worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
    return card


@pytest.fixture(name="asks")
def _asks(auth_client, request):
    """Open the owner's page at an address that says what it is given."""
    request.getfixturevalue("owner")
    return lambda **said: AffordPage(auth_client, **said)


class TestTheAnswer:
    """What each of the three answers says, with nothing set aside."""

    def test_yes(self, asks):
        """1000 - 400 = $600.00 from today on."""
        page = asks(what="New tires", amount="400")

        assert page.status == 200
        assert page.answer == (
            "New tires, $400.00 on Feb 5, from Checking "
            "Yes "
            "Checking's lowest from today to May 21 is $600.00, on Feb 5. "
            "Lowest with it $600.00 Feb 5 "
            "Lowest without it $1,000.00 Feb 5 "
            f"With it Without it {_NOTHING_SAVED}"
        )

    def test_it_gets_low(self, asks):
        """1000 - 600 = $400.00, under the $500."""
        assert (
            "Yes, but it gets low "
            "Checking's lowest from today to May 21 is $400.00, on Feb 5. "
            "That's under your $500 low balance. "
            "Lowest with it $400.00 Feb 5 "
        ) in asks(amount="600.00").answer

    def test_it_gets_low_without_it_too(self, owner, asks):
        """A $600.00 bill on Mar 3 leaves $400.00, and $100.00 today makes that $300.00."""
        owner.adds(owner.checking, "600.00", _MAR_3)

        assert (
            "Yes, but it gets low "
            "Checking's lowest from today to May 21 is $300.00, on Mar 3. "
            "That's under your $500 low balance. "
            "It gets low without this too, to $400.00 on Mar 3. "
            "Lowest with it $300.00 Mar 3 Lowest without it $400.00 Mar 3 "
        ) in asks(amount="100.00").answer

    def test_no(self, asks):
        """1000 - 1000.01 = -$0.01, its first short day and its lowest."""
        assert asks(amount="1000.01").answer == (
            "This purchase, $1,000.01 on Feb 5, from Checking "
            "No "
            "Checking comes up short on Feb 5, by $0.01. "
            "Lowest with it -$0.01 Feb 5 "
            "Lowest without it $1,000.00 Feb 5 "
            f"With it Without it {_NOTHING_SAVED}"
        )

    def test_no_and_worse_later(self, owner, asks):
        """$1,100.00 today is $100.00 too much, and an $800.00 bill on Mar 3 makes it $900.00."""
        owner.adds(owner.checking, "800.00", _MAR_3)

        assert (
            "No Checking comes up short on Feb 5, by $100.00. "
            "With this, the most it's short by is $900.00, on Mar 3. "
        ) in asks(amount="1100.00").answer

    def test_a_no_says_what_savings_hold(self, seed_user, asks):
        """$100.00 there, which a yes says nothing of."""
        add_savings(seed_user, observed_on=date(2026, 1, 2))
        db.session.commit()

        assert "In savings $100.00 the least, to May 21" in asks(amount="1050.00").answer
        assert "savings" not in asks(amount="100.00").answer

    @pytest.mark.parametrize("day, said", [
        ("2027-02-04", "Feb 4"), ("2027-02-05", "Feb 5, 2027"),
    ])
    def test_a_day_a_year_off_carries_its_year(self, seed_user, asks, day, said):
        """Today is Feb 5 2026, so "Feb 5" alone would be read as this year's."""
        extend_pay_periods(seed_user["user"].id, 40)
        db.session.commit()

        answer = asks(amount="400.00", day=day).answer

        assert f"This purchase, $400.00 on {said}, from Checking" in answer
        assert f"is $600.00, on {said}." in answer

    @pytest.mark.parametrize("amount, colour", [
        ("400.00", ""), ("600.00", "pulse-chip--warning"), ("1000.01", "pulse-chip--danger"),
    ])
    def test_the_lowest_with_it_is_coloured_by_the_answer(self, asks, amount, colour):
        """Plain at $600.00, yellow at $400.00, red at -$0.01, and the plan's own never."""
        assert asks(amount=amount).chips == {"Lowest with it": colour, "Lowest without it": ""}

    def test_low_is_what_his_settings_say(self, seed_user, asks):
        """$600.00 left is under a threshold of $700."""
        seed_user["user"].settings.low_balance_threshold = 700
        db.session.commit()

        assert (
            "Yes, but it gets low "
            "Checking's lowest from today to May 21 is $600.00, on Feb 5. "
            "That's under your $700 low balance. "
        ) in asks(amount="400.00").answer

    def test_the_chart_is_each_paychecks_end(self, asks):
        """$300.00 on Feb 20: $1,000.00 as this paycheck ends, $700.00 as each later one."""
        chart = asks(amount="300.00", day="2026-02-20").chart

        assert chart == {
            "labels": [
                "Feb 12", "Feb 26", "Mar 12", "Mar 26", "Apr 9", "Apr 23", "May 7", "May 21",
            ],
            "withIt": [1000.0] + [700.0] * 7,
            "withoutIt": [1000.0] * 8,
        }


@pytest.mark.usefixtures("unplanned")
class TestAPlanAlreadyShort:
    """A $450.00 bill on Mar 3 takes checking from $400.00 to -$50.00 with nothing bought."""

    _SHORT = (
        "No Your plan is already short without this. "
        "Checking goes under $0 on Mar 3, by $50.00. "
    )

    @pytest.fixture(autouse=True)
    def _bill(self, owner):
        """The bill, on every case."""
        owner.adds(owner.checking, "450.00", _MAR_3)

    def test_the_purchase_makes_nothing_worse(self, asks):
        """$80.00 today, inside the $300.00 set aside."""
        assert (
            f"{self._SHORT}Unplanned covers this purchase, so it makes no later balance worse. "
            "Lowest with it -$50.00 Mar 3 Lowest without it -$50.00 Mar 3 "
        ) in asks(amount="80.00").answer

    def test_the_purchase_makes_it_worse(self, asks):
        """$400.00 today is $100.00 past the $300.00: -$150.00 on Mar 3."""
        assert (
            f"{self._SHORT}With this, the most it's short by is $150.00, on Mar 3. "
            "Lowest with it -$150.00 Mar 3 "
        ) in asks(amount="400.00").answer

    def test_the_purchase_makes_it_short_sooner(self, asks):
        """$450.00 on Feb 20, on top of that paycheck's $300.00: -$50.00 then, -$500.00 Mar 3."""
        assert (
            f"{self._SHORT}With this it's short sooner, on Feb 20, by $50.00. "
            "With this, the most it's short by is $500.00, on Mar 3. Lowest with it "
        ) in asks(amount="450.00", day="2026-02-20").answer

    def test_a_worst_day_the_purchase_has_no_part_in(self, owner, asks):
        """$40.00 more on Mar 10 makes it -$90.00, with $80.00 bought out of Unplanned or not."""
        owner.adds(owner.checking, "40.00", _MAR_10)

        assert (
            f"{self._SHORT}The most it's short by is $90.00, on Mar 10. "
            "Unplanned covers this purchase, so it makes no later balance worse. "
        ) in asks(amount="80.00").answer


def test_a_shortage_unplanned_moves_is_told_as_the_purchases(seed_user, owner, asks):
    """$1,050.00 set aside in this paycheck and $45.00 coming in on Feb 9.

    As the plan is: 1000 - 1050 = -$50.00 on Feb 6, and -$5.00 from Feb 9.  With $80.00 of it
    spent on Feb 10, $970.00 is set aside until then: $30.00 on Feb 6, $75.00 on Feb 9, and
    75 - 80 = -$5.00 on Feb 10.  So the $5.00 is the most with the purchase, never the plan's.
    """
    set_aside(seed_user, owner.periods[2], amount="1050.00")
    owner.adds(owner.checking, "45.00", date(2026, 2, 9), is_income=True)

    assert (
        "No Your plan is already short without this. "
        "Checking goes under $0 on Feb 6, by $50.00. "
        "With this, the most it's short by is $5.00, on Feb 10. "
        "Unplanned covers this purchase, so it makes no later balance worse. "
        "Lowest with it -$5.00 Feb 10 Lowest without it -$50.00 Feb 6 "
    ) in asks(amount="80.00", day="2026-02-10").answer


class TestUnplanned:
    """The line under the form, its button, and what the answer says of that money."""

    _LINE = (
        "It comes out of this paycheck's Unplanned money, $300.00 left. Count it on top instead"
    )

    @pytest.mark.usefixtures("unplanned")
    def test_all_of_it_is_covered(self, asks):
        """300 - 80 = $220.00 left, and checking's lowest is its own $400.00 on Feb 13."""
        page = asks(amount="80.00")

        assert self._LINE in page.says
        assert (
            "Yes, but it gets low Unplanned covers all of it, with $220.00 left this paycheck. "
            "Checking's lowest from today to May 21 is $400.00, on Feb 13. "
        ) in page.answer

    @pytest.mark.usefixtures("unplanned")
    def test_part_of_it_is_covered(self, asks):
        """$350.00 is $50.00 past the $300.00: 400 - 50 = $350.00 on Feb 13."""
        assert (
            "Yes, but it gets low Unplanned covers $300.00 of it. "
            "Checking's lowest from today to May 21 is $350.00, on Feb 13. "
        ) in asks(amount="350.00").answer

    @pytest.mark.usefixtures("unplanned")
    def test_his_button_puts_it_on_top_and_back(self, asks):
        """On top, $80.00 comes off every day: 400 - 80 = $320.00.  The form keeps his answer."""
        page = asks(amount="80.00").switch()

        assert (
            "It's on top of this paycheck's Unplanned money. Take it from Unplanned instead"
        ) in page.says
        assert (
            "Yes, but it gets low Checking's lowest from today to May 21 is $320.00, on Feb 13. "
        ) in page.answer
        assert page.boxes["one_time_answer_id"] == str(
            ref_cache.one_time_answer_id(OneTimeAnswerEnum.ON_TOP)
        )
        assert "on top of this paycheck's" in page.check(amount="90.00").says
        assert self._LINE in page.switch().says
        assert "one_time_answer_id" not in page.boxes

    @pytest.mark.usefixtures("unplanned")
    def test_a_paycheck_not_begun_opens_on_top(self, asks):
        """Feb 20 is in the Feb 13 paycheck, whose money his button takes it from."""
        page = asks(amount="80.00", day="2026-02-20")

        assert "It's on top of the Feb 13 paycheck's Unplanned money." in page.says
        assert "Unplanned covers" not in page.answer
        assert (
            "Unplanned covers all of it, with $220.00 left in that paycheck. "
        ) in page.switch().answer

    @pytest.mark.usefixtures("unplanned")
    def test_his_button_works_before_an_amount_is_typed(self, asks):
        """The browser asks for no amount, the line changes and nothing is answered."""
        page = asks()
        assert "formnovalidate" in page.form.button

        page.switch()

        assert page.status == 200
        assert "It's on top of this paycheck's Unplanned money." in page.says
        assert page.answer is None

    def test_none_of_it_is_left(self, unplanned, asks):
        """All $300.00 is spent, so there is nothing to switch."""
        spend_on_payday(unplanned[0], "300.00")

        page = asks(amount="20.00")

        assert (
            "Nothing is left of this paycheck's Unplanned money, so all of this counts."
        ) in page.says
        assert "instead" not in page.says
        assert "Unplanned covers" not in page.answer

    @pytest.mark.usefixtures("unplanned")
    def test_a_paycheck_with_none_says_nothing(self, asks):
        """Only the first two paychecks set any aside."""
        assert "Unplanned" not in asks(amount="20.00", day="2026-03-03").says

    @pytest.mark.usefixtures("unplanned")
    def test_the_line_is_asked_for_again_by_day_and_account(self, auth_client, asks):
        """What htmx draws when he picks another day: that paycheck's line, his answer kept."""
        door = re.search(r'<div hx-get="/afford/unplanned"[^>]*>', asks().html).group()
        assert 'hx-trigger="change from:#day, change from:#account_id"' in door
        assert 'hx-params="day,account_id,one_time_answer_id"' in door
        on_top = ref_cache.one_time_answer_id(OneTimeAnswerEnum.ON_TOP)

        def line(**said):
            """What the line's own door answers for *said*."""
            response = auth_client.get(
                "/afford/unplanned", query_string=said, headers={"HX-Request": "true"},
            )
            assert response.status_code == 200
            return shown(response.get_data(as_text=True))

        assert "It comes out of this paycheck's Unplanned money, $300.00 left." in line()
        assert "on top of the Feb 13 paycheck's Unplanned money" in line(day="2026-02-20")
        assert "on top of this paycheck's Unplanned money" in line(one_time_answer_id=on_top)
        assert line(day="2026-03-03") == ""
        assert line(day="2026-01-01") == ""
        assert line(day="soon") == ""

    @pytest.mark.usefixtures("owner")
    def test_the_line_alone_is_no_page(self, auth_client):
        """Opened by hand, its address goes to the page."""
        assert auth_client.get("/afford/unplanned").headers["Location"] == "/afford"


class TestOnACard:
    """A purchase on a card is answered by checking, on the day the card's payment takes it."""

    def test_the_payment_that_takes_it_is_named(self, asks, card):
        """$600.00 today, all of it paid on Feb 13: $400.00 from then."""
        assert asks(amount="600.00", account_id=card.id).answer.startswith(
            "This purchase, $600.00 on Feb 5, from Visa "
            "Yes, but it gets low "
            "Checking's lowest from today to May 21 is $400.00, on Feb 13. "
            "That's under your $500 low balance. "
            "It leaves Checking on Feb 13, with that day's Visa payment. "
        )

    def test_a_payment_past_the_last_day_is_said(self, seed_user, asks):
        """On the statement closing May 5, due May 27: past May 21."""
        card = a_visa(seed_user)
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
        )

        assert (
            "Yes Checking's lowest from today to May 21 is $1,000.00, on Feb 5. "
            "No Visa payment by May 21 goes up because of it, so Checking pays nothing for it by "
            "then. "
        ) in asks(amount="300.00", day="2026-04-06", account_id=card.id).answer

    def test_one_its_cash_back_pays_for(self, seed_user, owner, asks):
        """$20.00 brings the card's cash back to $25.00, which pays the card.

        $22.80 of it stands, and the $100.00 bought today earns $2.00: $24.80.  The $20.00
        earns $0.40, so $25.00 is taken off what the card owes, and Feb 13's payment goes from
        $100.00 down to 120 - 25 = $95.00.  No payment is ever higher for it.
        """
        card = visa_earning_cash_back(seed_user, opening="22.80")
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        owner.swipes(card, "100.00")

        answer = asks(amount="20.00", account_id=card.id).answer

        assert "Checking's lowest from today to May 21 is $905.00, on Feb 13. " in answer
        assert "Lowest without it $900.00 Feb 13" in answer
        assert (
            "No Visa payment by May 21 goes up because of it, so Checking pays nothing for it by "
            "then. "
        ) in answer

    @pytest.mark.parametrize("carries_interest", [False, True])
    def test_one_unplanned_covers_can_cost_interest(
        self, seed_user, owner, asks, carries_interest,
    ):
        """$80.00 out of Unplanned, on a card whose $500.00 is not all paid when it falls due.

        He pays $25.00 of it on Feb 27.  At 29% that costs him interest on the $80.00 too, so
        checking is worse off by the interest once the card is paid.  At no rate it is not.  A
        $900.00 bill on Mar 3 has the plan short either way.
        """
        card = a_visa(seed_user)
        if carries_interest:
            at_29_percent(card)
        payment = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
        )
        owner.swipes(card, "500.00")
        type_over_payment(payment_due(payment, date(2026, 2, 27)), "25.00")
        set_aside(seed_user, owner.periods[2], amount="600.00")
        owner.adds(owner.checking, "900.00", _MAR_3)

        answer = asks(amount="80.00", account_id=card.id).answer

        assert "No Your plan is already short without this. " in answer
        assert ("With this, the most it's short by is" in answer) is carries_interest
        assert (
            "Unplanned covers this purchase, so it makes no later balance worse." in answer
        ) is not carries_interest

    def test_part_covered_and_paid_past_the_last_day(self, seed_user, owner, asks):
        """$350.00 on Apr 6, $300.00 of it out of Unplanned, on a plan already $250.00 short.

        1000 - 300 - 950 = -$250.00 on Mar 27.  Bought on the card, it is paid on May 27, so no
        balance looked at is worse, and Unplanned still does not cover the purchase.
        """
        card = a_visa(seed_user)
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
        )
        set_aside(seed_user, owner.periods[6], amount="300.00")
        owner.adds(owner.checking, "950.00", _MAR_3)

        page = asks(amount="350.00", day="2026-04-06", account_id=card.id)
        answer = page.switch().answer

        assert "It comes out of the Mar 27 paycheck's Unplanned money, $300.00 left." in page.says
        assert "No Your plan is already short without this. " in answer
        assert "Unplanned covers" not in answer
        assert "No Visa payment by May 21 goes up because of it" in answer

    def test_a_shortage_it_puts_off_is_still_a_no(self, seed_user, owner, asks, card):
        """1000 - 1050 = -$50.00 on Feb 6 as the plan is, and $30.00 with $80.00 of it on the card.

        $500.00 comes in on Feb 10, so with it no day is short.
        """
        set_aside(seed_user, owner.periods[2], amount="1050.00")
        owner.adds(owner.checking, "500.00", _FEB_10, is_income=True)

        answer = asks(amount="80.00", account_id=card.id).answer

        assert (
            "No Your plan is already short without this. "
            "Checking goes under $0 on Feb 6, by $50.00. "
            "With this it stays at $0 or more, $30.00 at its lowest. "
        ) in answer
        assert "Lowest with it $30.00 Feb 6 Lowest without it -$50.00 Feb 6 " in answer


class TestTheForm:
    """What it opens on, what it sends, and what it says of a box that is wrong."""

    def test_it_opens_on_today_and_checking_with_no_answer(self, asks, card):
        """Checking and the card to pick from, and nothing asked yet."""
        page = asks()

        assert page.status == 200
        assert page.boxes == {
            "what": "", "amount": "", "day": "2026-02-05",
            "account_id": page.boxes["account_id"],
        }
        assert page.answer is None
        assert "Checking" in page.says and card.name in page.says

    @pytest.mark.parametrize("dashboard, opens_on", [("Bills", "Bills"), ("Savings", "Checking")])
    def test_it_opens_on_the_account_his_dashboard_is_about(
        self, seed_user, asks, dashboard, opens_on,
    ):
        """A second checking account, or the first of the two where savings is what he looks at."""
        opened = {"observed_on": date(2026, 1, 2)}
        create_account_of_type(seed_user, db.session, "Checking", "Bills", **opened)
        add_savings(seed_user, **opened)
        db.session.flush()
        ids = {
            account.name: account.id
            for account in db.session.query(Account).filter_by(user_id=seed_user["user"].id)
        }
        seed_user["user"].settings.default_grid_account_id = ids[dashboard]
        db.session.commit()

        assert asks().boxes["account_id"] == str(ids[opens_on])

    def test_check_sends_it_as_it_is_drawn(self, owner, asks, card):
        """Typed, checked, and drawn again holding what was typed."""
        page = asks().check(
            what="New tires", amount="250.00", day="2026-02-20", account_id=str(card.id),
        )

        assert page.answer.startswith("New tires, $250.00 on Feb 20, from Visa Yes ")
        assert page.boxes == {
            "what": "New tires", "amount": "250.00", "day": "2026-02-20",
            "account_id": str(card.id),
        }
        assert page.check(account_id=str(owner.checking.id)).answer.startswith(
            "New tires, $250.00 on Feb 20, from Checking Yes "
        )

    def test_what_he_calls_it_is_words_and_no_markup(self, asks):
        """Drawn as he typed it."""
        page = asks(what="<b>Tires</b>", amount="10.00")

        assert "&lt;b&gt;Tires&lt;/b&gt;, $10.00" in page.html
        assert "<b>Tires" not in page.html

    @pytest.mark.parametrize("box, typed, says", [
        ("amount", "0", "Type an amount from $0.01 to $10,000,000.00."),
        ("amount", "-5", "Type an amount from $0.01 to $10,000,000.00."),
        ("amount", "0.004", "Type an amount from $0.01 to $10,000,000.00."),
        ("amount", "10000000.01", "Type an amount from $0.01 to $10,000,000.00."),
        ("amount", "lots", "Type an amount in dollars and cents, like 25.00."),
        ("amount", "NaN", "Type an amount in dollars and cents, like 25.00."),
        ("amount", "1e999999999", "Type an amount in dollars and cents, like 25.00."),
        ("day", "2026-02-04",
         "Pick a day from today to May 21, 2026, the last day of your last paycheck."),
        ("day", "2026-05-22",
         "Pick a day from today to May 21, 2026, the last day of your last paycheck."),
        ("day", "soon", "Pick a day."),
        ("what", "x" * 101, "Use 100 letters or fewer."),
    ])
    def test_a_box_that_is_wrong_says_so(self, asks, box, typed, says):
        """Nothing is answered, and every box holds what was typed."""
        page = asks(**{"amount": "20.00", box: typed})

        assert page.status == 422
        assert says in page.says
        assert page.answer is None
        assert page.boxes[box] == typed

    @pytest.mark.parametrize("day", ["2026-02-05", "2026-05-21"])
    def test_the_first_and_last_days_he_can_pick(self, asks, day):
        """Today, and the last day a saved paycheck covers."""
        assert asks(amount="20.00", day=day).answer is not None

    def test_savings_are_not_bought_from(self, seed_user, asks):
        """His own, so he is told; the list never offers it."""
        savings = add_savings(seed_user, observed_on=date(2026, 1, 2))
        db.session.commit()

        page = asks(amount="20.00", account_id=savings.id)

        assert page.status == 422
        assert "Pick checking or a card. Nothing is bought from this one." in page.says
        assert "Savings" not in page.says


class TestWhereItOpensFrom:
    """The dashboard and the Budget page (ruling#7679)."""

    def test_the_dashboards_box_opens_it_answered(self, auth_client, asks):
        """The box sends an amount alone, and the page fills in today and checking."""
        dashboard = auth_client.get("/dashboard").get_data(as_text=True)
        assert rendered_form_controls(dashboard, "/afford#afford-answer") == {"amount": [""]}

        page = asks(amount="250.00")

        assert page.answer.startswith("This purchase, $250.00 on Feb 5, from Checking Yes ")
        assert page.boxes == {
            "what": "", "amount": "250.00", "day": "2026-02-05",
            "account_id": page.boxes["account_id"],
        }

    @pytest.mark.usefixtures("owner")
    def test_the_box_is_still_there_once_a_balance_changes(self, auth_client):
        """The part of the dashboard htmx draws again after a save holds it too."""
        section = auth_client.get(
            "/dashboard/pulse", headers={"HX-Request": "true"},
        ).get_data(as_text=True)

        assert rendered_form_controls(section, "/afford#afford-answer") == {"amount": [""]}

    def test_the_budget_pages_button_opens_it_unanswered(self, auth_client, asks):
        """One link, named on a phone too, where only its icon shows."""
        grid = auth_client.get("/grid").get_data(as_text=True)

        assert re.findall(r'<a href="(/afford[^"]*)"[^>]*aria-label="([^"]*)"', grid) == [
            ("/afford", "Can I afford it?"),
        ]
        assert asks().answer is None


class TestWhoMayAsk:
    """The owner, of his own accounts, once he has one and a paycheck."""

    @pytest.mark.parametrize("door", ["/afford", "/afford/unplanned"])
    def test_another_persons_account_is_not_found(
        self, auth_client, owner, seed_second_user, door,
    ):
        """The same as an id nobody has, on an address that answers for his own."""
        hers = seed_second_user["account"].id

        assert [
            auth_client.get(
                f"{door}?amount=20.00&account_id={account_id}", headers={"HX-Request": "true"},
            ).status_code
            for account_id in (owner.checking.id, hers, 999_999)
        ] == [200, 404, 404]

    @pytest.mark.usefixtures("seed_periods")
    def test_with_nothing_to_buy_from(self, auth_client, seed_user):
        """His only account archived, he is asked to add one."""
        seed_user["account"].is_active = False
        db.session.commit()

        page = AffordPage(auth_client, amount="20.00")

        assert page.status == 200
        assert "Add a checking account to ask this" in page.says
        assert page.answer is None
        assert auth_client.get(
            "/afford/unplanned", headers={"HX-Request": "true"},
        ).get_data(as_text=True) == ""

    @pytest.mark.usefixtures("seed_user")
    def test_with_no_paycheck_today(self, auth_client):
        """No saved paycheck covers today, so there is no plan to ask of."""
        page = AffordPage(auth_client, amount="20.00")

        assert page.status == 200
        assert "No pay period covers today" in page.says
        assert page.answer is None


def _everything_stored():
    """Every table of the database as one line of text each, the audit log among them."""
    tables = db.session.execute(sa.text(
        "SELECT schemaname, tablename FROM pg_tables "
        "WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
    )).all()
    stored = {
        (schema, table): db.session.execute(sa.text(
            f'SELECT count(*), md5(string_agg(t::text, chr(10) ORDER BY t::text)) '
            f'FROM "{schema}"."{table}" AS t'
        )).one()
        for schema, table in tables
    }
    db.session.rollback()
    return stored


@pytest.mark.usefixtures("unplanned")
def test_asking_stores_nothing(asks, card):
    """No row of any table is added, changed or taken away: no version, no audit entry."""
    page = asks()
    before = _everything_stored()

    page.check(what="New tires", amount="80.00").switch()
    page.check(amount="5000.00", day="2026-02-20", account_id=str(card.id))

    assert page.answer is not None
    assert before[("system", "audit_log")].count > 0
    assert _everything_stored() == before
