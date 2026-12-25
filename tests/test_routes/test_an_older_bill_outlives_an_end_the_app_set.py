"""
Shekel Budget App -- only its owner changing when a bill ends drops an older unpaid one

Step#5216, its task#6607.  An unpaid bill from before a schedule's current dates is dated by its
own row alone (**ruling#5685**), so nothing plans it again once it is deleted.  A pass asked every
one of them whether the schedule's end reached it, and an end the app had worked out, moved by new
paydays or set by a loan's payoff, dropped one that was still owed and never gave it back.

Paydays are every second Friday from Jan 2, 2026.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, StatusEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.services.balance_at import BalanceContext, balance_at
from app.services.line_places import rows_by_place
from tests._test_helpers import create_transfer
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_bill_left_off_its_schedule import _note
from tests.test_routes.test_a_change_of_rhythm import _made, _repeats, _starts
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _EVERY_WEEK, _to_pay
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_loans_start_keeps_each_place import _loan
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import _rebuild
from tests.test_routes.test_an_answer_takes_the_whole_edit import (
    _answered,
    _delete,
    _follow,
    _savings,
)
from tests.test_routes.test_an_edit_keeps_a_leftover_row import (
    _live_dates,
    _put_and_followed,
    _saved,
)
from tests.test_routes.test_an_end_before_the_current_dates import (
    _NEVER,
    _ended,
    _ends,
    _repriced,
    _url,
)
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_what_a_loans_start_leaves_alone import (
    _own_payment,
    _set_payment_day,
)

_FEB_3 = date(2026, 2, 3)
_FEB_7 = date(2026, 2, 7)
_FEB_14 = date(2026, 2, 14)
_FEB_21 = date(2026, 2, 21)
_FEB_27 = date(2026, 2, 27)
_FEB_28 = date(2026, 2, 28)
_MAR_13 = date(2026, 3, 13)
_MAR_20 = date(2026, 3, 20)
_MAR_25 = date(2026, 3, 25)
_APR_10 = date(2026, 4, 10)
_MAY_10 = date(2026, 5, 10)

_FIFTY = Decimal("50.00")
_WEEKS = [(_FEB_7, _FIFTY), (_FEB_14, _FIFTY), (_FEB_21, _FIFTY), (_FEB_28, _FIFTY)]


def _twice_a_month(client, start, first, second):
    """Rebuild the pay schedule from *start*, paid on the *first* and the *second*."""
    _rebuild(
        client, start, num_periods="8", cadence_kind="semi_monthly",
        first_day_of_month=str(first), second_day_of_month=str(second),
    )


def _put_on_paychecks(client, seed_user, kind):
    """The gym: $50.00 a week from Feb 7, made $200.00 every paycheck from Mar 13 on Feb 3."""
    gym = _made(seed_user, kind, _EVERY_WEEK, _FEB_7, "50.00")
    with _later(client, _FEB_3):
        _saved(
            client, gym, amount="200.00", starts_on="2026-03-13",
            next_due_taken_by="5", **_repeats(RecurrenceUnitEnum.PERIOD),
        )
        assert _to_pay(gym, _FEB_3)[:5] == [*_WEEKS, (_MAR_13, Decimal("200.00"))]
    return gym


def _pressed(client, definition, *acts):
    """Press *definition*'s Archive or Unarchive button, each of *acts* in turn."""
    for act in acts:
        assert client.post(f"{_url(definition)}/{act}").status_code == 302


def _ended_on(client, definition, end, *, archived):
    """Type *end*, while *definition* is archived or not, and leave it active."""
    if archived:
        _pressed(client, definition, "archive")
    _saved(client, definition, **_ends(end))
    if archived:
        _pressed(client, definition, "unarchive")


