"""A year's refund is marked received, or the tax owed paid (step#7648, task#7778).

What the Taxes tab said of the return is kept beside the payment and goes with it, and the other
of the return's two rows is then worth nothing, whatever the year's figure does next.

``tests/_tax_returns.py``'s filer: 2026's federal return gives $130.06 back, 2027's asks $37.84
more, and :func:`~tests._tax_returns.year_end_stub` moves 2026's to what the stub says was
withheld less $8,120.00.  **Today is held at 2028-04-20**, after both years' days, inside sixty
saved paychecks, so both years' rows are saved and can be paid.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.scenario import Scenario
from app.models.tax_return_estimate import TaxReturnEstimate
from app.models.transaction import Transaction
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.cash_ledger import DefinitionRow, amounts_by_key, is_worked_out
from app.services.recurrence_engine import generate_for_template
from tests._empty import EMPTY_LIST
from tests._events import paid
from tests._popups import bills_popup
from tests._recurring_items import schedule_of
from tests._settle_days import undo_payment
from tests._statement_forms import form_fields
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    FEDERAL_OWED_2027,
    STATE,
    row_of,
    tax_return_item,
    the_four,
    year_end_stub,
    years_of_pay,
)
from tests._test_helpers import add_txn, freeze_today

_TODAY = date(2028, 4, 20)
_REFUND = TxnTypeEnum.INCOME
_OWED = TxnTypeEnum.EXPENSE
_NOTHING = Decimal("0.00")


@pytest.fixture(name="job")
def _job(monkeypatch, seed_user):
    """The filer's job, today held first."""
    freeze_today(monkeypatch, _TODAY)
    return years_of_pay(seed_user, saved=60)


@pytest.fixture(name="items")
def _items(job, seed_user):
    """The four items, of the filer with the job."""
    assert job.is_active
    return the_four(seed_user)


def _kept():
    """What each payment kept, as ``[(the plan's name, the return's figure)]``."""
    db.session.expire_all()
    return sorted(
        (one.share.transaction.name, one.refund)
        for one in db.session.query(TaxReturnEstimate)
    )


def _receive(row, amount=None):
    """Mark *row* paid today, committed: at *amount*, or at what it is planned at."""
    paid(row, amount=None if amount is None else Decimal(amount))
    db.session.commit()


def _say_what_came(client, row, amount):
    """Save the paid *row*'s popup with *amount* typed in its amount received."""
    door = f"/transactions/{row.id}"
    sent = {
        **dict(form_fields(bills_popup(client, row), door, attribute="hx-patch")),
        "settled_amount": amount,
    }
    assert client.patch(door, data=sent).status_code == 200


def _worth(row):
    """``(what row is worth, whether that is known)`` on a fresh read pass."""
    db.session.expire_all()
    ctx = BalanceContext.build(row.user_id)
    return (
        amounts_by_key([row], ctx.amounts())[row.id],
        is_worked_out(DefinitionRow.of_record(row), ctx.amounts),
    )


