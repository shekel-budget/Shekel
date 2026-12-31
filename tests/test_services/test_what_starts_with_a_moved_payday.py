"""
Shekel Budget App -- what starts with a paycheck goes with it to another day

Step#7747, its task#7793.  A new price, a change of an item's account, a change of pay and a pay
stub are each stored as a day.  Paydays are every second Friday from Jan 2 to May 8, and what
each case states starts with Jan 30's paycheck: put on another day by its owner on Feb 2, or by
a rebuild on Jan 20, the paycheck has what it had, and no other paycheck gains or loses it.

Every amount is worked by hand.  An item is $100.00 a time, and $120.00 from Jan 30 on.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from functools import partial

import pytest

from app.enums import (
    BusinessDayShiftEnum,
    PeriodPlacementEnum,
    RecurrenceUnitEnum,
    WithholdingKindEnum,
)
from app.exceptions import ValidationError
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.salary_pay_entry import SalaryPayEntry
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import pay_list_service, pay_period_admin, recurrence_engine
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import (
    NO_GOALS,
    accounts_of,
    accounts_on,
    moved,
    write_accounts,
)
from app.services.definition_goals import goals_of
from app.services.goal_splits import SideGoals
from app.services.pay_calendar import PayCalendar, calendar_for
from app.services.pay_rhythm import Era, Rhythm, SemiMonthly
from app.services.payday_move import PaydayMove
from app.services.recurrence import read_prices_from, reauthor_rule, recurrence_spec
from app.services.starts_on_new_paydays import starts_moved
from app.services.template_amount_service import open_next_series, series_image
from app.utils.by_day import ByDay
from tests._cadences import EVERY_PERIOD
from tests._card_payments import generated_on_a_fresh_pass
from tests._card_terms import a_visa
from tests._events import paid, transferred
from tests._goal_splits import a_named_goal, a_split
from tests._moved_paydays import put_payday_on
from tests._recurring_items import (
    empty_savings,
    fund_from,
    monthly_item,
    price_read_at,
    recurring_item,
    row_answering,
)
from tests._salary_profiles import job_and_its_paycheck
from tests._test_helpers import (
    add_test_pay_stub,
    add_txn,
    bare_expense_template,
    freeze_today,
    make_cadence_rule,
    rhythm_of,
    state_template_price,
)
from tests._typed_balances import true_up_card

#: A day of 2026, by its month.
_jan, _feb = (partial(date, 2026, month) for month in (1, 2))

#: The four taxes of a stub of $4,000.00, $866.00 together.
_TAXES = {
    WithholdingKindEnum.FEDERAL_INCOME: "400.00",
    WithholdingKindEnum.STATE_INCOME: "160.00",
    WithholdingKindEnum.SOCIAL_SECURITY: "248.00",
    WithholdingKindEnum.MEDICARE: "58.00",
}

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="on_feb_2", autouse=True)
def _on_feb_2(monkeypatch):
    """Today is Feb 2, inside Jan 30's paycheck."""
    freeze_today(monkeypatch, _feb(2))


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which kind of item the case is over."""
    return request.param


@pytest.fixture(name="put")
def _put(seed_user):
    """Put a paycheck on another day, as its owner does."""
    return partial(put_payday_on, seed_user["user"].id)


def _rebuilt_from(seed_user, start):
    """Build the schedule again from *start*, by the write alone."""
    pay_period_admin.regenerate_pay_periods(
        seed_user["user"].id, new_start_date=start, num_periods=6,
        rhythm=rhythm_of(14, BusinessDayShiftEnum.NONE),
    )
    db.session.commit()
    db.session.expire_all()


def _dearer(item, amount="120.00", *, since=_jan(30)):
    """State *amount* for *item* from *since* on, commit, and return the item."""
    state_template_price(item, Decimal(amount), effective_on=since)
    db.session.commit()
    return item


def _by_paycheck(seed_user, kind):
    """A $100.00 *kind* every paycheck from Jan 2, $120.00 from Jan 30 on."""
    return _dearer(recurring_item(seed_user, kind, EVERY_PERIOD, _jan(2), "100.00"))


def _changes(item, series_number=None):
    """``[(the day, the amount)]`` of each change of *item*'s price, read back."""
    db.session.expire_all()
    return [
        (day, str(amount)) for day, amount in series_image(item, series_number)
        if day is not None
    ]


