"""
Shekel Budget App -- a loan's derived start keeps every payment's place

Step#5216, its task#5864.  The app writes the start of a loan's own payment itself, from the
loan's contract, at every door where a transfer becomes that payment or the installment's day
moves (**R-R85**).  A transfer's payments are known by their place in its line
(**ruling#5682**), and the loan's first installment is seldom the transfer's first payment: an
older loan's is months or years before it, and a loan just taken out starts after it.  So the
start written is the loan's next installment, never before its first, with the place it belongs
to (the Decision on step#5216 for task#5864), and each payment stays the one it was: a paid or
deleted month is not owed again and an unpaid one moves to the loan's day, today or later
(**ruling#5204**).

**The failing control** for each case is the start written at the place the rule already held
(9944aaebb): the transfer's first payment then answers the loan's first installment, months
away from it, and every later one is as far out.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21; today is Mar 20.  Every write goes through the door its owner uses.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import AcctTypeEnum, RecurrenceUnitEnum
from app.extensions import db
from app.services import transfer_recurrence
from app.services.pay_calendar import calendar_for
from app.services.recurrence import (
    EndsAfterOccurrences,
    reauthor_rule,
    recurrence_spec,
)
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    every_row_of,
    monthly_transfer,
    row_answering,
    schedule_of,
)
from tests._statement_forms import form_fields
from tests._test_helpers import (
    create_account_of_type,
    create_loan_account,
    loan_params_for,
    LoanSpec,
    make_loan_payment_template,
    months_deleted,
)
from tests.test_routes.test_a_line_re_dated import _pay, _re_date
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates

_FEB_15 = date(2026, 2, 15)
_MAR_15 = date(2026, 3, 15)
_MAR_20 = date(2026, 3, 20)
_APR_1 = date(2026, 4, 1)
_APR_15 = date(2026, 4, 15)
_MAY_1 = date(2026, 5, 1)
_MAY_15 = date(2026, 5, 15)

#: Originated Dec 10, due the 1st: its first installment is Jan 1 2026.
_DEC_10 = date(2025, 12, 10)

#: Three years old, due the 18th: its first installment is Mar 18 2023.
_FEB_14_2023 = date(2023, 2, 14)


@pytest.fixture(name="on_mar_20", autouse=True)
def _on_mar_20():
    """Today is Mar 20, inside Mar 13's paycheck, before anyone signs in."""
    with held_at(_MAR_20):
        yield


def _loan(seed_user, originated, payment_day=1):
    """A $200,000.00 mortgage from *originated*, due on *payment_day*."""
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Mortgage", principal=Decimal("200000.00"), rate=Decimal("0.05000"), term=360,
            origination_date=originated, payment_day=payment_day,
            account_type=AcctTypeEnum.MORTGAGE,
        ),
    )
    db.session.commit()
    return loan


def _beside_the_payment(seed_user, loan, starts_on):
    """The loan's own payment, and a $100.00 transfer into it monthly from *starts_on*."""
    own = make_loan_payment_template(db.session, seed_user, loan)
    db.session.commit()
    return own, monthly_transfer(seed_user, loan, starts_on, price="100.00")


def _press(client, definition, act):
    """Press *definition*'s Archive, Unarchive or Delete, and assert it went through."""
    response = client.post(f"/transfers/{definition.id}/{act}")
    assert response.status_code == 302, response.data[:400]
    with client.session_transaction() as session:
        flashed = session.pop("_flashes", [])
    assert not [words for kind, words in flashed if kind == "danger"], flashed
    db.session.expire_all()


