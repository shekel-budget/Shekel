"""
Shekel Budget App -- a schedule added to a definition takes the rows on its dates into its line

Step#5216, its task#5768 (decided on the card in "What a row with no place answers, and a
cleared schedule's rows").  A one-off's row and a cleared schedule's survivor hold no place in
a line and answer their date (rulings **R-BAL25**, **R-BAL94**).  A schedule added to the
definition that names that date takes the row into its line: the save writes the place onto
it, whatever its state, so a later re-dating (task#5689) carries it with its place rather than
owing its occurrence again.

Every save posts what its form renders.  A bill's schedule is cleared by no door (ruling
**R-BAL23**), so a bill's is cleared the way ``clear_the_schedule`` states the app leaves it,
and a transfer's through its edit page.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transaction_service, transfer_service
from tests._definition_edits import save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    monthly_bill,
    monthly_transfer,
    price_read_at,
    row_answering,
)
from tests._test_helpers import (
    cadence_payload,
    clear_the_schedule,
    months_deleted,
    one_off_row_of,
    rebuild_calendar,
    repriced_by_the_owner,
    transfer_repriced_by_the_owner,
)

_FEB_1 = date(2026, 2, 1)
_FEB_26 = date(2026, 2, 26)
_MAR_1 = date(2026, 3, 1)
_APR_1 = date(2026, 4, 1)
_MAY_1 = date(2026, 5, 1)


def _day_of(row):
    """The date of its schedule *row* answers, or the day it is due where it answers none.

    A bill's row is one somebody added once its schedule is cleared (task#8006), and a
    transfer's keeps the date it answered.
    """
    return row.due_date if row.occurs_on is None else row.occurs_on


def _rows(template):
    """Every row of *template*, live or deleted, in date order."""
    if isinstance(template, TransferTemplate):
        query = db.session.query(Transfer).filter_by(transfer_template_id=template.id)
    else:
        query = db.session.query(Transaction).filter_by(template_id=template.id)
    return sorted(query, key=lambda row: (_day_of(row), row.is_deleted))


def _line(template):
    """``(date, place, deleted)`` for every row of *template*, in date order."""
    return [(_day_of(row), row.place_in_line, row.is_deleted) for row in _rows(template)]


class TestAOneOffGivenASchedule:
    """The card's first worked case: car registration made yearly on its own date."""

    @pytest.fixture(name="on_feb_10_2027", autouse=True)
    def _on_feb_10_2027(self):
        """Today is Feb 10 2027, held before the owner signs in."""
        with held_at(date(2027, 2, 10)):
            yield

    @pytest.fixture(name="registration")
    def _registration(self, seed_user):
        """A one-off $120.00 due Mar 1 2027, with a note.

        Paydays every 14 days from Jan 1 2027, forty of them, so Mar 1 2027 falls in
        Feb 26's paycheck and the schedule reaches Mar 1 2028.
        """
        periods = rebuild_calendar(seed_user["user"].id, date(2027, 1, 1), 40, 14)
        row = one_off_row_of(
            periods[4], name="Car registration", amount=Decimal("120.00"),
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            category_id=seed_user["categories"]["Rent"].id,
            due_date=date(2027, 3, 1),
        )
        row.notes = "Plates renewed online"
        db.session.commit()
        return row

    def test_its_row_holds_the_first_place_and_is_owed_once(
        self, auth_client, registration,
    ):
        """Made yearly from Mar 1 2027: the noted row is the first year's bill, place 1.

        Before task#5768 the row stayed the first year's bill by its date and held no
        place; a re-dating would then have owed Mar 1 2027 again beside it.  The second
        year is a new row at place 2.
        """
        template = registration.template
        save_edit(auth_client, template, **cadence_payload(
            unit=RecurrenceUnitEnum.YEAR, starts_on=date(2027, 3, 1),
        ))

        rows = _rows(template)
        assert _line(template) == [
            (date(2027, 3, 1), 1, False), (date(2028, 3, 1), 2, False),
        ]
        assert rows[0].id == registration.id
        assert rows[0].notes == "Plates renewed online"
        # $120.00 once a year: the first year's bill is the one row, at the price
        # its definition states.
        assert price_read_at(rows[0], date(2027, 2, 10)) == Decimal("120.00")


def _paying(seed_user, kind):
    """A $50.00 monthly *kind* on the 1st from Feb 1: places 1 to 4 for Feb to May."""
    if kind == "transfer":
        return monthly_transfer(seed_user, empty_savings(seed_user), _FEB_1, price="50.00")
    return monthly_bill(seed_user, seed_user["account"], _FEB_1, price="50.00")


def _paid(row):
    """Mark *row* Paid through its table's settle verb."""
    if isinstance(row, Transfer):
        transfer_service.settle_transfer(row.id, row.user_id)
    else:
        transaction_service.settle_transaction(row)
    db.session.commit()


