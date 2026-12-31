"""
Shekel Budget App -- when a loan's derived start is left alone, and what it reads past

Step#5216, its task#5864: the edges of the rule ``test_a_loans_start_keeps_each_place`` drives
at each door (the two Decisions on step#5216 for task#5864).

* **In step, nothing is written.**  A payment set up on a loan older than the first paycheck,
  or than the books of the account it is paid from, starts at the loan's first installment
  all the same, and each of its places names its own month already.
* **An overdue payment from before the loan's first installment pays none of the loan's**: it
  stays as it is, still owed (**ruling#4960**).
* **The transfer's own end** past which nothing is due leaves its dates as they are.

Paydays are every 14 days from Jan 2 to May 8, whose paycheck ends May 21.
"""

from dataclasses import replace
from datetime import date

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services import loan_recurrence_sync, transfer_recurrence
from app.services.loan_loaders import load_loan_params
from app.services.pay_calendar import calendar_for
from app.services.recurrence import EndsOnDate, reauthor_rule, recurrence_spec
from tests._definition_edits import save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    every_row_of,
    monthly_transfer,
    row_answering,
    schedule_of,
)
from tests._statement_forms import form_fields
from tests._test_helpers import make_loan_payment_template
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_loans_start_keeps_each_place import _loan, _press
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_definition_edit_strands_no_row import _account_opened_on

_FEB_15 = date(2026, 2, 15)
_MAR_15 = date(2026, 3, 15)
_MAR_20 = date(2026, 3, 20)
_APR_2 = date(2026, 4, 2)

#: Originated Dec 10: its first installment is in January 2026.
_DEC_10 = date(2025, 12, 10)

#: Three years old, due the 18th: its first installment is Mar 18 2023.
_FEB_14_2023 = date(2023, 2, 14)
_MAR_18_2023 = date(2023, 3, 18)


@pytest.fixture(name="on_mar_20")
def _on_mar_20():
    """Today is Mar 20, inside Mar 13's paycheck, before anyone signs in."""
    with held_at(_MAR_20):
        yield


@pytest.fixture(name="on_apr_2")
def _on_apr_2():
    """Today is Apr 2, inside Mar 27's paycheck, before anyone signs in."""
    with held_at(_APR_2):
        yield