@pytest.mark.usefixtures("seed_periods")
class TestPaydaysThatMoveTheEnd:
    """$50.00 a week from Feb 7, then $200.00 every paycheck from Mar 1, which "ends Feb 28".

    Paid the 1st and the 15th, then the 15th and the 27th from Feb 15: Mar 1 is Feb 27, inside
    the end, so the end goes to Feb 26 and no stopped $200.00 comes back.
    """

    @pytest.fixture(name="gym", params=["bill", "transfer"])
    def _gym(self, request, auth_client, seed_user):
        """The gym, ended, once the paydays have moved."""
        with _later(auth_client, date(2026, 1, 20)):
            _twice_a_month(auth_client, date(2026, 2, 1), 1, 15)
        gym = _made(seed_user, request.param, _EVERY_WEEK, _FEB_7, "50.00")
        with _later(auth_client, _FEB_3):
            _saved(
                auth_client, gym, amount="200.00", starts_on="2026-03-01",
                next_due_taken_by="5", **_repeats(RecurrenceUnitEnum.PERIOD),
            )
            assert _ended(auth_client, gym, _FEB_3, **_ends(_FEB_28)) == _WEEKS
            _twice_a_month(auth_client, date(2026, 2, 15), 15, 27)
        return gym

    def test_no_bill_is_dropped(self, auth_client, gym):
        """All four are still due, after the paydays move and after a rename."""
        assert _starts(gym) == (_FEB_27, 5)
        assert gym.recurrence_rule.end_date == date(2026, 2, 26)
        assert _to_pay(gym, _FEB_3) == _WEEKS

        with _later(auth_client, _FEB_3):
            assert _ended(auth_client, gym, _FEB_3, name="Climbing") == _WEEKS

    def test_an_end_typed_afterwards_still_stops_them(self, auth_client, gym):
        """"Ends Feb 20": Feb 21's and 28's go, and the list names them first."""
        with _later(auth_client, _FEB_3):
            typed = _ends(date(2026, 2, 20))
            assert "will no longer be due" in listed_by(auth_client, gym, **typed).text

            assert _ended(auth_client, gym, _FEB_3, **typed) == _WEEKS[:2]

    def test_archived_and_brought_back(self, auth_client, gym):
        """All four again: the unarchive types no end, and the stored one is before Feb 28."""
        with _later(auth_client, _FEB_3):
            _pressed(auth_client, gym, "archive", "unarchive")

            assert _to_pay(gym, _FEB_3) == _WEEKS

    def test_renamed_while_it_is_archived(self, auth_client, gym):
        """All four again: a rename states no end either."""
        with _later(auth_client, _FEB_3):
            _pressed(auth_client, gym, "archive")
            _saved(auth_client, gym, name="Climbing")
            _pressed(auth_client, gym, "unarchive")

            assert _to_pay(gym, _FEB_3) == _WEEKS

    def test_one_with_a_note_is_not_said_to_be_left_over(self, auth_client, gym):
        """Feb 28's typed as $45.00 with a note: a rename leaves it due and says nothing of it."""
        with _later(auth_client, _FEB_3):
            last = _row_of(gym, _FEB_28)
            _repriced(last, Decimal("45.00"))
            _note(last, "ask for the student price")

            page = _saved(auth_client, gym, name="Climbing")

            assert "left in place" not in page
            assert _to_pay(gym, _FEB_3) == [*_WEEKS[:3], (_FEB_28, Decimal("45.00"))]

    def test_the_end_taken_away(self, auth_client, gym):
        """"Never": the $200.00s go on from Feb 27, beside the four."""
        with _later(auth_client, _FEB_3):
            _saved(auth_client, gym, **_NEVER)

            assert _to_pay(gym, _FEB_3)[:6] == [
                *_WEEKS[:3], (_FEB_27, Decimal("200.00")), _WEEKS[3],
                (date(2026, 3, 15), Decimal("200.00")),
            ]


@pytest.mark.usefixtures("seed_periods")
@pytest.mark.parametrize("kind", ["bill", "transfer"])
def test_one_marked_unpaid_after_the_end(auth_client, seed_user, kind):
    """Feb 28's $50.00, paid, stays past "ends Feb 20"; marked unpaid later, it stays due.

    The end was typed while it was paid, so its owner owing it again is the later word, and a
    rename does not take it back.
    """
    gym = _put_on_paychecks(auth_client, seed_user, kind)
    with _later(auth_client, _FEB_3):
        last = _row_of(gym, _FEB_28)
        _pay(auth_client, last)
        assert _ended(auth_client, gym, _FEB_3, **_ends(date(2026, 2, 20))) == _WEEKS[:2]

        door = "transfers/instance" if kind == "transfer" else "transactions"
        reverted = auth_client.patch(f"/{door}/{last.id}", data={
            "status_id": ref_cache.status_id(StatusEnum.PROJECTED),
        })
        assert reverted.status_code == 200, reverted.data[:400]
        due = [*_WEEKS[:2], _WEEKS[3]]
        assert _to_pay(gym, _FEB_3) == due

        assert _ended(auth_client, gym, _FEB_3, name="Climbing") == due


