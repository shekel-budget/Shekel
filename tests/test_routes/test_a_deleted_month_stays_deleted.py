"""
Shekel Budget App -- a month its owner deleted stays deleted, until it is brought back

Step#5217, its task#7222.  A month deleted from a repeating item is a record on the item
(:mod:`app.services.deleted_occurrences`), so nothing the owner does to the item or to their
paychecks plans it again but the one act that brings it back
(:mod:`app.services.deleted_month_return`).

**The failing controls**, measured on the code before this, where a deletion was a hidden row:
the item archived and brought back owed May's again (finding#1567), and so did paychecks removed
and added back (finding#6270).

The gym is $50.00 on the 10th from Jan 10, January's and February's paid.  Today is Mar 15 and
May's is deleted, unless a case says otherwise, so $450.00 is still to pay by December.  Paydays
are every second Friday from Jan 2, 2026, the last paycheck ending Dec 31.  Every press and save
goes through the page's own form, and every figure is worked by hand.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import RecurrenceUnitEnum
from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.services import carry_forward_service
from app.services.balance_at import BalanceContext
from app.services.deleted_month_return import bring_back
from app.services.obligations_aggregator import template_monthly_or_none
from app.services.row_valuation import settled_figure
from tests._definition_edits import delete_by_its_popover, save_edit
from tests._empty import EMPTY_LIST
from tests._events import all_events, bought
from tests._held_clock import signed_in_on
from tests._recurring_items import dates_by_place, every_row_of, recurring_item, row_answering
from tests._test_helpers import (
    month_brought_back,
    months_offered,
    rebuild_calendar,
    resolved_amount,
)
from tests.oracles.recurrence_baseline import MONTHLY, WEEKLY
from tests.test_routes.test_a_change_of_rhythm import _repeats
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _each, _on, _to_pay
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_account_change_has_a_start import (
    _add_paychecks,
    _remove_the_later_paychecks,
)
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_an_archived_item_brought_back import _press
from tests.test_routes.test_an_orphan_is_judged_by_its_own_day import _open_books_directly
from tests.test_routes.test_what_came_due_while_archived import _groceries

_JAN_10 = date(2026, 1, 10)
_MAR_10 = date(2026, 3, 10)
_MAR_15 = date(2026, 3, 15)
_MAY_10 = date(2026, 5, 10)
_DEC_10 = date(2026, 12, 10)
_FIFTY = Decimal("50.00")

#: What is owed with May's deleted: March, April, and June to December, $450.00.
_WITHOUT_MAY = _each(_on(10, 3, 4, 6, 7, 8, 9, 10, 11, 12), _FIFTY)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """What repeats: a bill, or a transfer to savings."""
    return request.param


@pytest.fixture(name="gym")
def _gym(auth_client, seed_user, kind):
    """The gym, January's and February's paid and May's deleted.  Today is Mar 15."""
    rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
    gym = recurring_item(seed_user, kind, MONTHLY, _JAN_10, "50.00")
    with signed_in_on(auth_client, _MAR_15):
        for month in (1, 2):
            _pay(auth_client, row_answering(gym, date(2026, month, 10)))
        delete_by_its_popover(auth_client, row_answering(gym, _MAY_10))
        yield gym


def _days(definition, today):
    """The dates still to be paid."""
    return [day for day, _amount in _to_pay(definition, today)]


def _monthly(definition, today):
    """What it counts for in the total of a month's bills, ``None`` once it has ended."""
    return template_monthly_or_none(
        [definition], BalanceContext.build(definition.user_id, today),
    )[definition]


