"""
Shekel Budget App -- a bill still due on an old date is the next one due, and still counts

Step#5216, its task#6584.  An unpaid bill can be due on a day its schedule no longer gives: one
from before the dates it was moved to, one whose new date had already passed, one its owner kept
past an end.  The Recurring page's Next and the monthly totals read the schedule's dates alone and
missed it: with Feb 25's $100.00 unpaid, Next said Apr 20, and once the bill was ended Feb 28 it
left the monthly total and the savings floor at once.

Every case is $100.00 on the 25th from Feb 25, a bill and a transfer to savings, edited on Feb 16
unless it says otherwise.  Paydays are every second Friday from Nov 28, 2025 to Jul 24, 2026.
"""

import re
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.obligations_aggregator import committed_monthly
from tests._test_helpers import capture_sql_statements, rebuild_calendar
from tests.oracles.recurrence_baseline import MONTHLY
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_a_change_of_rhythm import _made, _repeats
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _EVERY_WEEK, _to_pay
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_loans_start_keeps_each_place import _loan
from tests.test_routes.test_a_schedule_takes_its_rows_into_its_line import _repriced
from tests.test_routes.test_an_answer_takes_the_whole_edit import _delete
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _edit, _saved, _url
from tests.test_routes.test_an_end_before_the_current_dates import _NEVER, _ends
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_what_a_loans_start_leaves_alone import (
    _own_payment,
    _set_payment_day,
)

_FEB_16 = date(2026, 2, 16)
_FEB_25 = date(2026, 2, 25)
_FEB_26 = date(2026, 2, 26)
_FEB_28 = date(2026, 2, 28)
_MAR_10 = date(2026, 3, 10)
_MAR_25 = date(2026, 3, 25)
_MAR_26 = date(2026, 3, 26)
_APR_20 = date(2026, 4, 20)

#: The Recurring page's row by its name: its monthly figure, then its Next date.
_ROW = r'data-sort-name="{}".*?data-sort-monthly="([^"]*)"\s*data-sort-next="([^"]*)"'


@pytest.fixture(name="paydays")
def _paydays(seed_user):
    """Every second Friday, Nov 28, 2025 to Jul 24, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 18, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


@pytest.fixture(name="bill")
def _bill(seed_user, paydays, kind):  # pylint: disable=unused-argument
    """$100.00 on the 25th from Feb 25, its rows generated.

    Pylint: ``unused-argument`` -- *paydays* is asked for only so the paychecks exist.
    """
    return _made(seed_user, kind, MONTHLY, _FEB_25, "100.00")


@pytest.fixture(name="put_off")
def _put_off(auth_client, bill):
    """The same, April's typed as due Apr 20: Feb 25's and Mar 25's are still due."""
    with _later(auth_client, _FEB_16):
        _saved(auth_client, bill, starts_on="2026-04-20")
        assert [day for day, _amount in _to_pay(bill, _FEB_16)][:3] == [
            _FEB_25, _MAR_25, _APR_20,
        ]
    return bill


def _says(client, definition, today):
    """``(Next, monthly)`` on the Recurring page on *today*, ``None`` for each left blank.

    The committed total the savings floor is made of is asked the same day, and holds what
    the monthly column does.
    """
    with _later(client, today):
        page = client.get("/templates").data.decode()
        monthly, following = re.search(
            _ROW.format(re.escape(definition.name.lower())), page, re.S,
        ).groups()
        db.session.expire_all()
        floor = committed_monthly(
            [definition], BalanceContext.build(definition.user_id, as_of=today),
        )
    assert floor == Decimal(monthly or "0")
    return (
        date.fromisoformat(following) if following else None,
        Decimal(monthly) if monthly else None,
    )


_HUNDRED = Decimal("100.00")


class TestABillFromBeforeTheCurrentDates:
    """Feb 25's and Mar 25's, before a schedule that begins Apr 20."""

    @pytest.mark.parametrize("today, following", [
        (_FEB_16, _FEB_25), (_FEB_25, _FEB_25), (_FEB_26, _MAR_25), (_MAR_26, _APR_20),
    ])
    def test_it_is_next_until_its_day_has_passed(
        self, auth_client, put_off, today, following,
    ):
        """Each in turn, then the schedule's own first."""
        assert _says(auth_client, put_off, today) == (following, _HUNDRED)

    @pytest.mark.parametrize("today, said", [
        (_FEB_16, (_FEB_25, _HUNDRED)), (_FEB_25, (_FEB_25, _HUNDRED)),
        (_FEB_26, (None, None)),
    ])
    def test_a_bill_ended_after_it_still_counts(self, auth_client, put_off, today, said):
        """"Ends Feb 28" leaves Feb 25's: $100.00 a month through that day, then nothing."""
        with _later(auth_client, _FEB_16):
            _saved(auth_client, put_off, **_ends(_FEB_28))

        assert _says(auth_client, put_off, today) == said

    @pytest.mark.parametrize("settle", [_pay, _delete])
    def test_one_paid_or_deleted_is_not_due(self, auth_client, put_off, settle):
        """Feb 25's paid, or deleted, on Feb 16: Mar 25's is next."""
        with _later(auth_client, _FEB_16):
            settle(auth_client, _row_of(put_off, _FEB_25))

        assert _says(auth_client, put_off, _FEB_16) == (_MAR_25, _HUNDRED)

    @pytest.mark.usefixtures("paydays")
    def test_the_same_statements_for_more_of_them(self, auth_client, seed_user):
        """One such bill and four: the page asks the database as often."""
        def put_off(name):
            bill = _made(seed_user, "bill", MONTHLY, _FEB_25, "100.00")
            bill.name = name
            db.session.commit()
            _saved(auth_client, bill, starts_on="2026-04-20")

        with _later(auth_client, _FEB_16):
            put_off("First")
            assert auth_client.get("/templates").status_code == 200
            _page, one = capture_sql_statements(lambda: auth_client.get("/templates"))
            for name in ("Second", "Third", "Fourth"):
                put_off(name)
            page, four = capture_sql_statements(lambda: auth_client.get("/templates"))

        assert page.data.decode().count('data-sort-next="2026-02-25"') == 4
        assert len(four) == len(one)


