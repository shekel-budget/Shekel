"""What each tax return of a year still has to come, or what came of it (step#7648).

``tests/_tax_returns.py`` works out the filer's figures by hand: 2026's federal return gives
$130.06 back and 2027's asks $37.84 more, North Carolina's gives $611.85 and $522.75 back, and
:func:`~tests._tax_returns.year_end_stub` moves 2026's federal one to what the stub says was
withheld less $8,120.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import TxnTypeEnum
from app.extensions import db
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext, TaxReturnMoney
from app.services.tax_return_outlook import (
    PlannedOnReturn,
    last_year_in_plan,
    recorded_on,
    tax_return_outlooks,
)
from tests._empty import EMPTY_LIST
from tests._events import paid, paid_in_part, payment_of, shown
from tests._recurring_items import every_row_of, monthly_bill
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_2026,
    FEDERAL_OWED_2027,
    STATE,
    STATE_2026,
    STATE_2027,
    record,
    row_of,
    tax_return_item,
    the_four,
    year_end_stub,
    years_of_pay,
)
from tests._test_helpers import freeze_today

_REFUND = TxnTypeEnum.INCOME
_OWED = TxnTypeEnum.EXPENSE
_NOTHING = Decimal("0.00")

#: Late in 2026: nothing of the year has come, and forty saved paychecks end on 2027-07-15.
_BEFORE = date(2026, 11, 20)

#: After both returns' days in 2027, inside the same saved paychecks.
_AFTER = date(2027, 4, 20)


@pytest.fixture(name="today", params=[_BEFORE])
def _today(monkeypatch, request):
    """The day the test is on."""
    freeze_today(monkeypatch, request.param)
    return request.param


@pytest.fixture(name="job")
def _job(today, seed_user):
    """The filer's job, with forty paychecks saved, today held first."""
    assert today
    return years_of_pay(seed_user, saved=40)


@pytest.fixture(name="items")
def _items(job, seed_user):
    """The four items, of the filer with the job."""
    assert job.is_active
    return the_four(seed_user)


def _pass_of(owner):
    """A read pass of its own, over what is committed."""
    db.session.expire_all()
    return BalanceContext.build(owner["user"].id)


def _outlooks(owner, year=2026):
    """``{the return: its outlook}`` for *year*."""
    return {one.kind: one for one in tax_return_outlooks(_pass_of(owner), year)}


def _planned(items, which, day, amount, is_worked_out=True):
    """What the plan holds by the item *which*, its return and its half, as the outlook says."""
    return PlannedOnReturn(
        item_id=items[which].id, is_income=which[1] is _REFUND,
        money=TaxReturnMoney(day, amount, is_worked_out),
    )