def _typed_at(item):
    """Each of *item*'s prices with when it was typed."""
    return {(version.amount, version.created_at) for version in item.amount_versions}


def _planned(item, *days):
    """What each of *item*'s rows answering *days* is planned at."""
    return [str(price_read_at(row_answering(item, day), _feb(2))) for day in days]


def _monthly_from_feb_10(item):
    """Have *item* repeat monthly on the 10th from Feb 10, its fourth, on; and commit."""
    rule = item.recurrence_rule
    reauthor_rule(rule, replace(
        recurrence_spec(rule), unit=RecurrenceUnitEnum.MONTH, starts_on=_feb(10),
        starts_at_place=4,
    ), calendar_for(item.user_id))
    db.session.commit()


def _on_another_account(seed_user, item, since=_jan(30)):
    """Put *item* on another account from *since* on, its rows written again."""
    other = empty_savings(seed_user, name="Credit union").id
    stood = accounts_of(item)
    side = "account_id" if stood.newest.account_id else "to_account_id"
    write_accounts(
        item, moved(stood, stood.newest._replace(**{side: other}), since),
        goals_of(item) if isinstance(item, TransferTemplate) else NO_GOALS,
    )
    db.session.commit()
    fund_from(item, PeriodPlacementEnum.CONTAINING_DATE)
    return stood.newest, stood.newest._replace(**{side: other})