class TestItStaysDeleted:
    """Through each act that used to plan it again, and then it comes back."""

    def test_as_deleted(self, gym):
        """May's row is gone, $450.00 is owed, and May 10 is offered; brought back, $500.00."""
        assert _to_pay(gym, _MAR_15) == _WITHOUT_MAY
        assert 5 not in dates_by_place(gym)
        assert list(months_offered(gym)) == [_MAY_10]

        month_brought_back(gym, _MAY_10)

        assert _to_pay(gym, _MAR_15) == sorted([*_WITHOUT_MAY, (_MAY_10, _FIFTY)])
        assert dates_by_place(gym)[5] == _MAY_10
        assert not months_offered(gym)

    def test_the_day_changed(self, auth_client, gym):
        """Moved to the 12th from April's: no May 12, and back it is May 12's, the 5th still."""
        save_edit(auth_client, gym, starts_on="2026-04-12", next_due_taken_by="4")
        assert _days(gym, _MAR_15) == [_MAR_10, *_on(12, 4, 6, 7, 8, 9, 10, 11, 12)]

        month_brought_back(gym, date(2026, 5, 12))

        assert _days(gym, _MAR_15) == [_MAR_10, *_on(12, 4, 5, 6, 7, 8, 9, 10, 11, 12)]
        assert dates_by_place(gym)[5] == date(2026, 5, 12)

    def test_the_price_changed(self, auth_client, gym):
        """Made $60.00: no May 10, and back it is $60.00, not the $50.00 it was deleted at."""
        save_edit(auth_client, gym, amount="60.00")
        assert _days(gym, _MAR_15) == [day for day, _amount in _WITHOUT_MAY]

        month_brought_back(gym, _MAY_10)

        assert dict(_to_pay(gym, _MAR_15))[_MAY_10] == Decimal("60.00")

    def test_archived_and_brought_back_the_same_day(self, auth_client, gym):
        """finding#1567: the archive hid nine rows, and nine come back."""
        _press(auth_client, gym, "archive")
        assert not months_offered(gym), "an archived item owes nothing, so none is offered"
        _press(auth_client, gym, "unarchive")
        assert _to_pay(gym, _MAR_15) == _WITHOUT_MAY

        month_brought_back(gym, _MAY_10)

        assert (_MAY_10, _FIFTY) in _to_pay(gym, _MAR_15)

    def test_archived_over_the_summer(self, auth_client, gym):
        """September's deleted too, back on Jul 20: March's, August's and October's on.

        May's came due while the gym was archived, so it is not owed and not offered.
        """
        delete_by_its_popover(auth_client, row_answering(gym, date(2026, 9, 10)))
        _press(auth_client, gym, "archive")

        with signed_in_on(auth_client, date(2026, 7, 20)):
            _press(auth_client, gym, "unarchive")

            assert _days(gym, date(2026, 7, 20)) == _on(10, 3, 8, 10, 11, 12)
            assert list(months_offered(gym)) == [date(2026, 9, 10)]

    def test_its_paycheck_removed_and_added_back(self, auth_client, gym):
        """finding#6270: every paycheck after Apr 24's removed, and 17 added back."""
        _remove_the_later_paychecks(auth_client, date(2026, 4, 24))
        _add_paychecks(auth_client, 17)
        assert _to_pay(gym, _MAR_15) == _WITHOUT_MAY

        month_brought_back(gym, _MAY_10)

        assert (_MAY_10, _FIFTY) in _to_pay(gym, _MAR_15)

    def test_brought_back_while_its_paycheck_is_removed(self, auth_client, gym):
        """December's: no paycheck holds it yet, so it is owed once one does."""
        delete_by_its_popover(auth_client, row_answering(gym, _DEC_10))
        _remove_the_later_paychecks(auth_client, date(2026, 11, 6))

        month_brought_back(gym, _DEC_10)

        assert _DEC_10 not in _days(gym, _MAR_15)
        _add_paychecks(auth_client, 3)
        assert _days(gym, _MAR_15)[-1] == _DEC_10

    def test_another_rhythm_and_back(self, auth_client, gym):
        """Every other week from Apr 11 has no May 10; monthly again from Apr 10, May's is out.

        It is the deleted one the page offers again then, and not before.
        """
        save_edit(
            auth_client, gym, starts_on="2026-04-11", next_due_taken_by="4",
            **_repeats(RecurrenceUnitEnum.WEEK, 2),
        )
        assert _days(gym, _MAR_15)[:5] == [
            _MAR_10, date(2026, 4, 11), date(2026, 4, 25), date(2026, 5, 9),
            date(2026, 5, 23),
        ]
        assert not months_offered(gym)

        save_edit(
            auth_client, gym, starts_on="2026-04-10", next_due_taken_by="4",
            **_repeats(RecurrenceUnitEnum.MONTH),
        )

        assert _days(gym, _MAR_15) == [day for day, _amount in _WITHOUT_MAY]
        assert list(months_offered(gym)) == [_MAY_10]

    @pytest.mark.parametrize("day", ["2026-05-10", "2026-05-11"])
    def test_a_day_after_it_and_a_later_archive(self, auth_client, gym, day):
        """Archived and back on its own day and on the next: it is deleted, whatever is owed."""
        with signed_in_on(auth_client, date.fromisoformat(day)):
            _press(auth_client, gym, "archive")
            _press(auth_client, gym, "unarchive")

            assert _to_pay(gym, date.fromisoformat(day)) == _WITHOUT_MAY