class TestTheEstimateIsKept:
    """The tax figure of that day, beside the payment, for as long as there is one."""

    def test_a_refund_keeps_what_the_tab_said(self, items):
        """$120.00 came of $130.06, and later stubs do not touch what was said."""
        _receive(row_of(items[FEDERAL, _REFUND]), "120.00")

        assert _kept() == [("Federal refund", FEDERAL_2026)]

    def test_one_press_is_one_change_of_the_row(self, items):
        """Working the year out saves nothing half done: a second would make an open tab stale."""
        row = row_of(items[FEDERAL, _REFUND])
        before = row.version_id
        _receive(row)

        assert row.version_id == before + 1

    def test_a_later_correction_of_the_year_leaves_it(self, items, job):
        """The stub makes the year $880.00; the payment still says $130.06."""
        row = row_of(items[FEDERAL, _REFUND])
        _receive(row)
        year_end_stub(job, "9000.00")

        assert _worth(row) == (Decimal("880.00"), True)
        assert _kept() == [("Federal refund", FEDERAL_2026)]

    def test_tax_paid_keeps_the_same_figure_below_zero(self, items):
        """2027's return asks $37.84, and $40.00 went."""
        _receive(row_of(items[FEDERAL, _OWED], 2028), "40.00")

        assert _kept() == [("Federal tax owed", -FEDERAL_OWED_2027)]

    def test_the_other_way_round_than_expected_it_is_still_the_returns(self, items):
        """$20.00 paid where $130.06 was to come back: a miss of $150.06, which both say."""
        _receive(row_of(items[FEDERAL, _OWED]), "20.00")

        assert _kept() == [("Federal tax owed", FEDERAL_2026)]

    def test_a_figure_typed_on_the_row_first_is_not_what_is_kept(self, items):
        """He typed the filed return's $125.00 over it, and the estimate was $130.06."""
        row = row_of(items[FEDERAL, _REFUND])
        state_own_amount(row, Decimal("125.00"))
        db.session.commit()
        _receive(row)

        assert _kept() == [("Federal refund", FEDERAL_2026)]

    def test_an_undo_takes_it_and_the_next_time_keeps_the_new_one(self, items, job):
        """Gone with the payment; received again after the stub, the year says $880.00."""
        row = row_of(items[FEDERAL, _REFUND])
        _receive(row)
        undo_payment(row)
        assert _kept() == EMPTY_LIST

        year_end_stub(job, "9000.00")
        _receive(row)

        assert _kept() == [("Federal refund", Decimal("880.00"))]

    def test_correcting_the_amount_leaves_it(self, items, job, auth_client):
        """The popup's Actual box moves what came, $130.06 to $118.00, after the stub."""
        row = row_of(items[FEDERAL, _REFUND])
        _receive(row)
        year_end_stub(job, "9000.00")

        _say_what_came(auth_client, row, "118.00")

        (payment,) = row.payments
        assert payment.moved == Decimal("118.00")
        assert _kept() == [("Federal refund", FEDERAL_2026)]

    def test_closed_at_nothing_keeps_none_and_given_its_figure_keeps_one(
        self, items, auth_client,
    ):
        """No money moved at $0.00; the real $129.00 is the first payment there is."""
        row = row_of(items[FEDERAL, _REFUND])
        _receive(row, "0.00")
        assert _kept() == EMPTY_LIST

        _say_what_came(auth_client, row, "129.00")

        assert _kept() == [("Federal refund", FEDERAL_2026)]

    def test_a_year_not_worked_out_keeps_none(self, items, job):
        """The job off, nobody knows what it would have been; what came is recorded."""
        row = row_of(items[FEDERAL, _REFUND])
        job.is_active = False
        db.session.commit()
        _receive(row, "129.00")

        (payment,) = row.payments
        assert payment.moved == Decimal("129.00")
        assert _kept() == EMPTY_LIST

    def test_no_other_payment_keeps_one(self, items, seed_user, monkeypatch):
        """A bill's is a payment and nothing more, and no tax year is worked out for it."""
        assert items
        period = db.session.query(PayPeriod).filter_by(start_date=date(2028, 4, 7)).one()
        bill = add_txn(db.session, seed_user, period, "Water", "40.00")
        db.session.commit()

        def _never_asked(*_args):
            raise AssertionError("a bill's payment asked for a tax year")

        monkeypatch.setattr("app.services.tax_refund.TaxYears.refund_of", _never_asked)
        _receive(bill)

        assert len(bill.payments) == 1
        assert _kept() == EMPTY_LIST


