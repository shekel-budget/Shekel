"""Which paycheck recorded money counts in, and how a page finds it (step#6537).

**Money counts in the paycheck holding the day it was paid or bought**, wherever its plan is
planned (ruling#7991, ruling#8016, ruling#8023).  Pay counts in the paycheck it is for
(ruling#8018).

Every plan here is planned in the sixth of ``seed_periods``' ten paychecks, and its money is
recorded as moving in another, so that a rule asking where the plan is answers wrong each time.
The paychecks are two weeks each from 2026-01-02, and are named here by their place, the first
being 0.  Today is 2026-06-01, past the last one's end, so any of their days can be recorded.
"""

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import transaction_service, transfer_service
from app.services.money_moved import may_count_in, recorded_for_each, recorded_on
from app.services.pay_calendar import calendar_for
from app.services.transfer_legs import transfer_sides
from tests._card_payments import PAYMENT, due_date_transfer, generate_payments, payment_due
from tests._card_terms import a_visa
from tests._cards import add_card
from tests._empty import EMPTY_LIST
from tests._events import bought, in_balance, matched, paid, paid_in_part, transferred
from tests._ledger_rows import an_assertion
from tests._plans import savings_of
from tests._salary_profiles import day_job_profile
from tests._settle_days import an_entered_day
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    capture_sql_statements,
    create_account_of_type,
    create_transfer,
    freeze_today,
    generate_row_of,
    make_income_template,
    one_off_row_of,
)

#: The paycheck every plan is planned in, 2026-03-13 to 03-26.
_PLANNED = 5

#: Two with nothing planned or recorded in them, 2026-01-16 to 01-29 and 2026-04-24 to 05-07:
#: one before every day recorded here but the first paycheck's, and one after all but the last's.
_EMPTY = (1, 8)

_FORTY = Decimal("40.00")


class Made(NamedTuple):
    """A plan whose money is recorded, and where that counts.

    Attributes:
        plan: The row or the transfer.
        counts_in: The paycheck, by its place.
    """

    plan: Transaction | Transfer
    counts_in: int


class Owner:
    """The owner's plans and days, as the cases below say them."""

    def __init__(self, seed_user, seed_periods) -> None:
        """Hold the owner and the ten paychecks."""
        self.seed_user = seed_user
        self.checking = seed_user["account"]
        self.periods = seed_periods

    def day(self, place: int, after: int = 0) -> date:
        """The first day of the paycheck at *place*, or the day *after* that many days."""
        return self.periods[place].start_date + timedelta(days=after)

    def bill(self, *, account=None, is_income=False, **said) -> Transaction:
        """A $40.00 bill, or a deposit, planned in the sixth paycheck and unpaid."""
        return one_off_row_of(
            self.periods[_PLANNED], name="Water", amount=_FORTY,
            user_id=self.seed_user["user"].id, account_id=(account or self.checking).id,
            scenario_id=self.seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(
                TxnTypeEnum.INCOME if is_income else TxnTypeEnum.EXPENSE,
            ), **said,
        )

    def transfer(self, to=None, **said) -> Transfer:
        """$40.00 from checking to savings, planned in the sixth paycheck and unpaid."""
        return create_transfer(
            self.seed_user, self.checking, to or savings_of(self.seed_user),
            self.periods[_PLANNED], _FORTY, **said,
        )

    def line(self, amount: Decimal, posted: date, spent: date | None = None, account=None):
        """A bank line of *amount*."""
        return a_bank_line(
            self.seed_user, an_import(self.seed_user, account), amount=amount,
            posted_on=posted, transaction_on=spent,
        )


@pytest.fixture(name="owner")
def _owner(monkeypatch, seed_user, seed_periods):
    """The owner, with ten paychecks that have all ended."""
    freeze_today(monkeypatch, date(2026, 6, 1))
    return Owner(seed_user, seed_periods)


def _a_bill_paid_on_a_day_he_gave(owner):
    """On the third paycheck's first day, three paychecks early."""
    bill = owner.bill()
    paid(bill, on=owner.day(2))
    return Made(bill, 2)


def _a_bill_paid_late(owner):
    """On the seventh paycheck's last day."""
    bill = owner.bill()
    paid(bill, on=owner.day(6, 13))
    return Made(bill, 6)


