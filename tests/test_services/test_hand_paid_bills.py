"""
Shekel Budget App -- the bills their owner pays by hand: which are to pay now, late or sent

step#7066 (:mod:`app.services.hand_paid_bills`).  The rules graded here are the card's recorded
decisions, each at the day it turns:

* **to pay now** from the day its paycheck begins, or from 7 days before it is due;
* **late** the day after it is due, which one nobody gave a day never is;
* **sent** once paid, until its bank shows it or its files reach 7 days past the day paid.

**The calendar** is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30, Feb 13 and fortnightly on,
saved through May 21.  Each case states the owner's day, and one that presses Paid the day it was
paid.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CardPaymentModeEnum, StatusEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.services import transaction_service
from app.services.balance_at import BalanceContext, unpaid
from app.services.cash_ledger import money_by_key
from app.services.hand_paid_bills import (
    HandPaid,
    HandPaidMark,
    ToPayNow,
    mark_of,
    marks_by_part,
    to_pay_now,
)
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    SaidOnItsForm,
    place_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from app.services.plan_parts import plan_parts
from app.services.transfer_legs import side_legs
from tests._card_payments import payment_due, type_over_payment, worked_out_payment
from tests._card_terms import a_visa
from tests._cards import add_card, add_savings
from tests._events import (
    bought,
    in_balance,
    matched,
    paid,
    paid_in_part,
    payment_of,
    shown,
    transferred,
)
from tests._hand_paid_bills import monthly_bill
from tests._reconcile_ticks import balance_typed_for
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    add_txn,
    capture_sql_statements,
    generate_row_of,
    generate_transfer_of,
    make_expense_template,
    make_income_template,
    make_transfer_template,
)

_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)

#: Which of ``seed_periods`` begins on each payday.
_FROM_JAN_2, _FROM_JAN_16, _FROM_JAN_30, _FROM_FEB_13 = range(4)


def _each_paycheck(seed_user, period, *, make=make_expense_template, **said):
    """*period*'s row of a new item that repeats every paycheck, ticked."""
    template = make(db.session, seed_user, **said)
    template.paid_by_hand = True
    return generate_row_of(template, period)


def _one_time_transfer(seed_user, savings, period, *, due_date):
    """$80.00 from checking to *savings* once, in *period*, ticked."""
    return place_one_time_transfer(
        OneTimeTransferToPlace(
            user_id=seed_user["user"].id, from_account_id=seed_user["account"].id,
            to_account_id=savings.id, name="Roof fund", amount=Decimal("80.00"),
            category_id=None, said=SaidOnItsForm(paid_by_hand=True),
        ),
        calendar_for(seed_user["user"].id).period_by_id(period.id),
        scenario_id=seed_user["scenario"].id, due_date=due_date,
    )


def _mark(plan, today):
    """How *plan* stands on *today*, off a fresh pass."""
    return mark_of(plan, unpaid(BalanceContext.build(plan.user_id)), today)


def _marks(*plans, today):
    """The mark each of *plans* is drawn with on *today*: ``None`` for one with none."""
    ctx = BalanceContext.build(plans[0].user_id)
    parts = plan_parts(plans, ctx)
    marks = marks_by_part(parts, money_by_key(plans, ctx.amounts()), ctx, today)
    return [marks.get(part.key) for part in parts]


def _count(seed_user, today):
    """The names of the bills to pay on *today*, and the day the next is due."""
    now = to_pay_now(BalanceContext.build(seed_user["user"].id), today)
    return [bill.name for bill in now.bills], now.next_day


@pytest.fixture(name="phone")
def _phone(seed_user, seed_periods):
    """The $50.00 phone due Jan 20, in the paycheck of Jan 16, paid by hand."""
    return monthly_bill(seed_user, seed_periods[_FROM_JAN_16], 20)