class TestTheOtherHalfIsDone:
    """A return is settled once: with one of its rows paid, the other is worth nothing."""

    def test_nothing_is_owed_once_the_refund_came(self, items, job):
        """$8,100.00 withheld makes 2026 $20.00 owed: before it came he owes it, after not."""
        refund, owed = (row_of(items[FEDERAL, half]) for half in (_REFUND, _OWED))
        year_end_stub(job, "8100.00")
        assert (_worth(refund), _worth(owed)) == (
            (_NOTHING, True), (Decimal("20.00"), True),
        )

        _receive(refund, "130.06")

        assert _worth(owed) == (_NOTHING, True)

    def test_and_no_refund_is_to_come_once_the_tax_was_paid(self, items):
        """$20.00 paid for 2026, whose figure still says $130.06 back."""
        _receive(row_of(items[FEDERAL, _OWED]), "20.00")

        assert _worth(row_of(items[FEDERAL, _REFUND])) == (_NOTHING, True)

    def test_undone_the_other_is_back(self, items, job):
        """The $20.00 is owed again."""
        refund, owed = (row_of(items[FEDERAL, half]) for half in (_REFUND, _OWED))
        year_end_stub(job, "8100.00")
        _receive(refund, "130.06")
        undo_payment(refund)

        assert _worth(owed) == (Decimal("20.00"), True)

    def test_it_is_that_return_and_that_year_alone(self, items):
        """2026's federal refund came: the state's two rows and 2027's federal are untouched."""
        before = {
            (kind, half, year): _worth(row_of(items[kind, half], year))
            for kind in (FEDERAL, STATE) for half in (_REFUND, _OWED) for year in (2027, 2028)
        }
        assert before[FEDERAL, _OWED, 2028] == (FEDERAL_OWED_2027, True)

        _receive(row_of(items[FEDERAL, _REFUND]))

        assert {
            (kind, half, year): _worth(row_of(items[kind, half], year))
            for kind, half, year in before
        } == before

    def test_the_empty_one_marked_paid_leaves_the_refund(self, items):
        """A press of the tick on the blank row records nothing, so $130.06 is still to come."""
        _receive(row_of(items[FEDERAL, _OWED]))

        assert _worth(row_of(items[FEDERAL, _REFUND])) == (FEDERAL_2026, True)

    def test_a_figure_typed_on_the_other_stays_his(self, items):
        """He says $15.00 is owed too, so it is."""
        owed = row_of(items[FEDERAL, _OWED])
        state_own_amount(owed, Decimal("15.00"))
        db.session.commit()
        _receive(row_of(items[FEDERAL, _REFUND]))

        assert _worth(owed)[0] == Decimal("15.00")

    def test_it_is_known_even_where_the_year_no_longer_is(self, items, job):
        """The job off, 2026's tax owed is $0.00 because its refund came; the state's is not."""
        _receive(row_of(items[FEDERAL, _REFUND]))
        job.is_active = False
        db.session.commit()

        assert _worth(row_of(items[FEDERAL, _OWED])) == (_NOTHING, True)
        assert _worth(row_of(items[STATE, _OWED])) == (_NOTHING, False)

    def test_an_archived_items_refund_counts(self, items, job, auth_client):
        """He stopped counting the refund after it came: the tax owed is still done."""
        refund = items[FEDERAL, _REFUND]
        _receive(row_of(refund))
        assert auth_client.post(f"/templates/{refund.id}/archive").status_code == 302
        assert not refund.is_active
        year_end_stub(job, "8100.00")

        assert _worth(row_of(items[FEDERAL, _OWED])) == (_NOTHING, True)

    def test_another_owners_does_not(self, items, seed_user, second_user):
        """Their own refund came, and this owner's is still to come."""
        assert items
        theirs = years_of_pay(second_user, saved=60)
        assert theirs.user_id != seed_user["user"].id
        _receive(row_of(tax_return_item(second_user, FEDERAL, date(2027, 4, 15), _OWED)), "20.00")

        assert _worth(row_of(items[FEDERAL, _REFUND])) == (FEDERAL_2026, True)

    def test_another_scenarios_does_not(self, items, seed_user):
        """The same item's row paid in a second plan of theirs: in this one it is to come."""
        refund, owed = (row_of(items[FEDERAL, half]) for half in (_REFUND, _OWED))
        what_if = Scenario(user_id=seed_user["user"].id, name="What if", is_baseline=False)
        db.session.add(what_if)
        db.session.flush()
        generate_for_template(owed.template, schedule_of(owed.user_id), what_if.id)
        _receive(
            db.session.query(Transaction)
            .filter_by(
                template_id=owed.template_id, scenario_id=what_if.id, occurs_on=owed.occurs_on,
            )
            .one(),
            "20.00",
        )

        assert _worth(refund) == (FEDERAL_2026, True)


def test_what_came_counts_in_checking_and_the_rest_of_the_year_does_not(items, seed_user, job):
    """$120.00 came for 2026, whose stub now says $20.00 was owed, still unpaid until then.

    Asked of the day after today, where what is late counts.
    """
    year_end_stub(job, "8100.00")
    checking, day = seed_user["account"], date(2028, 4, 21)
    before = cash_balance_at(checking, BalanceContext.build(seed_user["user"].id), day)

    _receive(row_of(items[FEDERAL, _REFUND]), "120.00")

    # $120.00 in, and the $20.00 late tax bill no longer counted out.
    after = cash_balance_at(checking, BalanceContext.build(seed_user["user"].id), day)
    assert after - before == Decimal("140.00")