def _a_bill_paid_in_part(owner):
    """$15.00 of it, in the fourth paycheck."""
    bill = owner.bill()
    paid_in_part(bill, Decimal("15.00"), on=owner.day(3))
    return Made(bill, 3)


def _a_bill_its_bank_line_paid(owner):
    """Spent on the third paycheck's last day, and posted on the fourth's first."""
    bill = owner.bill()
    matched(owner.line(-_FORTY, owner.day(3), owner.day(2, 13)), bill)
    return Made(bill, 2)


def _a_bill_its_line_says_only_posted(owner):
    """So the day the bank took it is all that says when."""
    bill = owner.bill()
    matched(owner.line(-_FORTY, owner.day(3)), bill)
    return Made(bill, 3)


def _a_bill_marked_after_the_bank_took_it(owner):
    """He said the fifth paycheck, and the bank had it in the fourth."""
    bill = owner.bill()
    paid(bill, on=owner.day(4))
    matched(owner.line(-_FORTY, owner.day(3)), bill)
    return Made(bill, 3)


def _a_bill_ticked_in_a_balance(owner):
    """The balance's day, in the seventh paycheck, is all that says when."""
    bill = owner.bill()
    in_balance(an_assertion(owner.seed_user, observed_on=owner.day(6)), bill)
    return Made(bill, 6)


def _a_bill_on_a_card_with_no_day_given(owner):
    """The card counts it from its due day, and that is all that says when."""
    bill = owner.bill(due_date=owner.day(2))
    transaction_service.mark_as_credit(bill, card_account_id=add_card(owner.seed_user).id)
    return Made(bill, 2)


def _a_deposit_that_is_not_pay(owner):
    """No definition of it is a salary's."""
    deposit = owner.bill(is_income=True)
    paid(deposit, on=owner.day(3))
    return Made(deposit, 3)


def _a_purchase(owner):
    """Made on the fifth paycheck's last day."""
    envelope = owner.bill(is_envelope=True)
    bought(envelope, _FORTY, owner.day(4, 13))
    return Made(envelope, 4)


def _a_purchase_the_bank_took_sooner(owner):
    """He said the fifth paycheck, and the bank had it on the fourth's last day."""
    envelope = owner.bill(is_envelope=True)
    groceries = bought(envelope, _FORTY, owner.day(4))
    matched(owner.line(-_FORTY, owner.day(3, 13)), groceries)
    return Made(envelope, 3)


def _a_purchase_from_before_the_first_paycheck(owner):
    """It counts in the first."""
    envelope = owner.bill(is_envelope=True)
    bought(envelope, _FORTY, owner.day(0, -1))
    return Made(envelope, 0)


def _a_purchase_from_after_the_last(owner):
    """It counts in the last."""
    envelope = owner.bill(is_envelope=True)
    bought(envelope, _FORTY, owner.day(9, 14))
    return Made(envelope, 9)


def _a_transfer_sent_on_a_day_he_gave(owner):
    """In the third paycheck, both sides of it."""
    transfer = owner.transfer()
    transferred(transfer, on=owner.day(2))
    return Made(transfer, 2)


def _a_transfer_savings_had_sooner(owner):
    """He said he sent it in the fifth paycheck, then that savings had it in the fourth."""
    transfer = owner.transfer()
    transferred(transfer, on=owner.day(4))
    transfer_service.update_transfer(transfer.id, transfer.user_id, side_days=(
        transfer_service.SideDay(transfer.to_account_id, an_entered_day(owner.day(3))),
    ))
    return Made(transfer, 3)


def _a_transfer_its_bank_line_paid(owner):
    """Checking spent it on the third paycheck's last day, and posted it on the fourth's first."""
    transfer = owner.transfer()
    matched(owner.line(-_FORTY, owner.day(3), owner.day(2, 13)), transfer)
    return Made(transfer, 2)


def _a_transfer_only_savings_shows(owner):
    """Its arrival in the fourth paycheck is all that says when it was sent."""
    transfer = owner.transfer()
    matched(owner.line(_FORTY, owner.day(3), account=transfer.to_account), transfer)
    return Made(transfer, 3)