class TestANewPrice:
    """The paycheck it starts with plans it, and the one before does not."""

    @pytest.mark.parametrize("now", [_jan(29), _jan(31)])
    def test_it_goes_with_the_paycheck_and_back(self, seed_user, put, kind, now):
        """$100.00 on Jan 16 and $120.00 from Jan 30's on, whatever day that one is."""
        item = _by_paycheck(seed_user, kind)
        typed = _typed_at(item)

        put(_jan(30), now)
        assert _changes(item) == [(now, "120.00")]
        assert _planned(item, _jan(16), now, _feb(13)) == ["100.00", "120.00", "120.00"]
        assert _typed_at(item) == typed

        put(now, _jan(30))
        assert _changes(item) == [(_jan(30), "120.00")]

    def test_it_goes_with_one_already_paid(self, seed_user, put, kind):
        """Paid on Jan 30, the paycheck that came on Jan 29 still starts the $120.00."""
        item = _by_paycheck(seed_user, kind)
        row = row_answering(item, _jan(30))
        (transferred if isinstance(row, Transfer) else paid)(row, on=_jan(30))
        db.session.commit()

        put(_jan(30), _jan(29))

        assert _changes(item) == [(_jan(29), "120.00")]
        assert _planned(item, _feb(13)) == ["120.00"]

    @pytest.mark.parametrize("now", [_jan(29), _jan(31)])
    def test_of_one_that_waits_for_the_next_payday(self, seed_user, put, kind, now):
        """Monthly on the 29th, paid by the first payday from it: due on that payday."""
        item = monthly_item(seed_user, kind, _jan(29))
        fund_from(item, PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER)
        _dearer(item)

        put(_jan(30), now)

        assert _changes(item) == [(now, "120.00")]
        assert row_answering(item, _jan(29)).due_date == now
        assert _planned(item, _jan(29)) == ["120.00"]

    @pytest.mark.parametrize("due, costs", [(_jan(29), "100.00"), (_jan(30), "120.00")])
    def test_of_one_on_a_day_of_its_own_stands(self, seed_user, put, kind, due, costs):
        """Its bill is due the same day still, so it costs what it did."""
        item = _dearer(monthly_item(seed_user, kind, due))

        put(_jan(30), _jan(29))

        assert _changes(item) == [(_jan(30), "120.00")]
        assert _planned(item, due) == [costs]

    def test_each_schedules_goes_by_its_own(self, seed_user, put, kind):
        """By paycheck through Jan 30's, then monthly on the 10th, its prices a copy."""
        item = _by_paycheck(seed_user, kind)
        number = open_next_series(item)
        _monthly_from_feb_10(item)
        read_prices_from(item.recurrence_rule, number)
        db.session.commit()

        put(_jan(30), _jan(29))

        assert _changes(item, 1) == [(_jan(29), "120.00")]
        assert _changes(item, number) == [(_jan(30), "120.00")]

    @pytest.mark.parametrize("now, costs", [(_jan(28), "100.00"), (_jan(29), "120.00")])
    def test_one_typed_between_two_paydays_is_from_that_day(self, seed_user, put, now, costs):
        """$120.00 from Jan 29: due Jan 28 it is $100.00 still, and Feb 13's is the first."""
        item = _dearer(
            recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "100.00"), since=_jan(29),
        )

        put(_jan(30), now)

        assert _changes(item) == [(_jan(29), "120.00")]
        assert _planned(item, now, _feb(13)) == [costs, "120.00"]

    @pytest.mark.parametrize("last, changes", [
        ("120.00", [(_jan(29), "120.00")]),
        # Back to what it cost before both, which is no change.
        ("100.00", []),
    ])
    def test_the_later_of_two_on_one_day_is_kept(self, seed_user, put, last, changes):
        """$110.00 from Jan 29, then *last* from Jan 30: what was last said of Jan 30's."""
        item = _dearer(
            recurring_item(seed_user, "bill", EVERY_PERIOD, _jan(2), "100.00"),
            "110.00", since=_jan(29),
        )
        _dearer(item, last)
        typed = _typed_at(item)

        put(_jan(30), _jan(29))

        assert _changes(item) == changes
        assert _planned(item, _jan(29)) == [last]
        assert _typed_at(item) <= typed

    @pytest.mark.parametrize("due, starts", [(None, _jan(29)), (_jan(30), _jan(30))])
    def test_of_a_one_time_item_by_whether_it_has_a_day(
        self, seed_user, seed_periods, put, due, starts,
    ):
        """One nobody gave a day is due on its payday; one due Jan 30 is due Jan 30."""
        row = add_txn(db.session, seed_user, seed_periods[2], "Shoes", "100.00", due_date=due)
        item = _dearer(row.template)

        put(_jan(30), _jan(29))

        assert _changes(item) == [(starts, "120.00")]
        assert price_read_at(row, _feb(2)) == Decimal("120.00")

    @pytest.mark.parametrize("typed_on, starts, due", [
        (_jan(30), _jan(30), _jan(30)), (_jan(29), _jan(31), _jan(31)),
    ])
    def test_it_stands_where_its_charge_keeps_the_day(
        self, seed_user, put, typed_on, starts, due,
    ):
        """A card balance typed on Jan 30 holds the $120.00, due Jan 30 in Jan 31's paycheck.

        From Jan 31 on, the $120.00 would leave that charge at $100.00.
        """
        card = a_visa(seed_user)
        charge = bare_expense_template(db.session, seed_user, name="Phone", account=card)
        state_template_price(charge, Decimal("100.00"))
        make_cadence_rule(charge, EVERY_PERIOD, starts_on=_jan(2))
        db.session.commit()
        _dearer(generated_on_a_fresh_pass(
            seed_user, recurrence_engine.generate_for_template, charge,
        ))
        true_up_card(card, "800.00", typed_on)

        put(_jan(30), _jan(31))

        assert _changes(charge) == [(starts, "120.00")]
        assert row_answering(charge, _jan(31)).due_date == due
        assert _planned(charge, _jan(31)) == ["120.00"]

    def test_the_item_is_marked_edited_once_and_only_where_it_moves(self, seed_user, put):
        """A form left open on the old day is refused; one of another paycheck's is not."""
        moves, stays = (
            _dearer(recurring_item(seed_user, kind, EVERY_PERIOD, _jan(2), "100.00"), since=day)
            for kind, day in (("bill", _jan(30)), ("transfer", _feb(13)))
        )
        was = moves.version_id, stays.version_id

        put(_jan(30), _jan(29))

        assert (moves.version_id, stays.version_id) == (was[0] + 1, was[1])