class TestAnEndAfterSoManyTimes:
    """A deleted month is one of the times."""

    def test_the_last_one_deleted(self, auth_client, seed_user, kind):
        """12 times with December's deleted ends in November: no 13th is planned for it.

        Its paychecks run to Jun 17, 2027, so a bill after December would be planned in one.
        """
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 38, 14)
        gym = recurring_item(seed_user, kind, MONTHLY, _JAN_10, "50.00")
        with signed_in_on(auth_client, _MAR_15):
            save_edit(
                auth_client, gym, recurrence_end_mode="after_occurrences",
                max_occurrences="12",
            )
            delete_by_its_popover(auth_client, row_answering(gym, _DEC_10))
            save_edit(auth_client, gym, amount="60.00")
            assert _days(gym, _MAR_15)[-1] == date(2026, 11, 10)
            # So it is a bill of each month until November's, and of none after it.
            assert _monthly(gym, date(2026, 11, 5)) == Decimal("60.00")
            assert _monthly(gym, date(2026, 11, 15)) is None

            month_brought_back(gym, _DEC_10)

            assert _days(gym, _MAR_15)[-1] == _DEC_10


class TestAScheduleTakenOffAndGivenBack:
    """A transfer's alone: a bill's edit form keeps its repeat."""

    @pytest.mark.parametrize("kind", ["transfer"])
    def test_the_month_is_known_by_its_date(self, auth_client, gym):
        """Repeating no more and then monthly again from Apr 10: May's is still deleted."""
        save_edit(auth_client, gym, recurrence_unit="")
        assert gym.recurrence_rule is None
        assert [
            (one.place_in_line, one.occurs_on) for one in gym.deleted_occurrences
        ] == [(None, _MAY_10)]

        save_edit(
            auth_client, gym, starts_on="2026-04-10", **_repeats(RecurrenceUnitEnum.MONTH),
        )

        assert _MAY_10 not in _days(gym, _MAR_15)
        assert date(2026, 6, 10) in _days(gym, _MAR_15)
        assert list(months_offered(gym)) == [_MAY_10]

    @pytest.mark.parametrize("kind", ["transfer"])
    def test_one_given_up_by_an_archive_is_forgotten(self, auth_client, gym):
        """Away Mar 15 to Jul 20, May's is not owed either way, so it has no date to be known
        by.
        """
        _press(auth_client, gym, "archive")
        with signed_in_on(auth_client, date(2026, 7, 20)):
            _press(auth_client, gym, "unarchive")
            assert len(gym.deleted_occurrences) == 1

            save_edit(auth_client, gym, recurrence_unit="")

        assert gym.recurrence_rule is None
        assert gym.deleted_occurrences == EMPTY_LIST


