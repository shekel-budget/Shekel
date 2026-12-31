"""
Shekel Budget App -- a card works out its payment inside its own balance

Plan step **credit_card:CC-6**, its task#2677 (ruling **R-CC22**; design
3.5): ``price = max(0, min(A - X, what is left now))``, its ``A - X`` half here, one
case per the ruling's sentences, each figure computed by hand in the test that
asserts it.  The ceiling above that figure is
:mod:`tests.test_services.test_card_payment_follows_what_is_owed`, and for a
statement :mod:`tests.test_services.test_card_statement_left_after_an_update` too.

**The calendar** is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30, Feb 13 and
Feb 27 2026 onward.  **The card closes on the 5th and falls due on the 27th**
unless a test says otherwise, so the statement closing Jan 5 is valued at the end
of Jan 5 and falls due Jan 27 (P1).  **Each pass is held at Jan 1**, ahead of
every row, unless a test holds it later to make a row overdue.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import (
    CardPaymentModeEnum,
    StatusEnum,
)
from app.exceptions import AmountUnresolvable
from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service, transfer_service
from app.services.balance_at import (
    BalanceContext,
    balance_at,
    cash_balance_at,
    grid_balance_view,
)
from app.services.cash_ledger import (
    AmountRule,
    amounts_by_key,
    contributions_by_key,
    derived_amount_basis,
    transfer_amount_rule,
)
from app.services.definition_price import todays_price
from app.services.obligations_aggregator import template_monthly_or_none
from app.services.transfer_legs import side_legs
from tests._card_charges import plan_charge, post_charge
from tests._card_payments import (
    one_off_payment,
    payment_due,
    payment_price,
    settle_payment,
    type_over_payment,
    worked_out_payment,
)
from tests._card_terms import a_visa, a_visa_with_no_terms
from tests._events import event_of
from tests._test_helpers import add_txn, priced_alone

_JAN_1 = date(2026, 1, 1)
_ZERO = Decimal("0.00")


class TestEverythingOnTheCard:
    """The balance at the end of the day before the row, less what is not inside."""

    def test_five_hundred_owed_pays_five_hundred(self, seed_user, seed_periods):
        """$500 charged Jan 5: Jan 2 owes $0.00, Jan 16 $500, and Jan 30 is clear."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        assert payment_price(template, date(2026, 1, 2)) == _ZERO
        assert payment_price(template, date(2026, 1, 16)) == Decimal("500.00")
        assert payment_price(template, date(2026, 1, 30)) == _ZERO

    def test_the_prices_are_inside_the_cards_balance(self, seed_user, seed_periods):
        """The card owes $500 on Jan 15, and nothing once the payment lands Jan 16."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_1)

        assert cash_balance_at(card, ctx, date(2026, 1, 15)) == Decimal("-500.00")
        assert cash_balance_at(card, ctx, date(2026, 1, 16)) == _ZERO
        assert cash_balance_at(card, ctx, date(2026, 3, 1)) == _ZERO

    def test_three_hundred_typed_over_leaves_two_hundred(
        self, seed_user, seed_periods,
    ):
        """$300 typed over $500: that row is $300, and Jan 30 picks up the $200."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        row = payment_due(template, date(2026, 1, 16))

        type_over_payment(row, "300.00")

        assert transfer_amount_rule(row) is AmountRule.OWN
        assert payment_price(template, date(2026, 1, 16)) == Decimal("300.00")
        assert payment_price(template, date(2026, 1, 30)) == Decimal("200.00")
        assert payment_price(template, date(2026, 2, 13)) == _ZERO

    def test_a_one_off_in_the_same_paycheck_shrinks_the_row(
        self, seed_user, seed_periods,
    ):
        """$100 placed Jan 16 beside $500 owed: the row is $400, and P1 pays $500."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        one_off_payment(seed_user, card, seed_periods[1], "100.00", date(2026, 1, 16))

        assert payment_price(template, date(2026, 1, 16)) == Decimal("400.00")
        assert payment_price(template, date(2026, 1, 30)) == _ZERO

        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_1)
        view = grid_balance_view(seed_user["account"], ctx)
        assert view.columns[seed_periods[1].id].expense == Decimal("500.00")

    def test_an_overdue_row_is_not_paid_twice(self, seed_user, seed_periods):
        """Read Feb 5 with Jan 16's $500 unpaid: Jan 30 owes $500 less that $500."""
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        assert payment_price(template, date(2026, 1, 16), date(2026, 2, 5)) == (
            Decimal("500.00")
        )
        assert payment_price(template, date(2026, 1, 30), date(2026, 2, 5)) == _ZERO

    def test_a_row_paid_late_is_not_paid_twice(self, seed_user, seed_periods):
        """Jan 16's $500 paid Feb 3: not inside Jan 29's $500, and still subtracted."""
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        row = payment_due(template, date(2026, 1, 16))
        type_over_payment(row, "500.00")
        settle_payment(row, date(2026, 2, 3))

        assert payment_price(template, date(2026, 1, 30), date(2026, 2, 5)) == _ZERO
        assert payment_price(template, date(2026, 2, 13), date(2026, 2, 5)) == _ZERO

    def test_a_purchase_on_payday_rolls_to_the_next_row(
        self, seed_user, seed_periods,
    ):
        """$50 charged on Jan 16 itself is not in that row, and is in Jan 30's."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        plan_charge(seed_user, card, seed_periods[1], "50.00", date(2026, 1, 16))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        assert payment_price(template, date(2026, 1, 16)) == Decimal("500.00")
        assert payment_price(template, date(2026, 1, 30)) == Decimal("50.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_owing_nothing_prices_zero(self, seed_user):
        """No charge at all: every row is $0.00."""
        template = worked_out_payment(
            seed_user, a_visa(seed_user), CardPaymentModeEnum.CARD_BALANCE,
        )

        assert payment_price(template, date(2026, 1, 16)) == _ZERO
        assert str(payment_price(template, date(2026, 1, 16))) == "0.00"

    def test_a_card_in_credit_floors_at_zero(self, seed_user, seed_periods):
        """$25 held in credit on Jan 15 reads -$25.00 owed, and the floor holds."""
        card = a_visa(seed_user)
        add_txn(
            db.session, seed_user, seed_periods[0], "Reward", Decimal("25.00"),
            is_income=True, due_date=date(2026, 1, 5), account=card,
        )
        db.session.commit()
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)

        assert payment_price(template, date(2026, 1, 16)) == _ZERO

    def test_two_rows_on_one_day_pay_once(self, seed_user, seed_periods):
        """A row moved onto Jan 16 sees the earlier id as a credit: $500, then $0."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        first = payment_due(template, date(2026, 1, 16))
        second = payment_due(template, date(2026, 1, 30))
        second.pay_period_id = seed_periods[1].id
        second.stated_due_date = date(2026, 1, 16)
        db.session.commit()
        ctx = BalanceContext.build(template.user_id, as_of=_JAN_1)

        assert first.id < second.id
        assert priced_alone(amounts_by_key, first, ctx.amounts()) == Decimal("500.00")
        assert priced_alone(amounts_by_key, second, ctx.amounts()) == _ZERO