class TestStillToCome:
    """The figure, and the half of the pair the plan holds it in."""

    def test_the_federal_one_leads(self, items, seed_user):
        """The tab draws them in this order."""
        assert items
        assert [
            one.kind for one in tax_return_outlooks(_pass_of(seed_user), 2026)
        ] == [FEDERAL, STATE]

    def test_a_years_two_refunds_are_in_their_saved_rows(self, items, seed_user):
        """2026's, both due in March 2027, inside the saved paychecks."""
        federal, state = _outlooks(seed_user).values()

        day = date(2027, 3, 15)
        assert (federal.estimate, state.estimate) == (FEDERAL_2026, STATE_2026)
        assert federal.planned == _planned(items, (FEDERAL, _REFUND), day, FEDERAL_2026)
        assert state.planned == _planned(items, (STATE, _REFUND), day, STATE_2026)
        assert (federal.recorded, state.recorded) == (None, None)

    def test_a_year_owed_is_in_the_bill_past_the_saved_paychecks(self, items, seed_user):
        """2027's federal, $37.84 owed on April 15, 2028; its state one comes back in March."""
        federal, state = _outlooks(seed_user, 2027).values()

        assert (federal.estimate, state.estimate) == (-FEDERAL_OWED_2027, STATE_2027)
        assert federal.planned == _planned(
            items, (FEDERAL, _OWED), date(2028, 4, 15), FEDERAL_OWED_2027,
        )
        assert state.planned == _planned(
            items, (STATE, _REFUND), date(2028, 3, 15), STATE_2027,
        )

    @pytest.mark.usefixtures("job")
    def test_a_return_the_plan_does_not_count_is_its_figure_alone(self, seed_user):
        """The estimate stands whether or not he said yes."""
        federal = _outlooks(seed_user)[FEDERAL]

        assert federal.estimate == FEDERAL_2026
        assert (federal.planned, federal.recorded) == (None, None)

    @pytest.mark.usefixtures("job")
    def test_a_year_owed_whose_bill_is_not_in_the_plan_is_left_out(self, seed_user):
        """The refund's row for 2027 is worth $0.00, which is not what the $37.84 is in."""
        tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))

        federal, state = _outlooks(seed_user, 2027).values()
        assert (federal.planned, federal.is_left_out) == (None, True)
        assert not state.is_left_out

    def test_only_tax_that_is_owed_can_be_left_out(self, items, seed_user, auth_client):
        """2026 comes back, and its archived bill holds nothing; 2027's holds the $37.84.

        Nor is either left out while the bill is there, or once no refund is counted.
        """
        def _left_out():
            return [_outlooks(seed_user, year)[FEDERAL].is_left_out for year in (2026, 2027)]

        assert _left_out() == [False, False]
        auth_client.post(f"/templates/{items[FEDERAL, _OWED].id}/archive")
        assert _left_out() == [False, True]
        auth_client.post(f"/templates/{items[FEDERAL, _REFUND].id}/archive")
        assert _left_out() == [False, False]

    def test_a_figure_typed_over_is_what_the_plan_holds(self, items, seed_user):
        """The estimate stays Shekel's own."""
        state_own_amount(row_of(items[FEDERAL, _REFUND]), Decimal("95.00"))
        db.session.commit()

        federal = _outlooks(seed_user)[FEDERAL]
        assert federal.estimate == FEDERAL_2026
        assert federal.planned.money.amount == Decimal("95.00")

    def test_a_year_not_worked_out_is_its_refund_at_nothing(self, items, seed_user, job):
        """The job off: no figure, and a row the plan counts at $0.00 and says so."""
        job.is_active = False
        db.session.commit()

        federal = _outlooks(seed_user)[FEDERAL]
        assert federal.estimate is None
        assert federal.planned == _planned(
            items, (FEDERAL, _REFUND), date(2027, 3, 15), _NOTHING, is_worked_out=False,
        )

    def test_a_bill_typed_for_a_year_not_worked_out_is_the_one_shown(
        self, items, seed_user, job,
    ):
        """He says $40.00 is owed, and that is a figure where the refund's row has none."""
        state_own_amount(row_of(items[FEDERAL, _OWED]), Decimal("40.00"))
        job.is_active = False
        db.session.commit()

        assert _outlooks(seed_user)[FEDERAL].planned == _planned(
            items, (FEDERAL, _OWED), date(2027, 4, 15), Decimal("40.00"),
        )


