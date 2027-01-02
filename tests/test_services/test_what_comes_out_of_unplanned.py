"""What one-time expenses take from the money set aside for them (step#6129, ruling#7566).

$350.00 is set aside on checking in a paycheck.  Each one-time expense that comes out of it
takes what it comes to in all, so buying what the money was for moves no later balance.
Every figure is worked by hand in the case that asserts it, from that $350.00 and checking's
$1,000.00.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, OneTimeAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import carry_forward_service, status_seam
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    carried_on,
    comes_out_of_set_aside,
    derived_amount_basis,
    money_by_key,
    whole_amounts_by_key,
)
from app.services.planned_and_spent import PlannedAndSpent
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._carried_envelopes import (
    carry_arguments,
    envelope_item,
    press_carry_forward,
    spend_on_payday,
)
from tests._events import paid
from tests._test_helpers import (
    cancelled_by_hand,
    capture_sql_statements,
    generate_row_of,
    made_to_repeat,
    money_of,
    one_off_row_of,
    priced_alone,
    resolved_amount,
)
from tests._unplanned import bought_once, checking_after, set_aside
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY

#: What an expense that took nothing leaves: all of the $350.00.
_ALL_OF_IT = (Decimal("0"), Decimal("350.00"))


def _taken_and_left(row):
    """``(what came out of *row*, what is left in it)``, read afresh."""
    db.session.expire_all()
    money = money_of(db.session.get(Transaction, row.id))
    return money.taken, money.left


def _comes_out(row):
    """What *row* itself is said to do, for a page that lists each expense, read afresh."""
    db.session.expire_all()
    return comes_out_of_set_aside(
        db.session.get(Transaction, row.id),
        BalanceContext.build(row.user_id).amounts(),
    )


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods_today):
    """The $350.00 set aside in the running paycheck."""
    _item, (row,) = set_aside(seed_user, seed_periods_today[4])
    return row


class TestWhatEachTakes:
    """What it comes to in all: what was paid, and what is still set aside for it."""

    @pytest.mark.parametrize("planned_then_bought, takes_and_leaves", [
        # A repair nobody has paid: all $200.00 is still set aside for it.
        (("200.00",), ("200.00", "150.00")),
        # $40.00 of a $100.00 envelope bought: 40 + 60 still to spend.
        (("100.00", "40.00"), ("100.00", "250.00")),
        # $130.00 of it bought: nothing is left to spend, so it is what was spent.
        (("100.00", "130.00"), ("130.00", "220.00")),
        # Used to the cent.
        (("350.00", "350.00"), ("350.00", "0")),
        # $400.00 is $50.00 more than was set aside: nothing is left, never less.
        (("400.00",), ("400.00", "0")),
    ])
    def test_while_it_is_open(
        self, seed_user, unplanned, planned_then_bought, takes_and_leaves,
    ):
        """What was bought and what is still set aside for it."""
        planned, *bought = planned_then_bought
        bought_once(seed_user, unplanned.pay_period, "Tires", *bought, planned=planned)

        assert _taken_and_left(unplanned) == tuple(map(Decimal, takes_and_leaves))

    @pytest.mark.parametrize("bought, takes_and_leaves", [
        # $40.00 of $100.00, the other $60.00 let go.
        (("40.00",), ("40.00", "310.00")),
        # $80.00 bought and $30.00 of it back.
        (("80.00", "-30.00"), ("50.00", "300.00")),
        # A refund alone makes room in it, as one in any envelope does: 350 + 34.40.
        (("-34.40",), ("-34.40", "384.40")),
    ])
    def test_once_it_is_closed(self, seed_user, unplanned, bought, takes_and_leaves):
        """What it cost, whatever it was planned at."""
        shop = bought_once(
            seed_user, unplanned.pay_period, "Shop", *bought, planned="100.00",
        )
        paid(shop)
        db.session.commit()

        assert _taken_and_left(unplanned) == tuple(map(Decimal, takes_and_leaves))

    def test_a_repair_paid_at_another_figure_takes_what_was_paid(self, seed_user, unplanned):
        """$200.00 planned and $185.00 paid: 350 - 185 = $165.00 left."""
        repair = bought_once(
            seed_user, unplanned.pay_period, "Repair", planned="200.00", is_envelope=False,
        )
        paid(repair, amount=Decimal("185.00"))
        db.session.commit()

        assert _taken_and_left(unplanned) == (Decimal("185.00"), Decimal("165.00"))

    def test_one_cancelled_takes_nothing(self, seed_user, unplanned):
        """The $200.00 repair is not happening."""
        repair = bought_once(
            seed_user, unplanned.pay_period, "Repair", planned="200.00", is_envelope=False,
        )
        cancelled_by_hand(db.session, repair)
        db.session.commit()

        assert _taken_and_left(unplanned) == _ALL_OF_IT

    def test_several_take_what_they_come_to_together(self, seed_user, unplanned):
        """$80.00 and $45.50, and $20.00 bought inside it: 350 - 20 - 125.50 = $204.50."""
        bought_once(seed_user, unplanned.pay_period, "Hatch", "80.00")
        bought_once(seed_user, unplanned.pay_period, "Weights", "45.50", planned="45.50")
        spend_on_payday(unplanned, "20.00")

        assert _taken_and_left(unplanned) == (Decimal("125.50"), Decimal("204.50"))


class TestWhichComeOutOfIt:
    """An expense that does not repeat, on its account or on a card, that says it does."""

    @pytest.mark.parametrize("answer", [
        OneTimeAnswerEnum.ON_TOP, OneTimeAnswerEnum.LEFT_OUT,
    ])
    def test_one_that_says_it_does_not_takes_nothing(self, seed_user, unplanned, answer):
        """$80.00 on top of it."""
        hotel = bought_once(
            seed_user, unplanned.pay_period, "Hotel", "80.00", answer=answer,
        )

        assert _taken_and_left(unplanned) == _ALL_OF_IT
        assert _comes_out(hotel) is False

    def test_one_filed_on_a_card_does(self, seed_user, unplanned):
        """$80.00 on the card, which checking pays later."""
        order = bought_once(
            seed_user, unplanned.pay_period, "Order", "80.00", account=add_card(seed_user),
        )

        assert _taken_and_left(unplanned) == (Decimal("80.00"), Decimal("270.00"))
        assert _comes_out(order) is True
        assert _comes_out(unplanned) is False

    def test_one_filed_on_savings_does_not(self, seed_user, unplanned):
        """$80.00 that Savings paid is no money of checking's."""
        order = bought_once(
            seed_user, unplanned.pay_period, "Order", "80.00", account=add_savings(seed_user),
        )

        assert _taken_and_left(unplanned) == _ALL_OF_IT
        assert _comes_out(order) is False

    def test_one_in_another_paycheck_does_not(self, seed_user, seed_periods_today, unplanned):
        """The paycheck before it."""
        order = bought_once(seed_user, seed_periods_today[3], "Order", "80.00")

        assert _taken_and_left(unplanned) == _ALL_OF_IT
        assert _comes_out(order) is False

    def test_one_given_a_schedule_since_does_not(self, seed_user, unplanned):
        """The dentist, now the schedule's own: it is planned for by itself."""
        dentist = bought_once(seed_user, unplanned.pay_period, "Dentist", "80.00")
        made_to_repeat(dentist.template, EVERY_PERIOD)

        assert _taken_and_left(unplanned) == _ALL_OF_IT

    def test_one_its_items_schedule_does_not_name_does(self, seed_user, unplanned):
        """The dentist the day before its schedule begins: 350 - 80 = $270.00 left."""
        dentist = bought_once(seed_user, unplanned.pay_period, "Dentist", "80.00")
        made_to_repeat(
            dentist.template, MONTHLY, starts_on=dentist.due_date + timedelta(days=1),
        )

        assert _taken_and_left(unplanned) == (Decimal("80.00"), Decimal("270.00"))
        assert _comes_out(dentist) is True

    def test_income_does_not(self, seed_user, unplanned):
        """$80.00 for the old bike comes in, whatever is set aside."""
        one_off_row_of(
            unplanned.pay_period, name="Old bike", amount="80.00",
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
        )
        db.session.commit()

        assert _taken_and_left(unplanned) == _ALL_OF_IT

    def test_nothing_comes_out_of_an_ordinary_envelope(self, seed_user, unplanned):
        """Groceries in the same paycheck keeps its $100.00."""
        groceries = generate_row_of(envelope_item(seed_user), unplanned.pay_period)
        bought_once(seed_user, unplanned.pay_period, "Order", "80.00")

        assert _taken_and_left(groceries) == (Decimal("0"), Decimal("100.00"))