class TestTheStatementBalance:
    """The statement closing before the row, less the credits after that close."""

    def test_eight_hundred_less_the_hundred_before_the_due_date(
        self, seed_user, seed_periods,
    ):
        """$800 at the Jan 5 close, $100 Jan 16, $100 Jan 30: Jan 27 pays $700.

        The Jan 30 payment falls after the due date, so it is not subtracted.
        The next row reads the Feb 5 statement: -800 + 100 + 700 + 100 = +100
        held, so nothing is owed.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        one_off_payment(seed_user, card, seed_periods[1], "100.00", date(2026, 1, 16))
        one_off_payment(seed_user, card, seed_periods[2], "100.00", date(2026, 1, 30))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
            on_due_dates=True,
        )

        assert payment_price(template, date(2026, 1, 27)) == Decimal("700.00")
        assert payment_price(template, date(2026, 2, 27)) == _ZERO

    def test_a_payment_the_day_after_the_close_counts(self, seed_user, seed_periods):
        """$100 dated Jan 6 is outside the Jan 5 figure, so it is subtracted."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        one_off_payment(seed_user, card, seed_periods[0], "100.00", date(2026, 1, 6))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
            on_due_dates=True,
        )

        assert payment_price(template, date(2026, 1, 27)) == Decimal("700.00")

    @pytest.mark.parametrize(
        ("paid_on", "still_asked"),
        [(date(2026, 1, 5), "25.00"), (date(2026, 1, 6), "0.00")],
        ids=["on-the-closing-day", "the-day-after"],
    )
    def test_a_payment_on_the_closing_day_is_not_toward_that_statement(
        self, seed_user, seed_periods, paid_on, still_asked,
    ):
        """$100 on Jan 5 lowers the Jan 5 statement; on Jan 6 it pays toward it.

        On the closing day it is inside the statement: 800 - 100 = $700, whose
        minimum is max(2% x 700 = 14, 25) = $25.00, none of it paid since.  The
        day after, the statement is $800, its minimum max(16, 25) = $25.00, and
        the $100 has met it: $0.00.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        one_off_payment(seed_user, card, seed_periods[0], "100.00", paid_on)
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT,
            on_due_dates=True,
        )

        assert payment_price(template, date(2026, 1, 27)) == Decimal(still_asked)

    def test_a_payment_made_early_counts_from_the_day_it_moved(
        self, seed_user, seed_periods,
    ):
        """$100 planned for Jan 30 and paid Jan 20: Jan 27 pays $700, not $800.

        Dated by its row alone it would fall after the due date and the card
        would be paid that $100 twice.
        """
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        early = one_off_payment(
            seed_user, card, seed_periods[2], "100.00", date(2026, 1, 30),
        )
        settle_payment(early, date(2026, 1, 20))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
            on_due_dates=True,
        )

        assert payment_price(template, date(2026, 1, 27), date(2026, 1, 21)) == (
            Decimal("700.00")
        )

    def test_a_due_date_that_is_a_closing_day_pays_the_statement_before_it(
        self, seed_user, seed_periods,
    ):
        """Due the 31st, 28 days: Jan 31 pays Jan 3's $800, not Jan 31's own.

        Jan 3 (Jan 31 less 28) falls due the day the next statement closes, Jan
        31 (Feb 28 less 28).  Feb 28 pays Jan 31's: $800 + $200 charged Jan 20 =
        $1,000, less the Jan 31 row's $800, which lands on the closing day,
        inside that statement: $200.
        """
        card = a_visa(seed_user, due_day=31, days=28)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        plan_charge(seed_user, card, seed_periods[1], "200.00", date(2026, 1, 20))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
            on_due_dates=True,
        )

        assert payment_price(template, date(2026, 1, 31)) == Decimal("800.00")
        assert payment_price(template, date(2026, 2, 28)) == Decimal("200.00")

    def test_a_payday_that_is_a_closing_day_pays_the_statement_before_it(
        self, seed_user, seed_periods,
    ):
        """Due the 10th, 25 days: payday Jan 16 is a close, so it pays Dec 16's $0.00.

        Feb 10 less 25 is Jan 16 and Jan 10 less 25 is Dec 16.  Read on Jan 16
        the statement closing that day is still open, so its $800 waits for the
        next payday, Jan 30.
        """
        card = a_visa(seed_user, due_day=10, days=25)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
        )

        assert payment_price(template, date(2026, 1, 16)) == _ZERO
        assert payment_price(template, date(2026, 1, 30)) == Decimal("800.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_a_dormant_card_refuses(self, seed_user):
        """A statement's rule on a card with no terms refuses rather than guess."""
        template = worked_out_payment(
            seed_user, a_visa_with_no_terms(seed_user),
            CardPaymentModeEnum.STATEMENT_BALANCE,
        )

        with pytest.raises(AmountUnresolvable, match="no terms"):
            payment_price(template, date(2026, 1, 16))