@pytest.mark.usefixtures("seed_periods")
class TestTheLoansPaymentIsArchived:
    """The next transfer into the loan becomes its payment, and keeps its own payments."""

    def test_a_loan_older_than_the_transfer(self, auth_client, seed_user):
        """First installment Jan 1; the transfer's first payment is Feb 15.

        February is paid.  March's 1st has passed, so March stays on the 15th; April and
        May move to the 1st.  The four payments are the four there were.
        """
        own, extra = _beside_the_payment(seed_user, _loan(seed_user, _DEC_10), _FEB_15)
        _pay(auth_client, row_answering(extra, _FEB_15))
        every = set(every_row_of(extra))
        may = row_answering(extra, _MAY_15).id

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == [_FEB_15, _MAR_15, _APR_1, _MAY_1]
        assert set(every_row_of(extra)) == every
        assert row_answering(extra, _MAY_1).id == may
        assert extra.recurrence_rule.newest.starts_on == _APR_1

    def test_a_loan_years_older(self, auth_client, seed_user):
        """First installment Mar 18 2023: April and May move to the 18th, none beside them."""
        loan = _loan(seed_user, _FEB_14_2023, payment_day=18)
        own, extra = _beside_the_payment(seed_user, loan, _FEB_15)
        _pay(auth_client, row_answering(extra, _FEB_15))
        every = set(every_row_of(extra))

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == [
            _FEB_15, _MAR_15, date(2026, 4, 18), date(2026, 5, 18),
        ]
        assert set(every_row_of(extra)) == every
        assert extra.recurrence_rule.newest.starts_on == date(2026, 4, 18)

    def test_the_transfers_first_payment_is_two_months_ahead(
        self, auth_client, seed_user,
    ):
        """The transfer first pays May 15; April's installment is the loan's too.

        April was the archived payment's to make.  The transfer is the loan's payment now,
        so its first payment moves to Apr 1 and its second is May 1.
        """
        own, extra = _beside_the_payment(seed_user, _loan(seed_user, _DEC_10), _MAY_15)
        may = row_answering(extra, _MAY_15).id

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == [_APR_1, _MAY_1]
        assert row_answering(extra, _APR_1).id == may

    def test_a_deleted_month_stays_deleted(self, auth_client, seed_user):
        """April deleted before the promotion: April is not owed, and May moves."""
        own, extra = _beside_the_payment(seed_user, _loan(seed_user, _DEC_10), _FEB_15)
        _pay(auth_client, row_answering(extra, _FEB_15))
        delete_by_its_popover(auth_client, row_answering(extra, _APR_15))

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == [_FEB_15, _MAR_15, _MAY_1]
        assert months_deleted(extra) == [(3, None)]

    def test_a_number_of_times_still_counts_the_owners_payments(
        self, auth_client, seed_user,
    ):
        """"4 times" from Feb 15 with one paid leaves three, on a loan three years old.

        Counted from the loan's first installment, the four were over by June 2023 and the
        three still planned went with them.
        """
        loan = _loan(seed_user, _FEB_14_2023, payment_day=18)
        own, extra = _beside_the_payment(seed_user, loan, _FEB_15)
        rule = extra.recurrence_rule
        reauthor_rule(
            rule,
            replace(recurrence_spec(rule), end_bound=EndsAfterOccurrences(count=4)),
            calendar_for(extra.user_id),
        )
        db.session.commit()
        _pay(auth_client, row_answering(extra, _FEB_15))

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == [
            _FEB_15, _MAR_15, date(2026, 4, 18), date(2026, 5, 18),
        ]
        assert extra.recurrence_rule.max_occurrences == 4

    def test_a_payment_its_owner_moved_early_is_still_that_months(
        self, auth_client, seed_user,
    ):
        """March is paid Mar 1 and April's is typed as due Mar 28: April's moves to Apr 1.

        Read by the date alone, Mar 28 is March's installment: it stays, April's 28th moves
        to Apr 1 and May is added, five payments where four are owed.
        """
        march, april = date(2026, 3, 1), _APR_1
        own, extra = _beside_the_payment(
            seed_user, _loan(seed_user, _DEC_10), date(2026, 2, 1),
        )
        _pay(auth_client, row_answering(extra, date(2026, 2, 1)))
        _pay(auth_client, row_answering(extra, march))
        aprils = row_answering(extra, april).id
        save_edit(auth_client, extra, starts_on="2026-03-28")
        assert row_answering(extra, date(2026, 3, 28)).id == aprils

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == [date(2026, 2, 1), march, april, _MAY_1]
        assert row_answering(extra, april).id == aprils

    def test_payments_still_ahead_from_the_older_dates_move_too(
        self, auth_client, seed_user,
    ):
        """The fifth is stated as Jun 10: April's and May's, due the 15th, move to the 1st.

        Read from the one before the newest dates alone, May's moved and April's stayed on
        the 15th, fourteen days late (step#5218).
        """
        own, extra = _beside_the_payment(seed_user, _loan(seed_user, _DEC_10), _FEB_15)
        _pay(auth_client, row_answering(extra, _FEB_15))
        april, may = row_answering(extra, _APR_15).id, row_answering(extra, _MAY_15).id
        _re_date(extra, date(2026, 6, 10), 5)

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == [_FEB_15, _MAR_15, _APR_1, _MAY_1]
        assert (row_answering(extra, _APR_1).id, row_answering(extra, _MAY_1).id) == (april, may)
        newest = extra.recurrence_rule.newest
        assert (newest.starts_on, newest.from_place) == (_APR_1, 3)

    def test_a_month_its_owner_left_out_is_not_owed(self, auth_client, seed_user):
        """The fourth is stated as Jun 10, so nothing is paid for May: April's stays too.

        A start put at April's place would make the fourth May 1's, a month the owner left
        out.  So April's keeps its 15th and the loan's day starts with the fourth, on Jun 1.
        """
        own, extra = _beside_the_payment(seed_user, _loan(seed_user, _DEC_10), _FEB_15)
        _pay(auth_client, row_answering(extra, _FEB_15))
        april = row_answering(extra, _APR_15).id
        _re_date(extra, date(2026, 6, 10), 4)

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == [_FEB_15, _MAR_15, _APR_15]
        assert row_answering(extra, _APR_15).id == april
        newest = extra.recurrence_rule.newest
        assert (newest.starts_on, newest.from_place) == (date(2026, 6, 1), 4)