def _own_payment(seed_user, loan):
    """The loan's own payment as its page sets it up, its rows generated."""
    own = make_loan_payment_template(db.session, seed_user, loan)
    transfer_recurrence.generate_for_template(
        own, schedule_of(own.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return own


def _set_payment_day(client, loan, day):
    """Save *day* as the payment day on the loan's own page."""
    url = f"/accounts/{loan.id}/loan"
    page = client.get(url).data.decode()
    posted = MultiDict(
        pair for pair in form_fields(page, f"{url}/params") if pair[0] != "payment_day"
    )
    posted.add("payment_day", str(day))
    assert client.post(f"{url}/params", data=posted).status_code == 302
    db.session.expire_all()
    assert load_loan_params(loan.id).payment_day == day


def _stored(definition):
    """The rule's start, and the place in the line it is for."""
    rule = definition.recurrence_rule
    return rule.newest.starts_on, rule.newest.from_place


@pytest.mark.usefixtures("on_mar_20", "seed_periods")
class TestALoanOlderThanTheSchedule:
    """Its payment starts Mar 18 2023 at place 1, so March 2026 is place 37."""

    def test_a_save_that_changes_no_date_writes_no_start(self, auth_client, seed_user):
        """Renamed: the start stays the first installment, and every payment stays."""
        own = _own_payment(seed_user, _loan(seed_user, _FEB_14_2023, 18))
        assert _stored(own) == (_MAR_18_2023, 1)
        assert _live_dates(own) == [date(2026, month, 18) for month in range(1, 6)]
        every = set(every_row_of(own))

        page = save_edit(auth_client, own, name="House payment")

        assert "House payment" in page
        assert _stored(own) == (_MAR_18_2023, 1)
        assert set(every_row_of(own)) == every

    def test_a_payment_day_moved_keeps_each_month_paid(self, auth_client, seed_user):
        """January to March paid on the 18th, then the day moved to the 25th.

        March is place 37 (10 in 2023, 12 in 2024, 12 in 2025, then 3), and the next
        installment, Mar 25, is March's: paid.  April's payment moves to Apr 25; May 25 is
        past the last saved paycheck, which ends May 21, so May has no row.
        """
        loan = _loan(seed_user, _FEB_14_2023, 18)
        own = _own_payment(seed_user, loan)
        paid = [date(2026, month, 18) for month in (1, 2, 3)]
        for day in paid:
            _pay(auth_client, row_answering(own, day))
        april = row_answering(own, date(2026, 4, 18)).id

        _set_payment_day(auth_client, loan, 25)

        assert _stored(own) == (date(2026, 3, 25), 37)
        assert _live_dates(own) == [*paid, date(2026, 4, 25)]
        assert row_answering(own, date(2026, 4, 25)).id == april

    def test_the_locked_box_shows_the_loans_first_payment(self, auth_client, seed_user):
        """The line's current dates start in 2026; "the loan's first payment" is 2023's."""
        loan = _loan(seed_user, _FEB_14_2023, 18)
        own = _own_payment(seed_user, loan)
        _set_payment_day(auth_client, loan, 25)
        assert _stored(own)[0] == date(2026, 3, 25)

        page = auth_client.get(f"/transfers/{own.id}/edit").data.decode()

        box = page.split('id="starts_on"')[1].split(">")[0]
        assert 'value="2023-03-25"' in box
        assert "disabled" in box


@pytest.mark.usefixtures("on_mar_20", "seed_periods")
class TestAnAccountOpenedAfterTheFirstInstallment:
    """First due Jan 18, paid from an account opened Feb 10: February's is the first it pays.

    January's is place 1 all the same, with no payment of its own, so February's is place 2.
    """

    @staticmethod
    def _paid_from_a_later_account(seed_user):
        """The loan due the 18th, and its own payment from the account opened Feb 10."""
        opened = _account_opened_on(seed_user, "Second checking", date(2026, 2, 10))
        loan = _loan(seed_user, _DEC_10, 18)
        own = _own_payment({**seed_user, "account": opened}, loan)
        assert _stored(own) == (date(2026, 1, 18), 1)
        assert _live_dates(own) == [date(2026, month, 18) for month in range(2, 6)]
        return loan, own

    def test_a_save_that_changes_no_date_writes_no_start(self, auth_client, seed_user):
        """Renamed: the start stays Jan 18 at place 1, though no payment answers it."""
        _loan_paid, own = self._paid_from_a_later_account(seed_user)
        every = set(every_row_of(own))

        page = save_edit(auth_client, own, name="House payment")

        assert "House payment" in page
        assert _stored(own) == (date(2026, 1, 18), 1)
        assert set(every_row_of(own)) == every

    def test_the_month_no_payment_answered_is_counted_against_nothing(
        self, auth_client, seed_user,
    ):
        """February and March paid, then the day moved to the 25th: March 25 is March's.

        Counted as unpaid, January's place would pay February's installment and February's
        payment March's, so March's own payment would answer April's.
        """
        loan, own = self._paid_from_a_later_account(seed_user)
        paid = [date(2026, 2, 18), date(2026, 3, 18)]
        for day in paid:
            _pay(auth_client, row_answering(own, day))

        _set_payment_day(auth_client, loan, 25)

        assert _stored(own) == (date(2026, 3, 25), 3)
        assert _live_dates(own) == [*paid, date(2026, 4, 25)]


@pytest.mark.usefixtures("on_mar_20", "seed_periods")
def test_an_installment_due_the_day_the_account_opened_is_not_its_to_pay(
    auth_client, seed_user,
):
    """Due the 20th, paid from an account opened today, Mar 20, whose balance holds the day.

    The transfer pays Mar 28 and Apr 28.  Archiving the loan's own payment moves them to
    Apr 20 and May 20.  Moved to Mar 20, the first would sit inside the opening balance.
    """
    opened = _account_opened_on(seed_user, "Second checking", _MAR_20)
    loan = _loan(seed_user, _DEC_10, 20)
    own = make_loan_payment_template(db.session, seed_user, loan)
    db.session.commit()
    extra = monthly_transfer(
        {**seed_user, "account": opened}, loan, date(2026, 3, 28), price="100.00",
    )
    first, second = (row_answering(extra, date(2026, month, 28)).id for month in (3, 4))

    _press(auth_client, own, "archive")

    assert _stored(extra) == (date(2026, 4, 20), 1)
    assert _live_dates(extra) == [date(2026, 4, 20), date(2026, 5, 20)]
    assert row_answering(extra, date(2026, 4, 20)).id == first
    assert row_answering(extra, date(2026, 5, 20)).id == second


@pytest.mark.usefixtures("on_mar_20", "seed_periods")
class TestWhatPaysNoInstallment:
    """A payment from before the loan's first installment is counted against nothing."""

    def test_an_overdue_one_stays_and_the_next_one_pays_the_first(
        self, auth_client, seed_user,
    ):
        """To savings on the 28th; moved onto a loan originated Feb 10, first due Mar 15.

        Feb 28 is unpaid and overdue: it was for savings, so Mar 28's is March's
        installment and Apr 28's April's.  March's 15th has passed, so its payment stays
        on the 28th; April's moves to Apr 15 and May 15 is the one after.  Counted against
        the loan, Feb 28 would be March's and Mar 28's would move to Apr 15.
        """
        extra = monthly_transfer(
            seed_user, empty_savings(seed_user), date(2026, 1, 28), price="100.00",
        )
        loan = _loan(seed_user, date(2026, 2, 10), 15)
        _pay(auth_client, row_answering(extra, date(2026, 1, 28)))
        march = row_answering(extra, date(2026, 3, 28)).id
        april = row_answering(extra, date(2026, 4, 28)).id

        save_edit(auth_client, extra, to_account_id=str(loan.id))

        assert _stored(extra) == (date(2026, 4, 15), 4)
        assert _live_dates(extra) == [
            date(2026, 1, 28), date(2026, 2, 28), date(2026, 3, 28),
            date(2026, 4, 15), date(2026, 5, 15),
        ]
        assert row_answering(extra, date(2026, 3, 28)).id == march
        assert row_answering(extra, date(2026, 4, 15)).id == april


@pytest.mark.usefixtures("seed_periods")
class TestTheTransfersOwnWords:
    """Its end, its rhythm, and the contract's 31st in a short month."""

    @pytest.mark.usefixtures("on_mar_20")
    def test_an_end_before_the_next_installment_leaves_its_dates(
        self, auth_client, seed_user,
    ):
        """Monthly from Feb 15 to Mar 31: it made its payments, and April's is not its own.

        The end is after the loan's first installment, Jan 1, so the archive is not refused.
        """
        loan = _loan(seed_user, _DEC_10, 1)
        own = make_loan_payment_template(db.session, seed_user, loan)
        db.session.commit()
        extra = monthly_transfer(seed_user, loan, _FEB_15, price="100.00")
        rule = extra.recurrence_rule
        reauthor_rule(
            rule,
            replace(recurrence_spec(rule), end_bound=EndsOnDate(on=date(2026, 3, 31))),
            calendar_for(extra.user_id),
        )
        db.session.commit()
        for row in every_row_of(extra).values():
            if row.occurs_on > date(2026, 3, 31):
                db.session.delete(row)
        db.session.commit()

        _press(auth_client, own, "archive")

        assert _stored(extra) == (_FEB_15, 1)
        assert _live_dates(extra) == [_FEB_15, _MAR_15]

    @pytest.mark.usefixtures("on_mar_20")
    def test_a_change_of_rhythm_keeps_the_paid_months_places(
        self, auth_client, seed_user,
    ):
        """The loan's own payment, February and March paid, made every paycheck.

        January's installment is place 1, New Year's Day, which the bank takes on the first
        payday, Jan 2, and it is still owed (step#1253).  February's is 2 and March's is 3: the
        new dates start at place 4, today or later.  Read after the save
        had replaced the dates, place 1 was Jan 2 and March's payment answered Jan 30.
        Which payday they start on is task#5691's (ruling#5684).
        """
        own = _own_payment(seed_user, _loan(seed_user, _DEC_10, 1))
        paid = [date(2026, 2, 1), date(2026, 3, 1)]
        for day in paid:
            _pay(auth_client, row_answering(own, day))

        save_edit(
            auth_client, own,
            recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)),
        )

        starts_on, place = _stored(own)
        assert own.recurrence_rule.newest.unit_id == ref_cache.recurrence_unit_id(
            RecurrenceUnitEnum.PERIOD,
        )
        assert (place, starts_on >= _MAR_20) == (4, True)
        assert [day for day in _live_dates(own) if day < _MAR_20] == [date(2026, 1, 1), *paid]

    @pytest.mark.usefixtures("on_apr_2")
    def test_the_31st_in_a_short_month_is_still_the_31st(self, auth_client, seed_user):
        """Due the 31st: April's is Apr 30, and the one after it is May 31, not May 30."""
        loan = _loan(seed_user, _DEC_10, 31)
        own = make_loan_payment_template(db.session, seed_user, loan)
        db.session.commit()
        extra = monthly_transfer(seed_user, loan, _FEB_15, price="100.00")
        _pay(auth_client, row_answering(extra, _FEB_15))
        _pay(auth_client, row_answering(extra, _MAR_15))

        _press(auth_client, own, "archive")

        assert _stored(extra) == (date(2026, 4, 30), 3)
        assert extra.recurrence_rule.newest.nominal_day == 31
        assert _live_dates(extra) == [_FEB_15, _MAR_15, date(2026, 4, 30)]


@pytest.mark.usefixtures("on_mar_20")
def test_an_owner_with_no_pay_periods_has_no_line_to_keep(app, seed_user):
    """The payment day moved to the 25th: the start is the loan's first installment, Jan 25."""
    with app.app_context():
        loan = _loan(seed_user, _DEC_10, 1)
        own = make_loan_payment_template(db.session, seed_user, loan)
        db.session.commit()
        db.session.query(PayPeriod).filter_by(user_id=own.user_id).delete()
        assert not calendar_for(own.user_id).periods, "precondition: no pay periods"
        load_loan_params(loan.id).payment_day = 25
        db.session.flush()

        assert loan_recurrence_sync.sync_loan_payment_start(loan.id) is own

        assert _stored(own) == (date(2026, 1, 25), 1)
