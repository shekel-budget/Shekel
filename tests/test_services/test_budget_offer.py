"""The amount suggested for a budget, and one turned down (step#7650, task#7912).

Each line is made by hand, so a case is its rounds and the amount planned.  Where chance is what
is in question the rounds are nine: four *d* above the average, four *d* below it and one on it.
Their standard deviation is then *d* (8 x d x d / 8) and a standard error *d* / 3, so 3 of them
are *d* and 1.5 of them are *d* / 2.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import LeftoverAnswerEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.budget_check import BudgetKind
from app.services.budget_offer import (
    Shown,
    line_as_shown,
    suggested,
    turn_down,
    was_turned_down,
)
from app.services.template_amount_service import set_amount
from tests._budgets import a_budget, a_line, charged, checked, line_of

def _spread(average, by):
    """Nine rounds averaging *average*, *by* apart from it (module docstring)."""
    middle, off = Decimal(average), Decimal(by)
    return [middle + off, middle - off] * 4 + [middle]


class TestWhatIsSuggested:
    """An amount its own rounds say, or nothing."""

    def test_the_average_in_whole_dollars(self):
        """Eight of 580.40 on $500.00: $580.00; eight of 580.50: $581.00."""
        assert suggested(a_line("500.00", *["580.40"] * 8)) == Decimal("580.00")
        assert suggested(a_line("500.00", *["580.50"] * 8)) == Decimal("581.00")

    def test_less_as_well_as_more(self):
        """Eight of 60.00 on $80.00: $60.00."""
        assert suggested(a_line("80.00", *["60.00"] * 8)) == Decimal("60.00")

    def test_nothing_before_eight_rounds(self):
        """Seven of 580.00 on $500.00 is a line in the list, with no amount."""
        line = a_line("500.00", *["580.00"] * 7)

        assert line.is_off is True
        assert suggested(line) is None

    def test_nothing_within_5_percent(self):
        """Eight of 524.99 on $500.00, and $525.00 for eight of 525.00."""
        assert suggested(a_line("500.00", *["524.99"] * 8)) is None
        assert suggested(a_line("500.00", *["525.00"] * 8)) == Decimal("525.00")

    def test_nothing_chance_explains(self):
        """20.00 over with 3 standard errors of 20.00 may be chance; 21.00 over is not."""
        assert suggested(a_line("100.00", *_spread("120.00", "20.00"))) is None
        assert suggested(a_line("100.00", *_spread("121.00", "20.00"))) == Decimal("121.00")

    def test_one_time_expenses_by_their_looser_test(self):
        """1.5 errors of 40.00 / 3 are 20.00, where any other budget needs more than 40.00."""
        once = {"kind": BudgetKind.ONE_TIME}
        past = _spread("121.00", "40.00")

        assert suggested(a_line("100.00", *_spread("120.00", "40.00"), **once)) is None
        assert suggested(a_line("100.00", *past, **once)) == Decimal("121.00")
        assert suggested(a_line("100.00", *past)) is None

    def test_nothing_that_is_no_change(self):
        """Eight of 5.30 on $5.00 are 6% over, and $5.00 in whole dollars."""
        assert suggested(a_line("5.00", *["5.30"] * 8)) is None

    def test_nothing_below_zero(self):
        """Eight paychecks of refunds say no amount; eight of nothing say $0.00."""
        once = {"kind": BudgetKind.ONE_TIME}

        assert suggested(a_line("200.00", *["-10.00"] * 8, **once)) is None
        assert suggested(a_line("200.00", *["0.00"] * 8, **once)) == Decimal("0.00")

    def test_nothing_for_an_amount_of_nothing_that_came_to_it(self):
        """$0.00 set aside and nothing bought once is as planned, and no line on top."""
        line = a_line("0.00", *["0.00"] * 8, kind=BudgetKind.ONE_TIME)

        assert (line.is_off, suggested(line)) == (False, None)

    def test_never_less_for_money_that_is_topped_up(self):
        """Saving 30.00 of $50.00 a round is what it is for; running over is not."""
        topped_up = {"kind": BudgetKind.TOPPED_UP}

        assert suggested(a_line("50.00", *["20.00"] * 8, **topped_up)) is None
        assert suggested(a_line("50.00", *["60.00"] * 8, **topped_up)) == Decimal("60.00")

    def test_a_bills_price_to_the_cent(self):
        """$21.34 twice running on $21.00, which is 1.6% over and not chance."""
        line = a_line("21.00", "21.34", "21.34", kind=BudgetKind.BILL, price="21.34")

        assert suggested(line) == Decimal("21.34")

    def test_nothing_for_a_bill_that_varies(self):
        """Eight of about 150.00 on $100.00 with no two running the same: no amount."""
        line = a_line("100.00", *["149.00", "151.00"] * 4, kind=BudgetKind.BILL)

        assert line.is_off is True
        assert suggested(line) is None


class TestOneTurnedDown:
    """It comes back only when it says something new."""

    @pytest.mark.parametrize("came, again", [
        # Still about what he turned down, or back toward the $500.00 he kept.
        (["605.00"] * 8, None), (["560.00"] * 8, None),
        # 630.00 is 4.1% past $605.00 and 640.00 is 5.8%.
        (["630.00"] * 8, None), (["640.00"] * 8, "640.00"),
        # 3 standard errors of 60.00: 640.00 is clearly past $500.00 and not past $605.00.
        (_spread("640.00", "60.00"), None),
        # The other side of $500.00.
        (["400.00"] * 8, "400.00"),
    ])
    def test_more_was_suggested(self, came, again):
        """$605.00, turned down for $500.00."""
        line = a_line("500.00", *came, said_no=("605.00", "500.00"))

        assert suggested(line) == (again and Decimal(again))

    @pytest.mark.parametrize("came, again", [
        ("400.00", None), ("460.00", None), ("385.00", None), ("370.00", "370.00"),
        ("560.00", "560.00"),
    ])
    def test_less_was_suggested(self, came, again):
        """$400.00, turned down for $500.00: 385.00 is 3.8% past it and 370.00 is 7.5%."""
        line = a_line("500.00", *[came] * 8, said_no=("400.00", "500.00"))

        assert suggested(line) == (again and Decimal(again))

    def test_it_lapses_with_the_amount_kept(self):
        """At $550.00 since, $605.00 is suggested for that amount as if never turned down."""
        line = a_line("550.00", *["605.00"] * 8, said_no=("605.00", "500.00"))

        assert suggested(line) == Decimal("605.00")

    @pytest.mark.parametrize("price, again", [
        ("90.00", None), ("95.00", "95.00"), ("85.00", "85.00"),
    ])
    def test_a_bill_is_suggested_any_other_price(self, price, again):
        """$90.00, turned down for $80.00."""
        line = a_line(
            "80.00", price, price, kind=BudgetKind.BILL, price=price, said_no=("90.00", "80.00"),
        )

        assert suggested(line) == (again and Decimal(again))


class TestTurningOneDown:
    """What is kept on the item, and what is refused."""

    def test_it_is_kept_and_the_line_stays(self, seed_user, seed_periods_today):
        """A $90.00 bill left at $80.00 is over still, and $95.00 twice is suggested.

        Changed to $85.00, the $95.00 he turns down next is for that amount.
        """
        phone = a_budget(
            seed_user, "Phone", "80.00", left_over=LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
        )
        for period in seed_periods_today[:2]:
            charged(phone, period, "90.00")
        line = line_of(seed_user, "Phone")
        assert suggested(line) == Decimal("90.00")
        assert was_turned_down(line) is False

        turn_down(line)
        db.session.commit()

        [still] = checked(seed_user).off
        assert (still.item.amount_turned_down, still.item.amount_kept) == (
            Decimal("90.00"), Decimal("80.00"),
        )
        assert (still.gap, suggested(still)) == (Decimal("10.00"), None)
        assert was_turned_down(still) is True

        for period in seed_periods_today[2:4]:
            charged(phone, period, "95.00")
        assert suggested(line_of(seed_user, "Phone")) == Decimal("95.00")

        set_amount(phone, Decimal("85.00"), effective_on=seed_periods_today[2].start_date)
        db.session.commit()
        turn_down(line_of(seed_user, "Phone"))
        assert (phone.amount_turned_down, phone.amount_kept) == (
            Decimal("95.00"), Decimal("85.00"),
        )

    def test_nothing_was_turned_down_where_nothing_is_said(self):
        """Back at the $500.00 he kept, there is no amount to have said no to."""
        line = a_line("500.00", *["500.00"] * 8, said_no=("605.00", "500.00"))

        assert was_turned_down(line) is False

    def test_he_answers_the_line_as_it_was_shown(self, seed_user, seed_periods_today):
        """A bill charged $90.00 twice on $80.00: his answer is to 90.00, its next due day, and
        the item as it was, and any of those changed since is no answer to what is there now.
        """
        phone = a_budget(
            seed_user, "Phone", "80.00", left_over=LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
        )
        food = a_budget(seed_user, "Food", "80.00")
        for period in seed_periods_today[:2]:
            charged(phone, period, "90.00")
        ctx = BalanceContext.build(seed_user["user"].id)
        due = line_of(seed_user, "Phone").planned.due
        shown = Shown(Decimal("90.00"), due, phone.version_id)

        assert line_as_shown(phone, shown, ctx).item is phone

        for item, other in (
            (phone, shown._replace(amount=Decimal("80.00"))),
            (phone, shown._replace(amount=Decimal("95.00"))),
            (phone, shown._replace(starts_on=due + timedelta(days=14))),
            (phone, shown._replace(version_id=phone.version_id - 1)),
            (food, shown._replace(version_id=food.version_id)),
        ):
            with pytest.raises(ValidationError, match=f"suggests for {item.name} has changed"):
                line_as_shown(item, other, ctx)