@pytest.mark.parametrize("today", [_AFTER], indirect=True)
class TestWhatCame:
    """Once money is recorded for a return, that is its story, and the estimate kept that day."""

    @pytest.mark.parametrize("withheld, came, says", [
        pytest.param(None, (_REFUND, "125.00"), ("130.06", "125.00", "5.06"), id="less came"),
        pytest.param(None, (_REFUND, "140.00"), ("130.06", "140.00", "-9.94"), id="more came"),
        pytest.param(None, (_REFUND, "130.06"), ("130.06", "130.06", "0.00"), id="exactly right"),
        pytest.param("8100.00", (_OWED, "50.00"), ("-20.00", "-50.00", "-30.00"), id="more owed"),
        pytest.param("8100.00", (_OWED, "15.00"), ("-20.00", "-15.00", "5.00"), id="less owed"),
        # $20.00 owed expected and $5.00 came: $25.00 too little was expected to come.
        pytest.param("8100.00", (_REFUND, "5.00"), ("-20.00", "5.00", "-25.00"), id="refund came"),
        # $130.06 expected and $5.00 paid: $135.06 too much.
        pytest.param(None, (_OWED, "5.00"), ("130.06", "-5.00", "135.06"), id="tax was paid"),
    ])
    def test_how_far_off_the_estimate_was(self, seed_user, job, withheld, came, says):
        """What was expected, what came, and the miss: above zero, an estimate too high.

        Too high of a refund, or of a tax bill.
        """
        half, amount = came
        item = the_four(seed_user)[FEDERAL, half]
        if withheld is not None:
            year_end_stub(job, withheld)
        record(row_of(item), amount, date(2027, 4, 16))

        federal = _outlooks(seed_user)[FEDERAL]
        recorded = federal.recorded
        assert federal.planned is None
        assert (recorded.estimated, recorded.came_to, recorded.off_by) == tuple(
            Decimal(figure) for figure in says
        )
        assert [
            (one.happened.day, one.amount) for one in recorded.payments
        ] == [(date(2027, 4, 16), recorded.came_to)]

    def test_a_year_that_is_done_leaves_nothing_out(self, job, seed_user):
        """The refund came, and the stub since makes the year $20.00 owed, with no bill there."""
        refund = tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))
        record(row_of(refund), "125.00", date(2027, 3, 17))
        year_end_stub(job, "8100.00")

        federal = _outlooks(seed_user)[FEDERAL]
        assert (federal.estimate, federal.is_left_out) == (Decimal("-20.00"), False)

    def test_a_correction_of_the_year_later_leaves_its_miss(self, items, seed_user, job):
        """The stub makes the year $880.00, and the miss is still $5.06."""
        record(row_of(items[FEDERAL, _REFUND]), "125.00", date(2027, 3, 17))
        year_end_stub(job, "9000.00")

        federal = _outlooks(seed_user)[FEDERAL]
        assert federal.estimate == Decimal("880.00")
        assert federal.recorded.off_by == Decimal("5.06")

    def test_two_records_of_one_return_are_what_it_came_to(self, items, seed_user, job):
        """$125.00 on March 17 and $20.00 paid back on April 10, whichever was entered first.

        The estimate is the one kept with the soonest: the stub entered between the two says
        $880.00, and it was the year's figure when March's was recorded.
        """
        record(row_of(items[FEDERAL, _OWED]), "20.00", date(2027, 4, 10))
        year_end_stub(job, "9000.00")
        record(row_of(items[FEDERAL, _REFUND]), "125.00", date(2027, 3, 17))

        recorded = _outlooks(seed_user)[FEDERAL].recorded
        assert [(one.happened.day, one.amount) for one in recorded.payments] == [
            (date(2027, 3, 17), Decimal("125.00")), (date(2027, 4, 10), Decimal("-20.00")),
        ]
        assert recorded.came_to == Decimal("105.00")
        assert recorded.estimated == Decimal("880.00")

    def test_two_records_are_in_the_order_they_were_paid(self, items, seed_user):
        """$125.00 that came April 9 and $20.00 paid April 10, though their bank has the $20.00
        first: on the 13th, and the refund on the 14th."""
        for half, amount, moves, paid_on, posted_on in (
            (_OWED, "20.00", "-20.00", 10, 13), (_REFUND, "125.00", "125.00", 9, 14),
        ):
            row = row_of(items[FEDERAL, half])
            record(row, amount, date(2027, 4, paid_on))
            shown(payment_of(row), Decimal(moves), date(2027, 4, posted_on))
        db.session.commit()

        assert [
            (one.happened.day, one.amount)
            for one in _outlooks(seed_user)[FEDERAL].recorded.payments
        ] == [(date(2027, 4, 9), Decimal("125.00")), (date(2027, 4, 10), Decimal("-20.00"))]

    def test_a_refund_in_two_parts_is_what_both_came_to(self, items, seed_user, job):
        """$100.00 on March 17 and $20.00 on March 24, then marked received with no more to come.

        Expected, by the first of the two: $130.06, so $10.06 too much.  The stub entered
        between them says $880.00, and that is kept with the second.
        """
        refund = row_of(items[FEDERAL, _REFUND])
        paid_in_part(refund, Decimal("100.00"), on=date(2027, 3, 17))
        db.session.commit()
        still_open = _outlooks(seed_user)[FEDERAL]
        year_end_stub(job, "9000.00")
        paid_in_part(refund, Decimal("20.00"), on=date(2027, 3, 24))
        paid(refund, amount=_NOTHING)
        db.session.commit()

        assert (still_open.recorded, still_open.planned is None) == (None, False)
        federal = _outlooks(seed_user)[FEDERAL]
        assert federal.planned is None
        assert [(one.happened.day, one.amount) for one in federal.recorded.payments] == [
            (date(2027, 3, 17), Decimal("100.00")), (date(2027, 3, 24), Decimal("20.00")),
        ]
        assert (federal.recorded.estimated, federal.recorded.came_to, federal.recorded.off_by) == (
            FEDERAL_2026, Decimal("120.00"), Decimal("10.06"),
        )

    def test_with_no_estimate_that_day_there_is_no_miss(self, items, seed_user, job):
        """The job off when it came, and on again since."""
        job.is_active = False
        db.session.commit()
        record(row_of(items[FEDERAL, _REFUND]), "125.00", date(2027, 3, 17))
        job.is_active = True
        db.session.commit()

        recorded = _outlooks(seed_user)[FEDERAL].recorded
        assert recorded.came_to == Decimal("125.00")
        assert (recorded.estimated, recorded.off_by) == (None, None)

    def test_it_is_that_return_and_that_year_alone(self, items, seed_user):
        """2026's federal came; the state's stands in the plan, and so does 2027's bill."""
        record(row_of(items[FEDERAL, _REFUND]), "125.00", date(2027, 3, 17))

        assert _outlooks(seed_user)[STATE].planned == _planned(
            items, (STATE, _REFUND), date(2027, 3, 15), STATE_2026,
        )
        assert _outlooks(seed_user, 2027)[FEDERAL].recorded is None

    def test_an_archived_items_refund_is_still_told(self, items, seed_user, auth_client):
        """He stopped counting refunds after it came."""
        refund = items[FEDERAL, _REFUND]
        record(row_of(refund), "125.00", date(2027, 3, 17))
        assert auth_client.post(f"/templates/{refund.id}/archive").status_code == 302

        assert _outlooks(seed_user)[FEDERAL].recorded.came_to == Decimal("125.00")

    def test_nothing_recorded_is_no_story(self, items, seed_user):
        """Late is not received."""
        assert items
        assert recorded_on(FEDERAL, _pass_of(seed_user), 2026) is None

    def test_another_owners_is_not_this_ones(self, items, seed_user, second_user):
        """Theirs came, on the same day of the same year."""
        assert items
        years_of_pay(second_user, saved=40)
        theirs = tax_return_item(second_user, FEDERAL, date(2027, 3, 15))
        record(row_of(theirs), "125.00", date(2027, 3, 17))

        assert recorded_on(FEDERAL, _pass_of(second_user), 2026).came_to == Decimal("125.00")
        assert recorded_on(FEDERAL, _pass_of(seed_user), 2026) is None