class TestWhenABillIsToPay:
    """The day each state begins and ends."""

    @pytest.mark.parametrize("today, mark", [
        # A week before Jan 20 is Jan 13, which comes before its paycheck's first day, Jan 16.
        (date(2026, 1, 12), HandPaidMark(HandPaid.AHEAD, _JAN_20)),
        (date(2026, 1, 13), HandPaidMark(HandPaid.TO_PAY, _JAN_20)),
        (_JAN_20, HandPaidMark(HandPaid.TO_PAY, _JAN_20)),
        (date(2026, 1, 21), HandPaidMark(HandPaid.LATE, _JAN_20, 1)),
        # Two paychecks on: 11 days left of January and 13 of February.
        (date(2026, 2, 13), HandPaidMark(HandPaid.LATE, _JAN_20, 24)),
    ])
    def test_a_bill_due_soon_after_its_payday(self, phone, today, mark):
        """The week before its due day is what makes it to pay, and the day after what is late."""
        assert _mark(phone, today) == mark

    @pytest.mark.parametrize("today, state", [
        (date(2026, 1, 15), HandPaid.AHEAD),
        (date(2026, 1, 16), HandPaid.TO_PAY),
    ])
    def test_a_bill_due_late_in_its_paycheck(self, seed_user, seed_periods, today, state):
        """Due Jan 29, a week before which is Jan 22: its paycheck's first day comes sooner."""
        rent = monthly_bill(seed_user, seed_periods[_FROM_JAN_16], 29, name="Rent")

        assert _mark(rent, today) == HandPaidMark(state, date(2026, 1, 29))

    @pytest.mark.parametrize("today, mark", [
        # A week before Jan 16 is Jan 9.
        (date(2026, 1, 8), HandPaidMark(HandPaid.AHEAD, _JAN_16)),
        (date(2026, 1, 9), HandPaidMark(HandPaid.TO_PAY, _JAN_16)),
        (_JAN_16, HandPaidMark(HandPaid.TO_PAY, _JAN_16)),
        (date(2026, 1, 17), HandPaidMark(HandPaid.LATE, _JAN_16, 1)),
        # 15 days left of January and 20 of February.
        (date(2026, 2, 20), HandPaidMark(HandPaid.LATE, _JAN_16, 35)),
    ])
    def test_one_that_repeats_every_paycheck_is_due_its_payday(
        self, seed_user, seed_periods, today, mark,
    ):
        """A card paid off each payday is due that day, as Josh was shown it (ruling#7700)."""
        cleaner = _each_paycheck(seed_user, seed_periods[_FROM_JAN_16], name="Cleaner")

        assert _mark(cleaner, today) == mark

    @pytest.mark.parametrize("due_date, today, mark", [
        (_JAN_20, _JAN_22, HandPaidMark(HandPaid.LATE, _JAN_20, 2)),
        # Due on no day, so it has no week ahead of one: its paycheck's first day, Jan 16.
        (None, date(2026, 1, 15), HandPaidMark(HandPaid.AHEAD, None)),
        (None, _JAN_16, HandPaidMark(HandPaid.TO_PAY, None)),
        (None, date(2026, 2, 20), HandPaidMark(HandPaid.TO_PAY, None)),
    ])
    def test_a_one_time_transfer_is_late_where_somebody_gave_it_a_day(
        self, seed_user, seed_periods, due_date, today, mark,
    ):
        """Due Jan 20 it is 2 days late on Jan 22; with no day it is only ever to pay."""
        sent = _one_time_transfer(
            seed_user, add_savings(seed_user), seed_periods[_FROM_JAN_16], due_date=due_date,
        )
        leaves, _reaches = side_legs(sent)

        assert _mark(leaves, today) == mark

    @pytest.mark.parametrize("due_date, today, mark", [
        (_JAN_22, date(2026, 1, 23), HandPaidMark(HandPaid.LATE, _JAN_22, 1)),
        (None, _JAN_20, HandPaidMark(HandPaid.TO_PAY, None)),
        (None, date(2026, 2, 20), HandPaidMark(HandPaid.TO_PAY, None)),
    ])
    def test_one_added_beside_it_is_late_where_somebody_gave_it_a_day(
        self, seed_user, phone, due_date, today, mark,
    ):
        """$26.50 added to the phone's row by hand on Jan 20 is not 4 days late that day."""
        added = add_txn(
            db.session, seed_user, phone.pay_period, phone.name, "26.50",
            due_date=due_date, category_key="Rent",
        )
        assert added.template_id == phone.template_id

        assert _mark(added, today) == mark