class TestTheMinimum:
    """That statement's minimum (2.00%, floor $25.00), less the same credits."""

    def test_the_floor_binds_on_eight_hundred(self, seed_user, seed_periods):
        """2% of $800 is $16.00, so the floor's $25.00 is due."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT,
            on_due_dates=True,
        )

        assert payment_price(template, date(2026, 1, 27)) == Decimal("25.00")

    def test_the_percent_binds_on_two_thousand(self, seed_user, seed_periods):
        """2% of $2,000 is $40.00, above the floor."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "2000.00", date(2026, 1, 3))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT,
            on_due_dates=True,
        )

        assert payment_price(template, date(2026, 1, 27)) == Decimal("40.00")

    def test_a_credit_shrinks_it_and_the_floor_is_zero(
        self, seed_user, seed_periods,
    ):
        """$25.00 less $10 sent Jan 16 is $15.00; less a further $50 is $0.00."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        one_off_payment(seed_user, card, seed_periods[1], "10.00", date(2026, 1, 16))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT,
            on_due_dates=True,
        )
        assert payment_price(template, date(2026, 1, 27)) == Decimal("15.00")

        one_off_payment(seed_user, card, seed_periods[1], "50.00", date(2026, 1, 20))
        assert payment_price(template, date(2026, 1, 27)) == _ZERO


class TestEveryReaderReadsOneAnswer:
    """Checking's leg, the card's leg, and the paycheck the payment falls in."""

    def test_both_legs_read_one_figure(self, seed_user, seed_periods):
        """Each leg's amount and contribution is the row's $700.00, to the cent."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "700.00", date(2026, 1, 3))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
            on_due_dates=True,
        )
        ctx = BalanceContext.build(template.user_id, as_of=_JAN_1)
        legs = side_legs(payment_due(template, date(2026, 1, 27)))

        amounts = amounts_by_key(legs, ctx.amounts())
        contributions = contributions_by_key(legs, ctx.amounts())

        assert list(amounts.values()) == [Decimal("700.00"), Decimal("700.00")]
        assert list(contributions.values()) == [
            Decimal("700.00"), Decimal("700.00"),
        ]

    def test_the_payable_lands_in_the_due_dates_paycheck_on_checking(
        self, seed_user, seed_periods,
    ):
        """Due Jan 27 is P1's: checking pays $700 there and nothing in P0 or P2."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "700.00", date(2026, 1, 3))
        worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
            on_due_dates=True,
        )
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_1)
        checking = seed_user["account"]
        view = grid_balance_view(checking, ctx)

        assert view.columns[seed_periods[0].id].expense == _ZERO
        assert view.columns[seed_periods[1].id].expense == Decimal("700.00")
        assert view.columns[seed_periods[2].id].expense == _ZERO
        before = balance_at(checking, ctx, date(2026, 1, 26))
        after = balance_at(checking, ctx, date(2026, 1, 27))
        assert before - after == Decimal("700.00")


class TestARowOutsideThePlanStillAnswers:
    """A budget figure is asked of every status, so the rule answers for all."""

    def test_a_cancelled_row_is_priced_and_counts_as_no_credit(
        self, seed_user, seed_periods,
    ):
        """Cancelled Jan 16 answers $500; Jan 30 still owes $500, nothing paid it."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        row = payment_due(template, date(2026, 1, 16))
        transfer_service.update_transfer(
            row.id, row.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()

        assert payment_price(template, date(2026, 1, 16)) == Decimal("500.00")
        assert payment_price(template, date(2026, 1, 30)) == Decimal("500.00")

    def test_a_deleted_row_is_not_the_payment_that_took_its_place(
        self, seed_user, seed_periods,
    ):
        """Jan 16's row deleted and another in its place: that one pays $500, the deleted $0.

        A row outside the plan counts every planned payment dated by its day, so the $500
        the new row pays that day leaves it nothing.  Read by its place alone, the deleted
        row would answer the new one's $500.
        """
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        deleted = payment_due(template, date(2026, 1, 16))
        taker = payment_due(template, date(2026, 1, 30))
        place = deleted.place_in_line
        deleted.is_deleted = True
        db.session.flush()
        taker.place_in_line, taker.pay_period_id = place, seed_periods[1].id
        taker.stated_due_date = date(2026, 1, 16)
        db.session.commit()
        ctx = BalanceContext.build(template.user_id, as_of=_JAN_1)

        assert priced_alone(amounts_by_key, taker, ctx.amounts()) == Decimal("500.00")
        assert priced_alone(amounts_by_key, deleted, ctx.amounts()) == _ZERO

    def test_a_settled_rows_own_money_comes_out_of_its_price(
        self, seed_user, seed_periods,
    ):
        """Paid Jan 10 for $500: inside the Jan 15 balance, so it comes back out.

        Read without that, the row that cleared the card would price itself at
        $0.00.  Settled through the door while still worked out (task#2859).
        """
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        row = payment_due(template, date(2026, 1, 16))
        settle_payment(row, date(2026, 1, 10))
        assert transfer_amount_rule(row) is AmountRule.CARD_PAYMENT
        assert event_of(row).amount == Decimal("500.00")

        assert payment_price(template, date(2026, 1, 16), date(2026, 1, 12)) == (
            Decimal("500.00")
        )


class TestTheRefusals:
    """A basis that cannot answer says so; no figure stands in."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_basis_with_no_read_pass_refuses(self, seed_user):
        """Nothing can work the price out without the card's fold."""
        template = worked_out_payment(
            seed_user, a_visa(seed_user), CardPaymentModeEnum.CARD_BALANCE,
        )
        row = payment_due(template, date(2026, 1, 16))

        with pytest.raises(AmountUnresolvable, match="no read pass"):
            priced_alone(
                amounts_by_key, row, derived_amount_basis(row.user_id, row.scenario_id),
            )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_basis_of_another_scenario_refuses(self, seed_user):
        """The fold is one scenario's, so another's basis cannot price the row."""
        template = worked_out_payment(
            seed_user, a_visa(seed_user), CardPaymentModeEnum.CARD_BALANCE,
        )
        row = payment_due(template, date(2026, 1, 16))
        ctx = BalanceContext.build(row.user_id, as_of=_JAN_1)
        foreign = replace(ctx.amounts(), scenario_id=row.scenario_id + 1)

        with pytest.raises(AmountUnresolvable, match="another"):
            priced_alone(amounts_by_key, row, foreign)


class TestTheDefinitionStatesNoPrice:
    """A worked-out payment has no series, and its pages read its next row."""

    @pytest.mark.usefixtures("seed_periods")
    def test_it_does_not_own_its_amount(self, seed_user):
        """The one predicate says no, and the write door refuses a series."""
        template = worked_out_payment(
            seed_user, a_visa(seed_user), CardPaymentModeEnum.CARD_BALANCE,
        )

        assert template_amount_service.owns_its_amount(template) is False
        with pytest.raises(ValueError):
            template_amount_service.set_amount(
                template, Decimal("100.00"), effective_on=_JAN_1,
            )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_plain_transfer_into_a_card_still_does(self, seed_user):
        """The control: with no settings, the same definition keeps rule 3."""
        template = TransferTemplate(
            user_id=seed_user["user"].id,
            newest_from_account_id=seed_user["account"].id,
            newest_to_account_id=a_visa(seed_user).id,
            name="Fixed to the Visa",
        )

        assert template_amount_service.owns_its_amount(template) is True

    def test_todays_price_is_the_next_rows(self, seed_user, seed_periods):
        """Read Jan 20 in statement mode: Jan 27's $700, not $0.00 for a row today."""
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "700.00", date(2026, 1, 3))
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE,
            on_due_dates=True,
        )
        ctx = BalanceContext.build(template.user_id, as_of=date(2026, 1, 20))

        assert todays_price([template], ctx)[template].amount == Decimal("700.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_todays_price_is_zero_with_no_row_left(self, seed_user):
        """Every row gone: $0.00."""
        template = worked_out_payment(
            seed_user, a_visa(seed_user), CardPaymentModeEnum.CARD_BALANCE,
        )
        for row in template.transfers:
            row.is_deleted = True
        db.session.commit()
        ctx = BalanceContext.build(template.user_id, as_of=_JAN_1)

        assert todays_price([template], ctx)[template].amount == _ZERO


class TestTheNextRowIsTheOneItsNextDateNames:
    """The definition's figure is its first row still planned on or after the day.

    task#3700: the row the Recurring page's Next column names, worked
    out or typed over (the column reads this same answer since task#3894,
    :mod:`tests.test_services.test_the_recurring_page_names_a_card_payment`).
    It was the earliest worked-out row still in the plan, so an unmarked row
    dated before the day held the figure, and a typed row was passed by.  $800
    of groceries on the card Jan 3, counted from that date.
    """

    def test_an_unmarked_row_before_the_day_is_not_next(
        self, seed_user, seed_periods,
    ):
        """Read Jan 5: Jan 16's $800, not Jan 2's $0.00, and no monthly figure.

        Jan 2's row owes what the card held at the end of Jan 1: $0.00.  Jan 16's
        owes the $800 on it at the end of Jan 15.  The Jan 2 row is unmarked and
        dated before Jan 5, so it is not next.  No one figure of the payment
        repeats, so it has no monthly one, where $800 x 26 / 12 = $1,733.33 would
        have stood for one purchase.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        jan_5 = date(2026, 1, 5)
        ctx = BalanceContext.build(template.user_id, as_of=jan_5)

        assert payment_price(template, date(2026, 1, 2), jan_5) == _ZERO
        assert payment_price(template, date(2026, 1, 16), jan_5) == Decimal("800.00")
        assert todays_price([template], ctx)[template].amount == Decimal("800.00")
        assert template_monthly_or_none([template], ctx)[template] is None

    def test_a_row_dated_on_the_day_is_next(self, seed_user, seed_periods):
        """Read Jan 16 itself: Jan 16's $800, as the page's Next column names Jan 16.

        Jan 30's row would read $0.00, the $800 being Jan 16's.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        jan_16 = date(2026, 1, 16)
        ctx = BalanceContext.build(template.user_id, as_of=jan_16)

        assert payment_price(template, date(2026, 1, 30), jan_16) == _ZERO
        assert todays_price([template], ctx)[template].amount == Decimal("800.00")

    def test_a_row_typed_over_is_next_at_its_own_figure(
        self, seed_user, seed_periods,
    ):
        """Jan 16 typed to $300, read Jan 5: $300.00, not Jan 30's other $500.

        800 - 300 = $500 waits for Jan 30, the worked-out row after it.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        type_over_payment(payment_due(template, date(2026, 1, 16)), "300.00")
        jan_5 = date(2026, 1, 5)
        ctx = BalanceContext.build(template.user_id, as_of=jan_5)

        assert payment_price(template, date(2026, 1, 30), jan_5) == Decimal("500.00")
        assert todays_price([template], ctx)[template].amount == Decimal("300.00")

    def test_after_an_unmarked_row_it_is_the_row_after(self, seed_user, seed_periods):
        """Read Jan 20, Jan 16's $800 unmarked and $50 more Jan 18: Jan 30's $50.00.

        Jan 16's $800 is still to leave checking, from Jan 21, and the grid shows
        it there; Jan 30's row owes the card's end of Jan 29: 800 + 50 - 800 = $50.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        plan_charge(seed_user, card, seed_periods[1], "50.00", date(2026, 1, 18))
        template = worked_out_payment(seed_user, card, CardPaymentModeEnum.CARD_BALANCE)
        jan_20 = date(2026, 1, 20)
        ctx = BalanceContext.build(template.user_id, as_of=jan_20)

        assert payment_price(template, date(2026, 1, 16), jan_20) == Decimal("800.00")
        assert todays_price([template], ctx)[template].amount == Decimal("50.00")