class TestTheBalance:
    """What checking comes to in the next paycheck: $1,000.00 less what is planned."""

    def test_buying_what_it_was_for_moves_nothing(self, seed_user, unplanned):
        """1000 - 350 = $650.00 before the $80.00 order, 1000 - 80 - 270 with it, and paid."""
        assert checking_after(seed_user, unplanned.pay_period) == Decimal("650.00")

        order = bought_once(
            seed_user, unplanned.pay_period, "Order", planned="80.00", is_envelope=False,
        )
        assert checking_after(seed_user, unplanned.pay_period) == Decimal("650.00")

        paid(order)
        db.session.commit()
        assert checking_after(seed_user, unplanned.pay_period) == Decimal("650.00")

    def test_one_on_top_of_it_lowers_it(self, seed_user, unplanned):
        """1000 - 350 - 80 = $570.00."""
        bought_once(
            seed_user, unplanned.pay_period, "Order", planned="80.00", is_envelope=False,
            answer=OneTimeAnswerEnum.ON_TOP,
        )

        assert checking_after(seed_user, unplanned.pay_period) == Decimal("570.00")

    def test_more_than_was_set_aside_lowers_it_by_the_rest(self, seed_user, unplanned):
        """A $400.00 repair is $50.00 past the $350.00: 1000 - 400 = $600.00."""
        bought_once(
            seed_user, unplanned.pay_period, "Repair", planned="400.00", is_envelope=False,
        )

        assert checking_after(seed_user, unplanned.pay_period) == Decimal("600.00")

    @pytest.mark.parametrize("is_apart", [True, False])
    def test_a_refund_gives_back_the_same_however_it_is_written(
        self, seed_user, unplanned, is_apart,
    ):
        """$80.00 of boots and $80.00 back, on two rows or on one: 1000 - 350 = $650.00.

        $120.00 of paint is bought beside them, so 350 - 120 = $230.00 is left.
        """
        period = unplanned.pay_period
        bought_once(seed_user, period, "Paint", "120.00", planned="120.00")
        if is_apart:
            paid(bought_once(seed_user, period, "Boots", "80.00"))
            paid(bought_once(seed_user, period, "Boots back", "-80.00"))
        else:
            paid(bought_once(seed_user, period, "Boots", "80.00", "-80.00"))
        db.session.commit()

        assert _taken_and_left(unplanned) == (Decimal("120.00"), Decimal("230.00"))
        assert checking_after(seed_user, period) == Decimal("650.00")

    @pytest.mark.parametrize("answer, checking", [
        # 1000 + 34.40 in checking, and 350 + 34.40 held.
        (OneTimeAnswerEnum.COMES_OUT, "650.00"),
        # 1000 + 34.40 - 350.
        (OneTimeAnswerEnum.ON_TOP, "684.40"),
    ])
    def test_a_refund_waits_in_it_unless_it_is_on_top(
        self, seed_user, unplanned, answer, checking,
    ):
        """$34.40 back for something bought in an earlier paycheck."""
        paid(bought_once(seed_user, unplanned.pay_period, "Refund", "-34.40", answer=answer))
        db.session.commit()

        assert checking_after(seed_user, unplanned.pay_period) == Decimal(checking)

    def test_one_on_a_card_lowers_nothing_until_the_card_is_paid(
        self, seed_user, unplanned,
    ):
        """The card owes the $80.00, so checking holds back $80.00 less: 1000 - 270."""
        bought_once(
            seed_user, unplanned.pay_period, "Order", planned="80.00",
            account=add_card(seed_user), is_envelope=False,
        )

        assert checking_after(seed_user, unplanned.pay_period) == Decimal("730.00")