class TestAnotherAccount:
    """Each bill is on the account it was on, and the paycheck's own is on the new one."""

    @pytest.mark.parametrize("now, until", [(_jan(29), _jan(28)), (_jan(31), _jan(30))])
    def test_it_starts_with_the_same_paycheck(self, seed_user, put, kind, now, until):
        """Jan 16's is on the first account and Jan 30's on the second, before and after."""
        item = recurring_item(seed_user, kind, EVERY_PERIOD, _jan(2), "100.00")
        first, second = _on_another_account(seed_user, item)
        assert accounts_on(row_answering(item, _jan(30))) == second
        was = item.version_id

        put(_jan(30), now)

        assert accounts_of(item).ended == ((until, first),)
        assert item.version_id == was + 1
        assert [accounts_on(row_answering(item, day)) for day in (_jan(16), now)] == [
            first, second,
        ]

    def test_one_on_a_day_of_its_own_stands(self, seed_user, put, kind):
        """Due the 29th: Jan 29's is on the first account, in Jan 29's paycheck now."""
        item = monthly_item(seed_user, kind, _jan(29))
        first, _second = _on_another_account(seed_user, item)

        put(_jan(30), _jan(29))

        assert accounts_of(item).ended == ((_jan(29), first),)
        assert accounts_on(row_answering(item, _jan(29))) == first

    @pytest.mark.parametrize("payday, until", [
        (_jan(30), _jan(28)), (_feb(13), _feb(12)),
    ])
    def test_it_goes_by_the_schedule_in_force_that_day(
        self, seed_user, put, kind, payday, until,
    ):
        """By paycheck through Jan 30's, then monthly on the 10th: Feb 13 dates nothing of it."""
        item = recurring_item(seed_user, kind, EVERY_PERIOD, _jan(2), "100.00")
        _monthly_from_feb_10(item)
        first, _second = _on_another_account(seed_user, item, since=payday)

        put(payday, payday - timedelta(days=1))

        assert accounts_of(item).ended == ((until, first),)

    def test_the_goals_a_transfer_is_for_go_with_it(self, seed_user, put):
        """All of it for one goal from Jan 30 on: Jan 29's is, and Jan 16's is not."""
        item = recurring_item(seed_user, "transfer", EVERY_PERIOD, _jan(2), "100.00")
        savings = db.session.get(TransferTemplate, item.id).newest_to_account
        for_school = SideGoals(None, a_split(
            savings, (a_named_goal(savings, "Homeschool"), None),
        ).id)
        write_accounts(
            item, accounts_of(item), ByDay(for_school, ((_jan(29), SideGoals()),)),
        )
        db.session.commit()
        fund_from(item, PeriodPlacementEnum.CONTAINING_DATE)

        put(_jan(30), _jan(29))

        assert goals_of(item) == ByDay(for_school, ((_jan(28), SideGoals()),))
        rows = {row.occurs_on: row for row in db.session.query(Transfer)}
        assert (rows[_jan(16)].to_goal_split_id, rows[_jan(29)].to_goal_split_id) == (
            None, for_school.to_goal_split_id,
        )