@pytest.mark.usefixtures("seed_periods")
class TestAPaymentEveryPaycheck:
    """An every-paycheck transfer keeps each payday's payment, from the first installment's."""

    def _every_paycheck(self, seed_user, loan, first):
        """The loan's own payment, and a transfer into it every paycheck from *first*."""
        own, extra = _beside_the_payment(seed_user, loan, first)
        for row in every_row_of(extra).values():
            db.session.delete(row)
        rule = extra.recurrence_rule
        reauthor_rule(
            rule,
            replace(recurrence_spec(rule), unit=RecurrenceUnitEnum.PERIOD),
            calendar_for(extra.user_id),
        )
        transfer_recurrence.generate_for_template(
            extra, schedule_of(extra.user_id), seed_user["scenario"].id,
        )
        db.session.commit()
        return own, extra

    def test_a_payday_before_the_first_installments_moves_to_it(
        self, auth_client, seed_user,
    ):
        """Originated Apr 5, first due May 1, in Apr 24's paycheck: nothing is due Apr 10.

        Apr 10's payment moves to Apr 24 and Apr 24's to May 8.  May 8's moves to May 22,
        past the last saved paycheck, so it has no row.
        """
        own, extra = self._every_paycheck(
            seed_user, _loan(seed_user, date(2026, 4, 5)), date(2026, 4, 10),
        )
        paydays = _live_dates(extra)
        assert paydays == [date(2026, 4, 10), date(2026, 4, 24), date(2026, 5, 8)]
        every = {day: row_answering(extra, day).id for day in paydays}

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == paydays[1:]
        assert [row_answering(extra, day).id for day in paydays[1:]] == [
            every[day] for day in paydays[:-1]
        ]

    def test_a_paid_payday_is_not_owed_again(self, auth_client, seed_user):
        """First installment Jan 1; Feb 13 and Feb 27 paid: each payday keeps its payment."""
        own, extra = self._every_paycheck(
            seed_user, _loan(seed_user, _DEC_10), date(2026, 2, 13),
        )
        paydays, every = _live_dates(extra), set(every_row_of(extra))
        _pay(auth_client, row_answering(extra, date(2026, 2, 13)))
        _pay(auth_client, row_answering(extra, date(2026, 2, 27)))

        _press(auth_client, own, "archive")

        assert _live_dates(extra) == paydays
        assert set(every_row_of(extra)) == every