class TestWhenItsPaycheckEnds:
    """What is left moves on or goes back, and an expense is taken off one paycheck's alone."""

    @pytest.fixture(name="ended_and_running")
    def _ended_and_running(self, seed_user, seed_periods_today):
        """$350.00 in the paycheck that ended and in the running one, carrying over."""
        ended, running = seed_periods_today[3:5]
        _item, rows = set_aside(seed_user, ended, running)
        return rows

    @staticmethod
    def _carry(seed_user, rows):
        """Press Carry Forward from the first of *rows*' paychecks to the second's."""
        return press_carry_forward(seed_user, *(row.pay_period for row in rows))

    def test_what_is_left_is_what_moves_on(self, seed_user, ended_and_running):
        """350 - 80 = $270.00 moves on, and the next holds 350 + 270 = $620.00."""
        ended, running = ended_and_running
        bought_once(seed_user, ended.pay_period, "Order", "80.00", planned="80.00")

        self._carry(seed_user, ended_and_running)

        assert resolved_amount(running) == Decimal("620.00")
        assert _taken_and_left(ended) == (Decimal("80.00"), Decimal("270.00"))

    def test_the_window_says_the_same_before(self, seed_user, ended_and_running):
        """Carry Forward's window names $270.00, not $350.00."""
        ended, running = ended_and_running
        bought_once(seed_user, ended.pay_period, "Order", "80.00", planned="80.00")
        args, kwargs = carry_arguments(seed_user, ended.pay_period, running.pay_period)

        preview = carry_forward_service.preview_carry_forward(*args, **kwargs)

        plan = next(plan for plan in preview.plans if plan.item.id == ended.id)
        assert (plan.budget, plan.leftover) == (Decimal("350.00"), Decimal("270.00"))

    @pytest.mark.parametrize("answer, left", [
        # Closed at its $40.00, and its $60.00 is let go: 350 - 40.
        (LeftoverAnswerEnum.BACK_TO_CHECKING, "310.00"),
        # Its $60.00 waits in the next paycheck and still comes out of this one: 350 - 100.
        (LeftoverAnswerEnum.CARRIES_OVER, "250.00"),
    ])
    def test_the_window_counts_an_envelope_that_closes_with_it(
        self, seed_user, ended_and_running, answer, left,
    ):
        """A one-time envelope of $100.00 with $40.00 bought: the window says what is saved."""
        ended, running = ended_and_running
        shop = bought_once(seed_user, ended.pay_period, "Shop", "40.00", planned="100.00")
        shop.template.leftover_answer_id = ref_cache.leftover_answer_id(answer)
        db.session.commit()
        args, kwargs = carry_arguments(seed_user, ended.pay_period, running.pay_period)

        preview = carry_forward_service.preview_carry_forward(*args, **kwargs)
        self._carry(seed_user, ended_and_running)

        plan = next(plan for plan in preview.plans if plan.item.id == ended.id)
        assert (plan.leftover, plan.target_estimated_after) == (
            Decimal(left), Decimal(left) + Decimal("350.00"),
        )
        assert _taken_and_left(ended)[1] == Decimal(left)
        assert resolved_amount(running) == plan.target_estimated_after

    def test_a_repair_still_unpaid_stays_out_of_the_first(self, seed_user, ended_and_running):
        """$200.00 comes out of the ended paycheck, so $150.00 moves on and none of the next's.

        The next holds 350 + 150 = $500.00, all of it left, beside the $200.00 repair.
        """
        ended, running = ended_and_running
        bought_once(
            seed_user, ended.pay_period, "Repair", planned="200.00", is_envelope=False,
        )

        self._carry(seed_user, ended_and_running)

        assert _taken_and_left(ended) == (Decimal("200.00"), Decimal("150.00"))
        assert _taken_and_left(running) == (Decimal("0"), Decimal("500.00"))

    def test_deleting_it_takes_only_what_it_passed_on(self, seed_user, ended_and_running):
        """The delete window names the $270.00 the next paycheck would lose."""
        ended, running = ended_and_running
        bought_once(seed_user, ended.pay_period, "Order", "80.00", planned="80.00")
        self._carry(seed_user, ended_and_running)

        passed_on = carried_on(ended, derived_amount_basis(ended.user_id, ended.scenario_id))

        assert (passed_on.target, passed_on.amount) == (running, Decimal("270.00"))

    @pytest.mark.parametrize("planned, is_refused", [("350.00", False), ("349.99", True)])
    def test_undoing_it_is_refused_only_where_it_passed_something_on(
        self, seed_user, ended_and_running, planned, is_refused,
    ):
        """With all of it taken the next paycheck, paid, spent none of its money."""
        ended, running = ended_and_running
        bought_once(seed_user, ended.pay_period, "Repair", planned=planned)
        self._carry(seed_user, ended_and_running)
        paid(running)
        db.session.commit()

        assert (status_seam.undo_refusal(ended) is not None) is is_refused

    def test_going_back_to_checking_lets_go_what_was_left(self, seed_user, seed_periods_today):
        """$150.00 of it goes back: checking rises from 1000 - 350 to 1000 - 200."""
        ended, running = seed_periods_today[3:5]
        _item, (row,) = set_aside(
            seed_user, ended, left_over=LeftoverAnswerEnum.BACK_TO_CHECKING,
        )
        bought_once(seed_user, ended, "Repair", planned="200.00", is_envelope=False)
        assert checking_after(seed_user, running) == Decimal("650.00")

        press_carry_forward(seed_user, ended, running)

        assert checking_after(seed_user, running) == Decimal("800.00")
        # Closed, it still says what came out of it: 200 - 350 is $150.00 under.
        assert money_of(db.session.get(Transaction, row.id)) == PlannedAndSpent(
            planned=Decimal("350.00"), spent=Decimal("0"), taken=Decimal("200.00"),
        )