class TestThePay:
    """$4,000.00 a paycheck from Jan 2 and $4,200.00 from Jan 30's."""

    @pytest.fixture(name="job")
    def _job(self, seed_user):
        """The job, its pay list and its paychecks' rows."""
        profile, pay = job_and_its_paycheck(seed_user)
        pay_list_service.record_entry(
            profile, BalanceContext.build(profile.user_id), Decimal("4200.00"), _jan(30),
            _feb(2),
        )
        db.session.commit()
        generated_on_a_fresh_pass(seed_user, recurrence_engine.generate_for_template, pay)
        return profile

    @staticmethod
    def _stub(job, payday, base_pay="4200.00"):
        """The stub of *payday*, with its $866.00 of taxes, committed."""
        stub = add_test_pay_stub(job, payday, base_pay, _TAXES)
        db.session.commit()
        return stub

    @pytest.mark.parametrize("now", [_jan(29), _jan(31)])
    def test_the_change_and_the_stub_price_the_same_paycheck(self, put, job, now):
        """$4,200.00 less the stub's $866.00 is $3,334.00, that paycheck's before and after."""
        stub = self._stub(job, _jan(30))
        assert _planned(job.template, _jan(30)) == ["3334.00"]
        others = _planned(job.template, _jan(16), _feb(13))
        was = stub.version_id

        put(_jan(30), now)

        assert _planned(job.template, now) == ["3334.00"]
        assert _planned(job.template, _jan(16), _feb(13)) == others
        assert (stub.payday, stub.version_id) == (now, was + 1)
        assert [(entry.payday, str(entry.amount)) for entry in job.pay_entries] == [
            (_jan(2), "4000.00"), (now, "4200.00"),
        ]

    def test_one_on_a_day_no_payday_is_stays(self, put, job):
        """A stub of Jan 20 and a change of pay from Jan 21, which no payday passes."""
        stub = self._stub(job, _jan(20))
        job.pay_entries.append(SalaryPayEntry(payday=_jan(21), amount=Decimal("4100.00")))
        db.session.commit()

        put(_jan(30), _jan(29))
        put(_jan(16), _jan(19))

        assert stub.payday == _jan(20)
        assert [entry.payday for entry in job.pay_entries] == [_jan(2), _jan(21), _jan(29)]

    def test_one_the_payday_passes_goes_with_it(self, put, job):
        """Pay from Jan 29, and its stub, price Jan 30's paycheck, so they price Jan 28's."""
        job.pay_entries.append(SalaryPayEntry(payday=_jan(29), amount=Decimal("4100.00")))
        job.pay_entries.remove(next(one for one in job.pay_entries if one.payday == _jan(30)))
        stub = self._stub(job, _jan(29))
        was = _planned(job.template, _jan(30))

        put(_jan(30), _jan(28))

        assert [entry.payday for entry in job.pay_entries] == [_jan(2), _jan(28)]
        assert stub.payday == _jan(28)
        assert _planned(job.template, _jan(28)) == was

    def test_two_stubs_on_one_day_are_refused(self, seed_user, put, job):
        """One of Jan 29, a payday no longer, and Jan 30's: nothing at all is written."""
        stubs = [self._stub(job, day) for day in (_jan(29), _jan(30))]

        with pytest.raises(ValidationError) as refused:
            put(_jan(30), _jan(29))

        assert str(refused.value) == (
            "Your Jan 29 and Jan 30 pay stubs would both be on Jan 29, so nothing was "
            "changed. Delete the one that is wrong on the Salary page, and try again."
        )
        db.session.rollback()
        assert [stub.payday for stub in stubs] == [_jan(29), _jan(30)]
        assert db.session.query(PayPeriod).filter_by(
            user_id=seed_user["user"].id, start_date=_jan(30),
        ).count() == 1

    def test_two_changes_of_pay_from_one_day_are_refused(self, put, job):
        """The same of the pay list, whose every amount its owner typed."""
        job.pay_entries.append(SalaryPayEntry(payday=_jan(29), amount=Decimal("4100.00")))
        db.session.commit()

        with pytest.raises(ValidationError) as refused:
            put(_jan(30), _jan(29))

        assert str(refused.value) == (
            "Your pay from Jan 29 and your pay from Jan 30 would both start on Jan 29, so "
            "nothing was changed. Remove the one that is wrong on the Salary page, and try "
            "again."
        )

    @pytest.mark.parametrize("before, after", [
        # Jan 20's is Feb 1's now and Feb 1's is Feb 19's, which must go first.
        (((1, 20), (_jan(1), _jan(20), _feb(1), _feb(20))),
         ((1, 19), (_jan(19), _feb(1), _feb(19), date(2026, 3, 1)))),
        # And back again, Feb 1's before Feb 19's.
        (((1, 19), (_jan(19), _feb(1), _feb(19), date(2026, 3, 1))),
         ((1, 20), (_jan(1), _jan(20), _feb(1), _feb(20)))),
    ])
    def test_one_goes_to_the_day_another_leaves(self, job, before, after):
        """Paid twice a month, the first payday corrected: no two are on one day on the way."""
        calendars = [
            PayCalendar.from_paydays(
                paydays=[(sign * row_id, day) for row_id, day in enumerate(paydays, start=1)],
                eras=(Era(effective_from=paydays[0], rhythm=Rhythm(
                    cadence=SemiMonthly(days), shift=BusinessDayShiftEnum.NONE,
                )),),
                user_id=job.user_id, history_opens_on=None,
            )
            for sign, (days, paydays) in ((1, before), (-1, after))
        ]
        stubs = [self._stub(job, day) for day in before[1][1:3]]

        starts_moved(job.user_id, PaydayMove(*calendars), ()).restate()
        db.session.commit()

        assert [stub.payday for stub in stubs] == list(after[1][1:3])