@pytest.mark.usefixtures("seed_periods")
class TestTheOtherDoorsThatWriteTheStart:
    """Unarchive, the loan's setup, its payment day, and a transfer moved onto it."""

    def test_an_archived_transfer_brought_back_as_the_loans_payment(
        self, auth_client, seed_user,
    ):
        """February paid, then archived, and brought back once it is alone."""
        own, extra = _beside_the_payment(seed_user, _loan(seed_user, _DEC_10), _FEB_15)
        _pay(auth_client, row_answering(extra, _FEB_15))
        _press(auth_client, extra, "archive")
        _press(auth_client, own, "archive")
        assert _live_dates(extra) == [_FEB_15]

        _press(auth_client, extra, "unarchive")

        assert _live_dates(extra) == [_FEB_15, _MAR_15, _APR_1, _MAY_1]

    def test_an_account_set_up_as_a_loan(self, auth_client, seed_user):
        """A transfer from Feb 15 into an account then set up as a loan first due Jan 1.

        March is deleted.  February's 1st has passed, so its unpaid payment stays on the
        15th; April and May move to the 1st.
        """
        account = create_account_of_type(
            seed_user, db.session, "Mortgage", "Mortgage",
            anchor_balance=Decimal("0.00"), observed_on=date(2026, 1, 2),
        )
        db.session.commit()
        extra = monthly_transfer(seed_user, account, _FEB_15, price="100.00")
        delete_by_its_popover(auth_client, row_answering(extra, _MAR_15))
        response = auth_client.post(f"/accounts/{account.id}/loan/setup", data={
            "original_principal": "200000.00", "anchor_balance": "199000.00",
            "anchor_date": "2026-03-20", "interest_rate": "5.000",
            "term_months": "360", "origination_date": _DEC_10.isoformat(),
            "payment_day": "1",
        })
        assert response.status_code == 302, response.data.decode()[:3000]

        assert _live_dates(extra) == [_FEB_15, _APR_1, _MAY_1]
        assert months_deleted(extra) == [(2, None)]

    def test_a_payment_day_moved_past_a_paid_installment(self, auth_client, seed_user):
        """Mar 1 paid, then the loan's day moved to the 25th: March is paid once."""
        loan = _loan(seed_user, date(2026, 1, 10))
        own = make_loan_payment_template(db.session, seed_user, loan)
        transfer_recurrence.generate_for_template(
            own, schedule_of(own.user_id), seed_user["scenario"].id,
        )
        db.session.commit()
        february, march = date(2026, 2, 1), date(2026, 3, 1)
        _pay(auth_client, row_answering(own, february))
        _pay(auth_client, row_answering(own, march))
        url = f"/accounts/{loan.id}/loan"
        page = auth_client.get(url).data.decode()
        posted = MultiDict(
            pair for pair in form_fields(page, f"{url}/params")
            if pair[0] != "payment_day"
        )
        posted.add("payment_day", "25")
        assert auth_client.post(f"{url}/params", data=posted).status_code == 302
        db.session.expire_all()
        assert loan_params_for(db.session, loan.id).payment_day == 25

        assert _live_dates(own) == [february, march, date(2026, 4, 25)]

    def test_a_transfer_moved_onto_a_loan_that_starts_after_it(
        self, auth_client, seed_user,
    ):
        """Paying savings from Feb 15, moved onto a loan first due May 1.

        February's and March's went to savings and stay.  Apr 15 is before the loan's
        first installment, so nothing is owed that day: its payment moves to May 1.
        """
        extra = monthly_transfer(seed_user, empty_savings(seed_user), _FEB_15, price="100.00")
        loan = _loan(seed_user, date(2026, 4, 5))
        april = row_answering(extra, _APR_15).id
        _pay(auth_client, row_answering(extra, _FEB_15))
        _pay(auth_client, row_answering(extra, _MAR_15))

        save_edit(auth_client, extra, to_account_id=str(loan.id))

        assert _live_dates(extra) == [_FEB_15, _MAR_15, _MAY_1]
        assert row_answering(extra, _MAY_1).id == april
        assert extra.recurrence_rule.newest.starts_on == _MAY_1


@pytest.mark.usefixtures("seed_periods")
def test_the_next_due_box_opens_on_the_date_the_loan_gave(
    auth_client, seed_user,
):
    """Archiving the older payment moved the transfer's first, May 15's, to Apr 1.

    With the older one brought back it is an ordinary transfer again and keeps its dates;
    Apr 5 typed over Apr 1 moves April's and May's.
    """
    own, extra = _beside_the_payment(seed_user, _loan(seed_user, _DEC_10), _MAY_15)
    _press(auth_client, own, "archive")
    _press(auth_client, own, "unarchive")
    assert _live_dates(extra) == [_APR_1, _MAY_1]

    save_edit(auth_client, extra, starts_on="2026-04-05")

    assert _live_dates(extra) == [date(2026, 4, 5), date(2026, 5, 5)]