class TestTwoOfThemInOnePaycheck:
    """One archived with $20.00 bought in it, which stays, and another set up since."""

    @pytest.fixture(name="both")
    def _both(self, seed_user, unplanned):
        """The first has 350 - 20 = $330.00 to use, and the second $350.00."""
        spend_on_payday(unplanned, "20.00")
        unplanned.template.archive(display_today())
        db.session.commit()
        _item, (second,) = set_aside(seed_user, unplanned.pay_period, name="Surprises")
        return unplanned, second

    @pytest.mark.parametrize("bought, first_and_second", [
        # Room for both in the first: 80 and 45, and 330 - 125 = $205.00 left of it.
        (("80.00", "45.00"), (("125.00", "205.00"), ("0", "350.00"))),
        # $300.00 and then $100.00: the first takes 300 + 30, the second the other $70.00.
        (("300.00", "100.00"), (("330.00", "0"), ("70.00", "280.00"))),
        # $900.00: $330.00, and all of the rest from the second, $220.00 over.
        (("900.00",), (("330.00", "0"), ("570.00", "0"))),
    ])
    def test_each_expense_is_taken_off_once(self, seed_user, both, bought, first_and_second):
        """The first made takes what it has room for, and the last what is over."""
        for amount in bought:
            bought_once(seed_user, both[0].pay_period, f"Bought {amount}", planned=amount)

        assert tuple(_taken_and_left(row) for row in both) == tuple(
            tuple(map(Decimal, figures)) for figures in first_and_second
        )

    @pytest.mark.parametrize("bought, first_and_second", [
        # $900.00 leaves the second 570 - 350 = $220.00 over; $100.00 back is taken off that.
        ("900.00", (("330.00", "0"), ("470.00", "0"))),
        # $30.00 takes from the first alone, and the $100.00 back is in the second.
        ("30.00", (("30.00", "300.00"), ("-100.00", "450.00"))),
    ])
    def test_a_refund_goes_back_into_the_last(self, seed_user, both, bought, first_and_second):
        """The only one that can be over, so none is held while the other's overspending stands."""
        period = both[0].pay_period
        bought_once(seed_user, period, "Tires", planned=bought)
        paid(bought_once(seed_user, period, "Tires back", "-100.00"))
        db.session.commit()

        assert tuple(_taken_and_left(row) for row in both) == tuple(
            tuple(map(Decimal, figures)) for figures in first_and_second
        )

    def test_a_cancelled_one_takes_no_share(self, seed_user, unplanned):
        """With the first cancelled, all $80.00 comes out of the second."""
        cancelled_by_hand(db.session, unplanned)
        unplanned.template.archive(display_today())
        db.session.commit()
        _item, (second,) = set_aside(seed_user, unplanned.pay_period, name="Surprises")
        bought_once(seed_user, unplanned.pay_period, "Order", planned="80.00")

        assert _taken_and_left(unplanned)[0] == Decimal("0")
        assert _taken_and_left(second) == (Decimal("80.00"), Decimal("270.00"))