def _deleted(row):
    """Delete *row*, one month of a repeating item, the way its table's delete door does."""
    if isinstance(row, Transfer):
        transfer_service.delete_a_month(row.id, row.user_id)
    else:
        transaction_service.delete_transaction(row, row.user_id)
    db.session.commit()


def _repriced(row, figure):
    """Re-price *row* by hand, as its table's edit door does."""
    if isinstance(row, Transfer):
        transfer_repriced_by_the_owner(row, figure)
    else:
        repriced_by_the_owner(row, figure)
    db.session.commit()


def _cleared(client, template):
    """Clear *template*'s schedule: a transfer's through its page, a bill's as the app does."""
    if isinstance(template, TransferTemplate):
        save_edit(client, template, recurrence_unit="")
    else:
        clear_the_schedule(template)
        db.session.commit()
    assert template.recurrence_rule is None
    assert all(row.place_in_line is None for row in _rows(template))


def _added_again(client, template, starts_on, **typed):
    """Add a monthly schedule from *starts_on* through the edit page, *typed* beside it."""
    save_edit(client, template, **typed, **cadence_payload(
        unit=RecurrenceUnitEnum.MONTH, starts_on=starts_on,
    ))
    assert template.recurrence_rule is not None


@pytest.mark.parametrize("kind", ["transfer", "bill"])
@pytest.mark.usefixtures("seed_periods")
class TestAClearedScheduleAddedAgain:
    """The card's second worked case: a gym membership cleared and added again.

    Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27 and every 14 days to May 8; today is
    Feb 26, inside Feb 13's paycheck.  $50.00 is due the 1st from Feb 1: Feb 1 is paid,
    and Mar 1 is paid early.  The clear leaves both paid rows (a transfer's page sweeps
    away the unpaid ones, a bill keeps them), and none holds a place.
    """

    @pytest.fixture(name="on_feb_26", autouse=True)
    def _on_feb_26(self):
        """Today is Feb 26, held before the owner signs in."""
        with held_at(_FEB_26):
            yield

    @pytest.fixture(name="gym")
    def _gym(self, seed_user, kind):
        """The membership, Feb 1 and Mar 1 paid."""
        template = _paying(seed_user, kind)
        _paid(row_answering(template, _FEB_1))
        _paid(row_answering(template, _MAR_1))
        return template

    def test_from_mar_1_the_paid_row_is_marchs_place_and_april_is_owed(
        self, auth_client, gym,
    ):
        """Added again from Mar 1: the paid Mar 1 row is place 1, April place 2.

        March is not owed twice, and April, once.  Feb 1 is before the new line and
        holds no place.
        """
        paid_march = row_answering(gym, _MAR_1).id
        _cleared(auth_client, gym)
        _added_again(auth_client, gym, _MAR_1)

        assert _line(gym) == [
            (_FEB_1, None, False), (_MAR_1, 1, False),
            (_APR_1, 2, False), (_MAY_1, 3, False),
        ]
        march = row_answering(gym, _MAR_1)
        assert march.id == paid_march
        assert march.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert price_read_at(row_answering(gym, _APR_1), _FEB_26) == Decimal("50.00")

    def test_from_feb_1_the_paid_row_of_an_ended_paycheck_is_the_first_place(
        self, auth_client, gym,
    ):
        """Added again from Feb 1: Feb 1's paid row, in Jan 30's ended paycheck, is place 1.

        The save writes from today on, so it can write no row into Jan 30's paycheck,
        and the line is the line all the same: the row answers Feb 1 by its date, and
        holds Feb 1's place.
        """
        _cleared(auth_client, gym)
        _added_again(auth_client, gym, _FEB_1)

        assert _line(gym) == [
            (_FEB_1, 1, False), (_MAR_1, 2, False),
            (_APR_1, 3, False), (_MAY_1, 4, False),
        ]

    def test_a_deleted_and_a_repriced_occurrence_keep_their_state_and_take_their_place(
        self, auth_client, gym,
    ):
        """April deleted and May re-priced to $65.00 before the clear: each takes its place.

        A row the line names takes its place, and so does a month the item remembers as
        deleted: April is not owed again, and May keeps the owner's $65.00.
        """
        _deleted(row_answering(gym, _APR_1))
        _repriced(row_answering(gym, _MAY_1), "65.00")
        _cleared(auth_client, gym)
        _added_again(auth_client, gym, _MAR_1)

        assert _line(gym) == [
            (_FEB_1, None, False), (_MAR_1, 1, False), (_MAY_1, 3, False),
        ]
        assert months_deleted(gym) == [(2, None)]
        may = row_answering(gym, _MAY_1)
        assert may.is_override is True
        assert price_read_at(may, _FEB_26) == Decimal("65.00")