@pytest.mark.usefixtures("seed_periods")
class TestAnEndTypedWhileItIsArchived:
    """The gym's four $50.00s, then $200.00 every paycheck from Mar 1, archived on Feb 3.

    No bill is due while it is archived, and the end typed is still its owner's word.
    """

    @pytest.fixture(name="gym", params=["bill", "transfer"])
    def _gym(self, request, auth_client, seed_user):
        """The gym, archived."""
        gym = _put_on_paychecks(auth_client, seed_user, request.param)
        with _later(auth_client, _FEB_3):
            _repriced(_row_of(gym, _FEB_21), Decimal("45.00"))
            _pressed(auth_client, gym, "archive")
        return gym

    def test_it_stops_what_it_would_have(self, auth_client, gym):
        """"Ends Feb 18": the list names Feb 28's, and unarchived, only that one is gone.

        Feb 21's $45.00 is one its owner typed over, so it stays, and nothing asks about it.
        Taking the end away before the unarchive does not bring Feb 28's back, as on a bill
        that is not archived.  Mar 13's, which the schedule dates, waits for the unarchive:
        it is the same row.
        """
        with _later(auth_client, _FEB_3):
            held = rows_by_place(gym, BalanceContext.build(gym.user_id))[5].id
            typed = _ends(date(2026, 2, 18))
            listed = listed_by(auth_client, gym, **typed)
            assert "Feb 28, 2026 ($50.00)" in listed.text
            assert "You changed" not in listed.text
            assert [one.due_after for one in listed.dates] == [_FEB_7, _FEB_14, _FEB_21]

            _saved(auth_client, gym, **typed)
            _saved(auth_client, gym, **_NEVER)
            _pressed(auth_client, gym, "unarchive")

            assert _to_pay(gym, _FEB_3)[:4] == [
                *_WEEKS[:2], (_FEB_21, Decimal("45.00")),
                (_MAR_13, Decimal("200.00")),
            ]
            assert _row_of(gym, _MAR_13).id == held

    def test_a_save_that_leaves_the_end_alone(self, auth_client, gym):
        """A rename drops none of them."""
        with _later(auth_client, _FEB_3):
            _saved(auth_client, gym, name="Climbing")
            _pressed(auth_client, gym, "unarchive")

            assert [day for day, _amount in _to_pay(gym, _FEB_3)[:4]] == [
                day for day, _amount in _WEEKS
            ]


@pytest.mark.usefixtures("seed_periods")
@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestOneAnEndLeaves:
    """An end typed before an older bill, which something else about that bill keeps."""

    @pytest.mark.parametrize("archived", [False, True])
    def test_a_note(self, auth_client, seed_user, kind, archived):
        """"Ends Feb 20", a note on Feb 28's: it stays and Feb 21's goes."""
        gym = _put_on_paychecks(auth_client, seed_user, kind)
        with _later(auth_client, _FEB_3):
            _note(_row_of(gym, _FEB_28), "ask for the student price")

            _ended_on(auth_client, gym, date(2026, 2, 20), archived=archived)

            assert _to_pay(gym, _FEB_3) == [*_WEEKS[:2], _WEEKS[3]]

    def test_one_its_owner_deleted(self, auth_client, seed_user, kind):
        """Feb 28's deleted by hand and then "ends Feb 20": it is still there, deleted."""
        gym = _put_on_paychecks(auth_client, seed_user, kind)
        with _later(auth_client, _FEB_3):
            last = _row_of(gym, _FEB_28)
            _delete(auth_client, last)

            assert _ended(auth_client, gym, _FEB_3, **_ends(date(2026, 2, 20))) == _WEEKS[:2]

            assert db.session.get(type(last), last.id).is_deleted is True

    @pytest.mark.parametrize("answer, left", [
        ("use", _WEEKS[:2]), ("keep", [*_WEEKS[:2], (_FEB_28, Decimal("45.00"))]),
    ])
    def test_one_typed_over_is_asked_about_once(
        self, auth_client, seed_user, kind, answer, left,
    ):
        """Feb 28's typed as $45.00: "ends Feb 20" asks, and "ends Feb 19" does not again."""
        gym = _put_on_paychecks(auth_client, seed_user, kind)
        with _later(auth_client, _FEB_3):
            last = _row_of(gym, _FEB_28)
            _repriced(last, Decimal("45.00"))

            _answered(
                auth_client, gym, {f"conflict_decision_{last.id}": answer},
                **_ends(date(2026, 2, 20)),
            )
            assert _to_pay(gym, _FEB_3) == left

            assert _ended(auth_client, gym, _FEB_3, **_ends(date(2026, 2, 19))) == left