class TestWhatHasNoMark:
    """Everything its owner is not to pay by hand, and everything done with."""

    def test_a_bill_nobody_ticked(self, seed_user, phone):
        """The same phone, late or not, says nothing: it pays itself (ruling#7687)."""
        phone.template.paid_by_hand = False
        db.session.commit()

        assert _marks(phone, today=_JAN_22) == [None]
        assert _count(seed_user, _JAN_22) == ([], None)

    def test_income(self, seed_user, seed_periods):
        """Nobody pays it, whatever its item says."""
        pay = _each_paycheck(seed_user, seed_periods[_FROM_JAN_16], make=make_income_template)

        assert _marks(pay, today=_JAN_22) == [None]
        assert _count(seed_user, _JAN_22) == ([], None)

    def test_the_account_a_transfer_reaches(self, seed_user, seed_periods):
        """$200.00 to savings, due Jan 16: late where it leaves, and once in the count."""
        template = make_transfer_template(db.session, seed_user, add_savings(seed_user))
        template.paid_by_hand = True
        sent = generate_transfer_of(template, seed_periods[_FROM_JAN_16])

        assert _marks(*side_legs(sent), today=_JAN_22) == [
            HandPaidMark(HandPaid.LATE, _JAN_16, 6), None,
        ]
        assert _count(seed_user, _JAN_22) == (["Transfer to Savings"], None)

    def test_a_cancelled_one(self, phone):
        """It keeps its cell, and there is nothing to pay."""
        transaction_service.apply_requested_status(
            phone, ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()

        assert _marks(phone, today=_JAN_22) == [None]

    def test_a_bill_of_nothing(self, seed_user, seed_periods):
        """$0.00 is to pay for nobody (ruling#7018), and is no next day either."""
        free = monthly_bill(seed_user, seed_periods[_FROM_JAN_16], 20, amount="0.00")

        assert _mark(free, _JAN_22).state is HandPaid.LATE
        assert _marks(free, today=_JAN_22) == [None]
        assert _count(seed_user, _JAN_22) == ([], None)
        assert _count(seed_user, date(2026, 1, 5)) == ([], None)


class TestTheCount:
    """How many are to pay now, the one due longest ago, and the next one's day."""

    @pytest.mark.usefixtures("phone")
    def test_they_come_by_the_day_each_is_due(self, seed_user, seed_periods):
        """On Jan 22: water is 12 days late, the cleaner 6 and the phone 2; rent is ahead."""
        _each_paycheck(seed_user, seed_periods[_FROM_JAN_16], name="Cleaner")
        monthly_bill(seed_user, seed_periods[_FROM_JAN_30], 10, name="Rent")
        monthly_bill(seed_user, seed_periods[_FROM_JAN_2], 10, name="Water")
        db.session.commit()

        assert _count(seed_user, _JAN_22) == (["Water", "Cleaner", "Phone"], None)

    @pytest.mark.usefixtures("phone")
    def test_with_none_to_pay_it_names_the_next_ones_day(self, seed_user, seed_periods):
        """On Jan 5 the phone of Jan 20 is ahead, and so is the rent of Feb 10: the phone's day."""
        monthly_bill(seed_user, seed_periods[_FROM_JAN_30], 10, name="Rent")
        db.session.commit()

        assert _count(seed_user, date(2026, 1, 5)) == ([], _JAN_20)

    def test_a_paid_one_leaves_it(self, seed_user, seed_periods, phone):
        """Paid on Jan 20, the count is empty; the rent of Feb 10 is what comes next."""
        monthly_bill(seed_user, seed_periods[_FROM_JAN_30], 10, name="Rent")
        paid(phone, on=_JAN_20)

        assert _count(seed_user, _JAN_22) == ([], date(2026, 2, 10))

    def test_with_nothing_ticked_it_says_nothing(self, seed_user, seed_periods):
        """No bill and no day."""
        make_expense_template(db.session, seed_user)

        assert to_pay_now(
            BalanceContext.build(seed_user["user"].id), seed_periods[_FROM_JAN_16].start_date,
        ) == ToPayNow((), None)

    def test_a_card_owed_nothing_is_passed_over(self, seed_user, seed_periods):
        """The Visa owes $0.00, so its payments are too, but $40.00 typed over that of Jan 30.

        On Jan 17 the Jan 2 and Jan 16 payments are to pay by their paychecks and come to
        nothing, and the first with a figure is Jan 30's, 13 days off.
        """
        assert seed_periods[_FROM_JAN_30].start_date == date(2026, 1, 30)
        payment = worked_out_payment(
            seed_user, a_visa(seed_user), CardPaymentModeEnum.CARD_BALANCE,
        )
        payment.paid_by_hand = True
        type_over_payment(payment_due(payment, date(2026, 1, 30)), "40.00")

        assert _count(seed_user, date(2026, 1, 17)) == ([], date(2026, 1, 30))
        assert _count(seed_user, date(2026, 1, 23)) == (["Transfer to Visa"], None)


class TestSent:
    """A bill marked Paid, until its bank shows it.  The phone, $50.00, is paid on Jan 20."""

    #: As it is drawn on Jan 22, two days on.
    _SENT = HandPaidMark(HandPaid.SENT, _JAN_20, 2)

    @pytest.fixture(name="paid_phone")
    def _paid_phone(self, phone):
        """Paid pressed on Jan 20."""
        paid(phone, on=_JAN_20)
        db.session.commit()
        return phone

    @staticmethod
    def _files_to(seed_user, last, account=None):
        """A file of the account's covering Jan 1 to *last*."""
        return an_import(seed_user, account, declared=(date(2026, 1, 1), last))

    @pytest.mark.parametrize("last, is_sent", [
        (date(2026, 1, 15), True),
        (_JAN_20, True),
        (date(2026, 1, 26), True),
        (date(2026, 1, 27), False),
    ])
    def test_until_the_files_reach_a_week_past_it(self, seed_user, paid_phone, last, is_sent):
        """A week past Jan 20 is Jan 27: a file through then with no such line ends the wait."""
        self._files_to(seed_user, last)

        assert _marks(paid_phone, today=_JAN_22) == [self._SENT if is_sent else None]

    def test_it_says_how_long_ago(self, seed_user, paid_phone):
        """On the day itself it was sent 0 days ago, which a page calls today."""
        self._files_to(seed_user, date(2026, 1, 15))

        assert _marks(paid_phone, today=_JAN_20) == [HandPaidMark(HandPaid.SENT, _JAN_20, 0)]

    def test_an_account_no_file_is_imported_for_never_says_it(self, paid_phone):
        """No file could show it, so it is Paid, as it has always been."""
        assert _marks(paid_phone, today=_JAN_22) == [None]

    def test_a_line_matched_to_it_ends_it(self, seed_user, paid_phone):
        """The bank took $50.00 on Jan 21: shown."""
        statement = self._files_to(seed_user, _JAN_22)
        assert _marks(paid_phone, today=_JAN_22) == [self._SENT]
        matched(
            a_bank_line(seed_user, statement, amount="-50.00", posted_on=date(2026, 1, 21)),
            payment_of(paid_phone),
        )

        assert _marks(paid_phone, today=_JAN_22) == [None]

    def test_paid_in_two_it_waits_for_each(self, seed_user, phone):
        """$20.00 on Jan 17 and $30.00 on Jan 20: sent on the first, until the bank shows it."""
        statement = self._files_to(seed_user, _JAN_22)
        first = paid_in_part(phone, Decimal("20.00"), on=date(2026, 1, 17))
        paid(phone, on=_JAN_20)
        db.session.commit()
        assert _marks(phone, today=_JAN_22) == [HandPaidMark(HandPaid.SENT, date(2026, 1, 17), 5)]

        matched(
            a_bank_line(seed_user, statement, amount="-20.00", posted_on=date(2026, 1, 19)),
            first,
        )

        assert _marks(phone, today=_JAN_22) == [self._SENT]

    def test_ticked_in_a_balance_it_was_never_waiting(self, seed_user, phone):
        """Ticked as in the balance typed for Jan 21: the bank had it by then."""
        self._files_to(seed_user, date(2026, 1, 15))
        typed = balance_typed_for(seed_user["account"].id, date(2026, 1, 21))
        in_balance(db.session.get(AccountAnchorHistory, typed.anchor_id), phone)

        assert _marks(phone, today=_JAN_22) == [None]

    def test_one_put_on_a_card_says_cc_instead(self, seed_user, phone):
        """Credit on Jan 20: the card's file has not shown it, and the cell says CC."""
        card = add_card(seed_user)
        self._files_to(seed_user, date(2026, 1, 15), card)
        transaction_service.mark_as_credit(phone)

        assert _marks(phone, today=_JAN_22) == [None]

    def test_an_envelope_closed_on_its_purchases_was_sent_by_none(self, seed_user, seed_periods):
        """$40.00 was bought: closing it moves nothing, so there is nothing to wait for."""
        food = _each_paycheck(
            seed_user, seed_periods[_FROM_JAN_16], name="Groceries", amount="40.00",
            is_envelope=True,
        )
        self._files_to(seed_user, date(2026, 1, 15))
        bought(food, Decimal("40.00"), _JAN_20)
        paid(food)

        assert _marks(food, today=_JAN_22) == [None]

    def test_a_transfer_waits_on_the_account_it_left(self, seed_user, seed_periods):
        """Sent Jan 20 from checking, whose file ends Jan 15; savings has a file and no mark."""
        savings = add_savings(seed_user)
        sent = _one_time_transfer(
            seed_user, savings, seed_periods[_FROM_JAN_16], due_date=_JAN_20,
        )
        self._files_to(seed_user, date(2026, 1, 15))
        self._files_to(seed_user, date(2026, 1, 15), savings)
        transferred(sent, on=_JAN_20)

        assert _marks(*side_legs(sent), today=_JAN_22) == [self._SENT, None]

    @pytest.mark.parametrize("last, is_sent", [
        (date(2026, 1, 26), True), (date(2026, 1, 27), False),
    ])
    def test_the_other_banks_day_is_not_when_it_was_sent(
        self, seed_user, seed_periods, last, is_sent,
    ):
        """Sent Jan 20, and savings' bank showed it on Jan 22: checking's has yet to.

        The week it is waited for runs from the day it was sent, so to Jan 27.
        """
        savings = add_savings(seed_user)
        sent = _one_time_transfer(
            seed_user, savings, seed_periods[_FROM_JAN_16], due_date=_JAN_20,
        )
        self._files_to(seed_user, last)
        transferred(sent, on=_JAN_20)
        shown(sent, Decimal("80.00"), _JAN_22, account=savings)

        assert _marks(*side_legs(sent), today=_JAN_22) == [self._SENT if is_sent else None, None]


def test_a_page_of_bills_asks_what_one_bill_asks(seed_user, seed_periods):
    """Three unpaid and three sent take the statements one of each does."""
    an_import(seed_user, declared=(date(2026, 1, 1), date(2026, 1, 15)))

    def bills(names):
        """An unpaid and a sent bill for each of *names*."""
        made = [
            monthly_bill(seed_user, seed_periods[_FROM_JAN_16], 20, name=f"{name} {which}")
            for name in names for which in ("open", "sent")
        ]
        for row in made[1::2]:
            paid(row, on=_JAN_20)
        db.session.commit()
        return made

    def asked(plans):
        """How many statements drawing *plans* takes, and the marks."""
        ctx = BalanceContext.build(seed_user["user"].id)
        parts, money = plan_parts(plans, ctx), money_by_key(plans, ctx.amounts())
        marks, statements = capture_sql_statements(
            lambda: marks_by_part(parts, money, ctx, _JAN_22),
        )
        return len(statements), sorted(mark.state.value for mark in marks.values())

    one, more = bills("A"), bills("BCD")

    assert asked(one)[1] == ["late", "sent"]
    assert asked(more) == (asked(one)[0], ["late"] * 3 + ["sent"] * 3)


def test_counting_many_asks_what_counting_one_asks(seed_user, seed_periods):
    """Three bills to pay are priced together, so the count takes the statements one does."""
    def asked():
        """How many statements the count takes, and what it says."""
        db.session.expire_all()
        said, statements = capture_sql_statements(lambda: _count(seed_user, _JAN_22))
        return len(statements), said

    monthly_bill(seed_user, seed_periods[_FROM_JAN_16], 18, name="A")
    db.session.commit()
    one = asked()
    for day, name in ((19, "B"), (20, "C")):
        monthly_bill(seed_user, seed_periods[_FROM_JAN_16], day, name=name)
    db.session.commit()

    assert one[1] == (["A"], None)
    assert asked() == (one[0], (["A", "B", "C"], None))