def _a_transfer_savings_shows_with_two_days(owner):
    """Spent on the seventh paycheck's last day, posted on the eighth's first: there by then."""
    transfer = owner.transfer()
    matched(
        owner.line(_FORTY, owner.day(7), owner.day(6, 13), account=transfer.to_account), transfer,
    )
    return Made(transfer, 7)


def _a_transfer_not_out_of_a_balance(owner):
    """Savings had it in the second paycheck, and he says he sent it in the fifth.

    It was not out of what checking held in the third, so it left then or later, and no day
    recorded for it is in the third.
    """
    transfer = owner.transfer()
    transfer.paying_after_balance_id = an_assertion(
        owner.seed_user, observed_on=owner.day(2),
    ).id
    transferred(transfer, on=owner.day(4))
    matched(owner.line(_FORTY, owner.day(1), account=transfer.to_account), transfer)
    return Made(transfer, 2)


def _a_payment_the_card_took_by_itself(owner):
    """On its due date, the seventh paycheck's first day; the card posted it in the ninth.

    Its plan is put in the sixth here, where the app leaves it in its due date's.
    """
    card = a_visa(owner.seed_user)
    repeating = due_date_transfer(owner.seed_user, card)
    generate_payments(owner.seed_user, repeating)
    payment = payment_due(repeating, owner.day(6))
    payment.pay_period_id = owner.periods[_PLANNED].id
    matched(owner.line(PAYMENT, owner.day(8), account=card), payment)
    return Made(payment, 6)


def _a_transfer_ticked_in_a_balance(owner):
    """Checking's, typed for a day in the seventh paycheck."""
    transfer = owner.transfer()
    in_balance(an_assertion(owner.seed_user, observed_on=owner.day(6)), transfer)
    return Made(transfer, 6)


def _a_card_payment_ticked_on_the_card(owner):
    """Its card's balance was typed a paycheck after it was due, and it was paid when due."""
    card = create_account_of_type(
        owner.seed_user, db.session, "Credit Card", "Visa", anchor_balance=Decimal("0.00"),
        observed_on=owner.day(0),
    )
    transfer = owner.transfer(card, due_date=owner.day(6))
    in_balance(
        an_assertion(owner.seed_user, observed_on=owner.day(7), account=card), transfer,
    )
    return Made(transfer, 6)


_Case = Callable[[Owner], Made]

_OF_A_ROW: tuple[_Case, ...] = (
    _a_bill_paid_on_a_day_he_gave,
    _a_bill_paid_late,
    _a_bill_paid_in_part,
    _a_bill_its_bank_line_paid,
    _a_bill_its_line_says_only_posted,
    _a_bill_marked_after_the_bank_took_it,
    _a_bill_ticked_in_a_balance,
    _a_bill_on_a_card_with_no_day_given,
    _a_deposit_that_is_not_pay,
    _a_purchase,
    _a_purchase_the_bank_took_sooner,
    _a_purchase_from_before_the_first_paycheck,
    _a_purchase_from_after_the_last,
)
_OF_A_TRANSFER: tuple[_Case, ...] = (
    _a_transfer_sent_on_a_day_he_gave,
    _a_transfer_savings_had_sooner,
    _a_transfer_its_bank_line_paid,
    _a_transfer_only_savings_shows,
    _a_transfer_savings_shows_with_two_days,
    _a_transfer_not_out_of_a_balance,
    _a_payment_the_card_took_by_itself,
    _a_transfer_ticked_in_a_balance,
    _a_card_payment_ticked_on_the_card,
)


def _named(case: _Case) -> str:
    """A case's name, as the run prints it."""
    return case.__name__.strip("_").replace("_", " ")


def _counted(owner, plan) -> set[int]:
    """The paychecks *plan*'s recorded money counts in, by their places."""
    db.session.commit()
    db.session.expire_all()
    calendar = calendar_for(owner.seed_user["user"].id)
    places = {period.id: place for place, period in enumerate(owner.periods)}
    items = transfer_sides(plan) if isinstance(plan, Transfer) else (plan,)
    return {
        places[share.counted_in(calendar).period_id]
        for recorded in recorded_for_each(items) for share in recorded
    }