class TestWhatComesBack:
    """That one month, unpaid, at the item's amount, and nothing else."""

    def test_one_that_was_paid(self, auth_client, gym):
        """February's paid $50.00 deleted: its payment goes, and back it is owed, unpaid."""
        assert len(all_events()) == 2
        delete_by_its_popover(auth_client, row_answering(gym, date(2026, 2, 10)))
        (january,) = all_events()

        month_brought_back(gym, date(2026, 2, 10))

        assert (date(2026, 2, 10), _FIFTY) in _to_pay(gym, _MAR_15)
        assert all_events() == (january,)

    def test_one_whose_paycheck_has_ended(self, auth_client, gym):
        """March's deleted, and brought back on Apr 20: $50.00 due Mar 10 is overdue."""
        delete_by_its_popover(auth_client, row_answering(gym, _MAR_10))

        with signed_in_on(auth_client, date(2026, 4, 20)):
            month_brought_back(gym, _MAR_10)

            assert _to_pay(gym, date(2026, 4, 20))[0] == (_MAR_10, _FIFTY)

    def test_the_paychecks_other_missing_row_is_left_out(self, auth_client, seed_user, kind):
        """Two weekly ones in a paycheck, neither with a row, one of them deleted: one is back.

        A row can be missing with nothing deleted: a paycheck that had ended when its item was
        given an earlier start gets none.
        """
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        weekly = recurring_item(seed_user, kind, WEEKLY, date(2026, 1, 5), "50.00")
        with signed_in_on(auth_client, _MAR_15):
            delete_by_its_popover(auth_client, row_answering(weekly, date(2026, 1, 5)))
            db.session.delete(row_answering(weekly, date(2026, 1, 12)))
            db.session.commit()

            month_brought_back(weekly, date(2026, 1, 5))

            assert _days(weekly, _MAR_15)[:2] == [date(2026, 1, 5), date(2026, 1, 19)]


class TestWhatCannotComeBack:
    """Asked all the same, by a page left open: nothing changes, and it says why."""

    def _refused(self, definition, record_id):
        """The sentence a press on *record_id* is refused with."""
        before = dates_by_place(definition)
        with pytest.raises(ValidationError) as refused:
            bring_back(definition, record_id, BalanceContext.build(definition.user_id))
        db.session.rollback()
        assert dates_by_place(definition) == before
        assert record_id in {one.id for one in definition.deleted_occurrences}
        return str(refused.value)

    def test_an_archived_items(self, auth_client, gym):
        """The item comes back first."""
        record_id = months_offered(gym)[_MAY_10]
        _press(auth_client, gym, "archive")

        assert "Rent is archived" in self._refused(gym, record_id)

    def test_one_its_schedule_has_no_more(self, auth_client, gym):
        """Ended Apr 30: May 10 is past the end."""
        record_id = months_offered(gym)[_MAY_10]
        save_edit(auth_client, gym, recurrence_end_mode="on_date", end_date="2026-04-30")

        assert not months_offered(gym)
        assert "no longer due on that date" in self._refused(gym, record_id)

    def test_one_inside_an_opening_balance(self, auth_client, seed_user, gym):
        """February's paid $50.00 deleted, and checking opened again on Feb 28 without it."""
        delete_by_its_popover(auth_client, row_answering(gym, date(2026, 2, 10)))
        record_id = months_offered(gym)[date(2026, 2, 10)]
        _open_books_directly(seed_user["account"], date(2026, 2, 28))
        db.session.commit()

        assert list(months_offered(gym)) == [_MAY_10]
        assert (
            "opening balance already includes Rent on Feb 10, 2026"
            in self._refused(gym, record_id)
        )

    def test_one_already_back_and_another_items(self, auth_client, seed_user, gym):
        """A second press, and a record of another item's: neither is this item's deletion."""
        record_id = months_offered(gym)[_MAY_10]
        other = recurring_item(seed_user, "bill", MONTHLY, _JAN_10, "20.00", name="Water")
        delete_by_its_popover(auth_client, row_answering(other, _MAY_10))
        month_brought_back(gym, _MAY_10)

        for one in (record_id, months_offered(other)[_MAY_10]):
            with pytest.raises(NotFoundError):
                bring_back(gym, one, BalanceContext.build(gym.user_id))