class TestARebuild:
    """Rebuilt from Feb 2 on Jan 20: Jan 30's paycheck is Feb 2's, with all that starts there."""

    @pytest.fixture(name="on_jan_20", autouse=True)
    def _on_jan_20(self, request, monkeypatch):
        """Today is Jan 20, before Jan 30's paycheck has started."""
        request.getfixturevalue("on_feb_2")
        freeze_today(monkeypatch, _jan(20))

    def test_a_price_and_an_account_go_with_it(self, seed_user, kind):
        """Its item's $120.00, and the account it is on, start with Feb 2's now."""
        item = _by_paycheck(seed_user, kind)
        first, second = _on_another_account(seed_user, item)

        _rebuilt_from(seed_user, _feb(2))

        assert _changes(item) == [(_feb(2), "120.00")]
        assert accounts_of(item).ended == ((_feb(1), first),)
        assert [accounts_on(row_answering(item, day)) for day in (_jan(16), _feb(2))] == [
            first, second,
        ]

    def test_the_pay_and_the_stub_go_with_it(self, seed_user):
        """Jan 30's stub is Feb 2's, and so is the $4,200.00 from Jan 30's."""
        profile, _pay = job_and_its_paycheck(seed_user)
        pay_list_service.record_entry(
            profile, BalanceContext.build(profile.user_id), Decimal("4200.00"), _jan(30),
            _jan(20),
        )
        stub = add_test_pay_stub(profile, _jan(30), "4200.00", _TAXES)
        db.session.commit()

        _rebuilt_from(seed_user, _feb(2))

        assert stub.payday == _feb(2)
        assert [entry.payday for entry in profile.pay_entries] == [_jan(2), _feb(2)]

    def test_a_price_of_one_on_a_day_of_its_own_stands(self, seed_user):
        """Due the 30th, $120.00 from Jan 30: that bill, in Jan 16's paycheck now, is $120.00."""
        item = _dearer(monthly_item(seed_user, "bill", _jan(30)))

        _rebuilt_from(seed_user, _feb(2))

        assert _changes(item) == [(_jan(30), "120.00")]
        assert _planned(item, _jan(30)) == ["120.00"]