def _found(owner, plan, *places: int) -> list[int]:
    """The plans of *plan*'s table a page of these paychecks finds money could count for."""
    model = type(plan)
    return [
        plan_id for (plan_id,) in db.session.query(model.id).filter(may_count_in(
            model, {owner.periods[place].id for place in places},
            calendar_for(owner.seed_user["user"].id),
        ))
    ]


@pytest.mark.parametrize("case", _OF_A_ROW + _OF_A_TRANSFER, ids=_named)
def test_it_counts_where_it_was_paid_and_a_page_finds_it_there(owner, case):
    """And not in the sixth paycheck, where its plan is."""
    plan, counts_in = case(owner)

    assert _counted(owner, plan) == {counts_in}
    assert _found(owner, plan, counts_in) == [plan.id]


@pytest.mark.parametrize("case", _OF_A_ROW + _OF_A_TRANSFER[:4], ids=_named)
def test_a_page_of_another_paycheck_does_not_load_it(owner, case):
    """Nothing of it is in the second or the ninth, so a page of either need not read it.

    A transfer ticked in a balance is read on every page: what its tick says needs the whole of
    both accounts' balances.
    """
    plan, _counts_in = case(owner)
    db.session.commit()

    assert [_found(owner, plan, place) for place in _EMPTY] == [EMPTY_LIST, EMPTY_LIST]


def test_a_bill_paid_in_two_paychecks_counts_in_both(owner):
    """$15.00 in the third and the other $25.00 in the fifth, each found in its own."""
    bill = owner.bill()
    paid_in_part(bill, Decimal("15.00"), on=owner.day(2))
    paid(bill, on=owner.day(4))

    assert _counted(owner, bill) == {2, 4}
    assert [_found(owner, bill, place) for place in (2, 4)] == [[bill.id], [bill.id]]


def test_a_bill_is_found_where_it_is_planned_too(owner):
    """It was paid in the third paycheck, and the sixth, where it is planned, must ask of it."""
    bill = _a_bill_paid_on_a_day_he_gave(owner).plan
    db.session.commit()

    assert _found(owner, bill, _PLANNED) == [bill.id]


class TestPay:
    """Money coming in for what a salary profile names."""

    @pytest.mark.parametrize("in_use", [True, False], ids=["a salary in use", "one retired"])
    def test_it_counts_in_the_paycheck_it_is_for(self, owner, in_use):
        """Received on the last day of the paycheck before, it stays in its own."""
        profile = day_job_profile(owner.seed_user)
        pay = generate_row_of(profile.template, owner.periods[_PLANNED])
        paid(pay, on=owner.day(_PLANNED, -1))
        profile.is_active = in_use

        assert _counted(owner, pay) == {_PLANNED}
        assert _found(owner, pay, _PLANNED) == [pay.id]

    def test_other_money_that_repeats_counts_where_it_arrives(self, owner):
        """A deposit every paycheck that no salary profile names, with a salary beside it."""
        profile = day_job_profile(owner.seed_user)
        refund = generate_row_of(
            make_income_template(db.session, owner.seed_user, name="Phone refund"),
            owner.periods[_PLANNED],
        )
        pay = generate_row_of(profile.template, owner.periods[_PLANNED])
        for deposit in (refund, pay):
            paid(deposit, on=owner.day(_PLANNED, -1))

        assert _counted(owner, refund) == {_PLANNED - 1}
        assert _counted(owner, pay) == {_PLANNED}

    def test_which_money_is_pay_is_asked_once_for_a_list(self, owner):
        """Two paychecks of pay and a bill, read together; and never for bills alone."""
        profile = day_job_profile(owner.seed_user)
        bill = _a_bill_paid_on_a_day_he_gave(owner).plan
        db.session.commit()
        assert self._times_asked(owner) == 0
        for place in (3, 4):
            paid(generate_row_of(profile.template, owner.periods[place]), on=owner.day(place))
        db.session.commit()

        assert self._times_asked(owner) == 1
        assert _counted(owner, bill) == {2}

    @staticmethod
    def _times_asked(owner) -> int:
        """How many statements read the salary profiles for everything on checking."""
        _answer, statements = capture_sql_statements(
            lambda: recorded_on((owner.checking.id,), owner.seed_user["scenario"].id),
        )
        return sum("salary_profiles" in statement for statement, _values in statements)