class TestTheLastYearInThePlan:
    """The years the tab's list goes on to."""

    def test_none_with_no_refund_counted(self, job, seed_user):
        """A bill due every month to July 2027 is no tax year's."""
        assert job
        bill = monthly_bill(seed_user, seed_user["account"], date(2027, 1, 10))
        assert every_row_of(bill)

        assert last_year_in_plan(_pass_of(seed_user)) is None

    def test_the_last_one_with_a_row_saved(self, items, seed_user):
        """Forty paychecks end in July 2027: 2026's are saved and 2027's are not."""
        assert items
        assert last_year_in_plan(_pass_of(seed_user)) == 2026

    @pytest.mark.parametrize("today", [_BEFORE], indirect=True)
    def test_as_far_as_the_paychecks_are_saved(self, today, seed_user):
        """Sixty end in April 2028, past 2027's two days."""
        assert today
        years_of_pay(seed_user, saved=60)
        the_four(seed_user)

        assert last_year_in_plan(_pass_of(seed_user)) == 2027

    @pytest.mark.parametrize("today", [_AFTER], indirect=True)
    def test_one_that_came_is_not_to_come(self, job, seed_user):
        """The one row there was is received."""
        assert job
        refund = tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))
        assert last_year_in_plan(_pass_of(seed_user)) == 2026

        record(row_of(refund), "125.00", date(2027, 3, 17))

        assert last_year_in_plan(_pass_of(seed_user)) is None


@pytest.mark.usefixtures("today")
def test_with_no_job_there_is_nothing_to_tell(seed_user):
    """No year is worked out and nothing is counted."""
    assert [
        one.kind for one in tax_return_outlooks(_pass_of(seed_user), 2026)
        if (one.estimate, one.planned, one.recorded) != (None, None, None)
    ] == EMPTY_LIST