@pytest.mark.parametrize("archived", [False, True])
def test_one_left_over_from_a_paycheck_that_has_ended(
    auth_client, seed_user, seed_periods, archived,
):
    """$50.00 a week from Jan 23, today Feb 14: "ends Jan 25" leaves Jan 30's (ruling#4960).

    Its owner put it in Feb 13's paycheck and followed the template, so it sits in one still
    open, and the paycheck that funded it ended Feb 12.  Feb 6's never left that paycheck and
    stays too.  Feb 13's is the open paycheck's own, and goes.
    """
    bill = _made(seed_user, "bill", _EVERY_WEEK, date(2026, 1, 23), "50.00")
    with _later(auth_client, _FEB_14):
        _pay(auth_client, _row_of(bill, date(2026, 1, 23)))
        row = _put_and_followed(auth_client, bill, seed_periods[3], amount="60.00")
        assert (row.is_override, row.pay_period_id) == (False, seed_periods[3].id)
        _saved(
            auth_client, bill, starts_on="2026-03-13", next_due_taken_by="5",
            **_repeats(RecurrenceUnitEnum.PERIOD),
        )
        left = [date(2026, 1, 23), date(2026, 1, 30), date(2026, 2, 6)]
        assert _live_dates(bill)[:5] == [*left, date(2026, 2, 13), _MAR_13]

        _ended_on(auth_client, bill, date(2026, 1, 25), archived=archived)

        assert _live_dates(bill) == left


@pytest.mark.usefixtures("seed_periods")
def test_one_kept_on_its_old_account_and_handed_back(auth_client, seed_user):
    """The gym moved to Savings, Feb 28's $45.00 kept on Checking: "ends Feb 20" asks.

    Followed, it goes.  It held its place on Checking only while the schedule kept it.
    """
    gym = _put_on_paychecks(auth_client, seed_user, "bill")
    savings = _savings(seed_user)
    with _later(auth_client, _FEB_3):
        last = _row_of(gym, _FEB_28)
        _repriced(last, Decimal("45.00"))
        _answered(
            auth_client, gym, {f"conflict_account_{last.id}": "keep"},
            account_id=str(savings.id),
        )
        assert _row_of(gym, _FEB_28).account_id == seed_user["account"].id

        _answered(auth_client, gym, _follow(last), **_ends(date(2026, 2, 20)))

        assert _to_pay(gym, _FEB_3) == _WEEKS[:2]


@pytest.mark.usefixtures("seed_periods")
class TestALoansPayoff:
    """A $200,000.00 mortgage due the 25th, its day moved to the 10th on Mar 20.

    January and February are paid; March's is still Mar 25's, and April's is Apr 10's.
    """

    @pytest.fixture(name="on_mar_20", autouse=True)
    def _on_mar_20(self):
        """Today is Mar 20, before anyone signs in."""
        with _held_at(_MAR_20):
            yield

    def test_one_planned_and_then_undone(self, auth_client, seed_user):
        """$210,000.00 planned for Mar 21 pays it off; that payment is then deleted.

        April's and May's go and come back.  March's stays throughout, the same row, and the
        loan paid off owes nothing with it still planned.
        """
        loan = _loan(seed_user, date(2025, 12, 10), 25)
        own = _own_payment(seed_user, loan)
        for day in (date(2026, 1, 25), date(2026, 2, 25)):
            _pay(auth_client, _row_of(own, day))
        _set_payment_day(auth_client, loan, 10)
        before = _to_pay(own, _MAR_20)
        assert [day for day, _amount in before] == [_MAR_25, _APR_10, _MAY_10]
        march = _row_of(own, _MAR_25).id
        payoff = create_transfer(
            seed_user, seed_user["account"], loan,
            db.session.query(PayPeriod).filter_by(start_date=_MAR_13).one(),
            amount=Decimal("210000.00"), due_date=date(2026, 3, 21),
        )
        db.session.commit()

        assert _ended(auth_client, own, _MAR_20, name="House") == before[:1]
        assert balance_at(
            loan, BalanceContext.build(seed_user["user"].id, as_of=_MAR_20), _APR_10,
        ) == Decimal("0.00")

        assert auth_client.delete(f"/transfers/instance/{payoff.id}").status_code == 200
        _saved(auth_client, own, name="Mortgage")
        assert _to_pay(own, _MAR_20) == before
        assert _row_of(own, _MAR_25).id == march