class TestOneTheArchiveLeavesDeleted:
    """A month an opening balance holds when its item is brought back (ruling#531)."""

    def test_it_is_a_month_deleted(self, auth_client, seed_user, kind):
        """A gym from Mar 10: checking opened on Mar 31 meanwhile, and then again on Feb 28.

        March's $50.00 is not owed on Apr 1, and not once checking opens before it: it is
        offered then.
        """
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        gym = recurring_item(seed_user, kind, MONTHLY, _MAR_10, "50.00")
        with signed_in_on(auth_client, _MAR_15):
            _press(auth_client, gym, "archive")
        _open_books_directly(seed_user["account"], date(2026, 3, 31))
        db.session.commit()

        with signed_in_on(auth_client, date(2026, 4, 1)):
            page = _press(auth_client, gym, "unarchive")
            assert "Mar 10" in page or "2026-03-10" in page
            assert not [row for row in every_row_of(gym).values() if row.is_deleted]
            assert _MAR_10 not in months_offered(gym)

            _open_books_directly(seed_user["account"], date(2026, 2, 28))
            db.session.commit()
            save_edit(auth_client, gym, amount="60.00")

            assert _MAR_10 not in _days(gym, date(2026, 4, 1))
            assert list(months_offered(gym)) == [_MAR_10]


class TestMoneyRolledIntoIt:
    """Groceries, $500.00 a paycheck: $460.00 spent on Mar 13's, and $40.00 rolled forward."""

    def test_it_does_not_come_back(self, auth_client, seed_user):
        """Mar 27's $540.00 deleted and back is $500.00; Mar 13's stays paid at $460.00."""
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        groceries = _groceries(seed_user, date(2026, 3, 13))
        with signed_in_on(auth_client, date(2026, 3, 28)):
            spent, into = (
                row_answering(groceries, date(2026, 3, day)) for day in (13, 27)
            )
            bought(spent, Decimal("460.00"), date(2026, 3, 14), description="Kroger")
            db.session.commit()
            carry_forward_service.carry_forward_unpaid(
                spent.pay_period_id, into.pay_period_id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()
            assert resolved_amount(into) == Decimal("540.00")

            delete_by_its_popover(auth_client, into)
            assert row_answering(groceries, date(2026, 3, 13)).rolled_into_id is None
            month_brought_back(groceries, date(2026, 3, 27))

            assert resolved_amount(row_answering(groceries, date(2026, 3, 27))) == Decimal(
                "500.00",
            )
            assert settled_figure(row_answering(groceries, date(2026, 3, 13))) == Decimal("460.00")

    @pytest.mark.parametrize("typed", ["nothing", "20.00", "500.00"])
    def test_carried_beside_it_and_typed_over(self, auth_client, seed_user, typed):
        """Mar 27's deleted first, so the $40.00 is on a row of its own: Mar 27's comes back beside
        it.

        $500.00 is planned beside $40.00, $60.00 or $540.00, by what is typed on that row, and
        still is once the item is archived and brought back.  Where anything had been typed,
        Mar 27's was said to be back and was not planned, until the review of step#5217.
        """
        rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
        groceries = _groceries(seed_user, date(2026, 3, 13))
        with signed_in_on(auth_client, date(2026, 3, 28)):
            spent, into = (
                row_answering(groceries, date(2026, 3, day)) for day in (13, 27)
            )
            paycheck = into.pay_period_id
            bought(spent, Decimal("460.00"), date(2026, 3, 14), description="Kroger")
            db.session.commit()
            delete_by_its_popover(auth_client, into)
            carry_forward_service.carry_forward_unpaid(
                spent.pay_period_id, paycheck, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()
            (carried,) = _planned_in(groceries, paycheck)
            assert resolved_amount(carried) == Decimal("40.00")
            if typed != "nothing":
                _type_over(auth_client, carried, typed)
            beside = Decimal("40.00") + (0 if typed == "nothing" else Decimal(typed))
            assert resolved_amount(carried) == beside

            month_brought_back(groceries, date(2026, 3, 27))

            assert _amounts_in(groceries, paycheck) == sorted([beside, Decimal("500.00")])
            for button in ("archive", "unarchive"):
                _press(auth_client, groceries, button)
            assert _amounts_in(groceries, paycheck) == sorted([beside, Decimal("500.00")])


def _planned_in(definition, paycheck):
    """The rows of *definition* in one paycheck."""
    db.session.expire_all()
    return [row for row in every_row_of(definition).values() if row.pay_period_id == paycheck]


def _amounts_in(definition, paycheck):
    """What each of them plans, the least first."""
    return sorted(resolved_amount(row) for row in _planned_in(definition, paycheck))