class TestABillOnAnotherDayOfItsOwn:
    """The schedule's current dates include its place, or stop before it."""

    @pytest.mark.parametrize("today, following", [
        (_FEB_16, _FEB_25), (_FEB_26, _MAR_10),
    ])
    def test_one_whose_new_date_had_passed(self, auth_client, bill, today, following):
        """"Next due Feb 10" on Feb 16: Feb 25's stays due, and the 10th is next month's."""
        with _later(auth_client, _FEB_16):
            _saved(auth_client, bill, starts_on="2026-02-10")
            assert [day for day, _amount in _to_pay(bill, _FEB_16)][:2] == [_FEB_25, _MAR_10]

        assert _says(auth_client, bill, today) == (following, _HUNDRED)

    @pytest.mark.parametrize("today, said", [
        (_FEB_26, (_MAR_25, _HUNDRED)), (_MAR_26, (None, None)),
    ])
    def test_one_its_owner_kept_past_the_end(self, auth_client, bill, today, said):
        """Mar 25's typed as $80.00, "ends Feb 28", and its owner keeps it.

        The monthly figure is the bill's own $100.00, as for any bill with one amount typed.
        """
        with _later(auth_client, _FEB_16):
            _repriced(_row_of(bill, _MAR_25), Decimal("80.00"))
            asked = _edit(auth_client, bill, **_ends(_FEB_28)).data.decode()
            kept = auth_client.post(
                _url(bill), data=MultiDict(form_fields(asked, _url(bill))),
            )
            assert kept.status_code == 302
            assert [day for day, _amount in _to_pay(bill, _FEB_16)] == [_FEB_25, _MAR_25]

        assert _says(auth_client, bill, today) == said


@pytest.mark.usefixtures("paydays")
class TestWhatIsLeftOut:
    """Two bills on a day of their own that these answers do not speak of."""

    def test_one_of_an_older_way_of_repeating(self, auth_client, seed_user, kind):
        """$50.00 a week made $200.00 a month from Mar 25: Next and $200.00 are the month's.

        Ended Mar 22, no $200.00 is coming, and Mar 13's and 20's $50.00 are not its price.
        """
        bill = _made(seed_user, kind, _EVERY_WEEK, date(2026, 3, 6), "50.00")
        with _later(auth_client, _MAR_10):
            _pay(auth_client, _row_of(bill, date(2026, 3, 6)))
            _saved(
                auth_client, bill, amount="200.00", starts_on="2026-03-25",
                next_due_taken_by="4", **_repeats(RecurrenceUnitEnum.MONTH),
            )
            due = [day for day, _amount in _to_pay(bill, _MAR_10)]
            assert due[:3] == [date(2026, 3, 13), date(2026, 3, 20), _MAR_25]
        assert _says(auth_client, bill, _MAR_10) == (_MAR_25, Decimal("200.00"))

        with _later(auth_client, _MAR_10):
            _saved(auth_client, bill, **_ends(date(2026, 3, 22)))
            assert [day for day, _amount in _to_pay(bill, _MAR_10)] == due[:2]
        assert _says(auth_client, bill, _MAR_10) == (None, None)

        with _later(auth_client, _MAR_10):
            _saved(auth_client, bill, **_NEVER)
        assert _says(auth_client, bill, _MAR_10) == (_MAR_25, Decimal("200.00"))

    def test_one_its_owner_moved_by_hand(self, auth_client, bill):
        """Feb 25's put on Mar 2 by hand reads by the schedule's dates (step#6604's question)."""
        row = _row_of(bill, _FEB_25)
        row.stated_due_date = date(2026, 3, 2)
        row.is_override = True
        db.session.commit()

        assert _says(auth_client, bill, _FEB_26) == (_MAR_25, _HUNDRED)


@pytest.mark.usefixtures("seed_periods")
class TestTheLoansPage:
    """The payment card on a loan's own page reads the same next payment."""

    @pytest.fixture(name="on_mar_20", autouse=True)
    def _on_mar_20(self):
        """Today is Mar 20, before anyone signs in."""
        with _held_at(date(2026, 3, 20)):
            yield

    def test_a_payment_day_moved_past_the_one_due(self, auth_client, seed_user):
        """Due the 25th, moved to the 10th on Mar 20: March's is still Mar 25's.

        The page said "next payment, Apr 10" with March's still to pay.
        """
        loan = _loan(seed_user, date(2025, 12, 10), 25)
        own = _own_payment(seed_user, loan)
        for day in (date(2026, 1, 25), _FEB_25):
            _pay(auth_client, _row_of(own, day))

        _set_payment_day(auth_client, loan, 10)

        assert [day for day, _amount in _to_pay(own, date(2026, 3, 20))][:2] == [
            _MAR_25, date(2026, 4, 10),
        ]
        page = " ".join(auth_client.get(f"/accounts/{loan.id}/loan").data.decode().split())
        assert "next payment, Mar 25" in page