class TestWhatItReads:
    """Nothing where nothing is set aside, and once for a whole page where something is."""

    @staticmethod
    def _asked(rows, basis):
        """The statements pricing *rows* on *basis* ran, *rows* and what prices them loaded."""
        _answer, statements = capture_sql_statements(lambda: money_by_key(rows, basis))
        return statements

    def test_an_owner_who_sets_nothing_aside_pays_for_no_read(
        self, seed_user, seed_periods_today,
    ):
        """Groceries, priced again on another read of the owner's money."""
        groceries = generate_row_of(envelope_item(seed_user), seed_periods_today[4])
        bought_once(seed_user, seed_periods_today[4], "Order", "80.00")
        whose = (groceries.user_id, groceries.scenario_id)
        money_by_key([groceries], derived_amount_basis(*whose))

        assert not self._asked([groceries], derived_amount_basis(*whose))

    def test_four_paychecks_cost_what_one_does(self, seed_user, seed_periods_today):
        """And asked again on the same read, nothing."""
        periods = seed_periods_today[4:8]
        _item, rows = set_aside(seed_user, *periods)
        for period in periods:
            bought_once(seed_user, period, "Order", planned="80.00")
        whose = (rows[0].user_id, rows[0].scenario_id)
        money_by_key(rows, derived_amount_basis(*whose))
        basis = derived_amount_basis(*whose)

        one = self._asked(rows[:1], derived_amount_basis(*whose))
        four = self._asked(rows, basis)

        assert len(four) == len(one) > 0
        assert not self._asked(rows, basis)


def test_on_the_calendar_it_comes_to_what_is_left_and_what_was_bought_in_it(
    seed_user, unplanned,
):
    """$20.00 inside it and an $80.00 order: 20 + 250 = $270.00, the order drawn by itself."""
    spend_on_payday(unplanned, "20.00")
    bought_once(seed_user, unplanned.pay_period, "Order", planned="80.00")

    assert priced_alone(
        whole_amounts_by_key, unplanned,
        derived_amount_basis(unplanned.user_id, unplanned.scenario_id),
    ) == Decimal("270.00")
