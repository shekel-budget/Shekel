"""
Shekel Budget App -- the day a repeating row's repeat gave it, and what never changes it

Plan step **credit_card:CC-6**, its task#5092 (**ruling#5109**: "Each repeating
bill and transfer saves the day its schedule first gave it, and later edits never change
that").  An edit overwrites the repeat that placed a row and a card moves its due date, so
the day that says which paycheck funded it is saved on the row.

One thing does change it since step#5216: its schedule moving the row to another date
(``test_a_bill_moved_is_judged_by_its_new_day.py``, task#6412).

Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and Feb 27; today is Feb 14.  A bill due the 5th
funded by the paycheck covering it is Jan 30's and due Feb 5; funded by the first paycheck
on or after it, Feb 13's and due Feb 13.  Every save posts what its form renders.
"""

from datetime import date

import pytest

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import definition_edit
from tests._card_terms import a_visa
from tests._definition_edits import save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    fund_from,
    monthly_bill,
    monthly_transfer,
    row_answering,
)
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _placement
from tests.test_routes.test_card_repeating_row_moved import _move
from tests._test_helpers import clear_the_schedule

_FEB_5 = date(2026, 2, 5)
_FEB_13 = date(2026, 2, 13)
_FEB_14 = date(2026, 2, 14)
_FEB_27 = date(2026, 2, 27)


@pytest.fixture(name="on_feb_14", autouse=True)
def _on_feb_14():
    """Today is Feb 14, inside Feb 13's paycheck and after Jan 30's."""
    with held_at(_FEB_14):
        yield


def _paying(seed_user, kind):
    """A monthly *kind* due the 5th, funded by the paycheck covering it."""
    if kind == "transfer":
        return monthly_transfer(seed_user, empty_savings(seed_user), _FEB_5)
    return monthly_bill(seed_user, seed_user["account"], _FEB_5)


@pytest.mark.parametrize("kind", ["transfer", "bill"])
class TestNoEditChangesIt:
    """Written once, by the repeat that wrote the row."""

    @pytest.mark.usefixtures("seed_periods")
    def test_its_funding_changed(self, auth_client, seed_user, kind):
        """Written for Feb 13; funded from its own paycheck now, it is due Feb 5."""
        paying = _paying(seed_user, kind)
        fund_from(paying, PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER)
        assert row_answering(paying, _FEB_5).first_due_on == _FEB_13

        save_edit(
            auth_client, paying,
            recurrence_placement=_placement(PeriodPlacementEnum.CONTAINING_DATE),
        )

        row = row_answering(paying, _FEB_5)
        assert (row.due_date, row.first_due_on) == (_FEB_5, _FEB_13)

    def test_its_row_moved(self, auth_client, seed_user, seed_periods, kind):
        """Moved unpaid into Feb 13's paycheck, it was still written for Jan 30's."""
        paying = _paying(seed_user, kind)

        row = _move(auth_client, row_answering(paying, _FEB_5), seed_periods[3])

        assert row.first_due_on == _FEB_5


@pytest.mark.usefixtures("seed_periods")
class TestACardDoesNotMoveIt:
    """A card dates a row from the day it came on; the day its repeat gave it stands."""

    def test_a_bill_put_on_a_card_and_taken_off(self, auth_client, seed_user):
        """Written for Feb 13 and put on the card Feb 14, it is due Feb 14 there."""
        card = a_visa(seed_user)
        bill = _paying(seed_user, "bill")
        fund_from(bill, PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER)

        save_edit(auth_client, bill, account_id=str(card.id))
        row = row_answering(bill, _FEB_5)
        assert (row.due_date, row.first_due_on) == (_FEB_14, _FEB_13)

        save_edit(auth_client, bill, account_id=str(seed_user["account"].id))
        row = row_answering(bill, _FEB_5)
        assert (row.due_date, row.first_due_on) == (_FEB_13, _FEB_13)


class TestARowNoRepeatWrote:
    """It saves none until a repeat takes it up."""

    def test_a_one_time_transfer_made_to_repeat(
        self, auth_client, seed_user, seed_periods,
    ):
        """One transfer in Feb 27's paycheck, then every month from Feb 27."""
        response = auth_client.post("/transfers", data={
            "name": "Once",
            "amount": "100.00",
            "from_account_id": seed_user["account"].id,
            "to_account_id": empty_savings(seed_user).id,
            "recurrence_unit": "",
            "start_period_id": str(seed_periods[4].id),
            "category_id": str(seed_user["categories"]["Rent"].id),
        })
        assert response.status_code == 302
        once = db.session.query(TransferTemplate).filter_by(name="Once").one()
        row = db.session.query(Transfer).filter_by(transfer_template_id=once.id).one()
        assert (row.due_date, row.occurs_on, row.first_due_on) == (_FEB_27, None, None)

        save_edit(
            auth_client, once,
            recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.MONTH)),
            recurrence_placement=_placement(PeriodPlacementEnum.CONTAINING_DATE),
            interval_n="1", starts_on=_FEB_27.isoformat(),
        )

        taken_up = row_answering(once, _FEB_27)
        assert (taken_up.id, taken_up.first_due_on) == (row.id, _FEB_27)


class TestARepeatThatStopped:
    """A left-over row whose definition no longer repeats keeps the day through later edits."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_transfer_renamed(self, auth_client, seed_user):
        """Feb 5's row stays in Jan 30's ended paycheck; the rename reaches it."""
        paying = _paying(seed_user, "transfer")
        save_edit(auth_client, paying, recurrence_unit="")
        assert paying.recurrence_rule is None

        save_edit(auth_client, paying, name="Renamed")

        row = row_answering(paying, _FEB_5)
        assert (row.name, row.first_due_on) == ("Renamed", _FEB_5)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_bills_rows_written_from_its_definition(self, seed_user):
        """No form clears a bill's repeat, so it is cleared here and the engine asked."""
        bill = _paying(seed_user, "bill")
        clear_the_schedule(bill)
        db.session.commit()

        definition_edit.propagate_to_unruled_rows(bill, refiled=False)

        assert row_answering(bill, _FEB_5).first_due_on == _FEB_5

    @pytest.mark.usefixtures("seed_periods")
    def test_a_transfer_sent_to_a_card_and_back(self, auth_client, seed_user):
        """On the card from Feb 14 it is due that day; the saved day is Feb 5 all along.

        Found by its id: with no repeat, the occurrence it answers follows its due date
        (ruling **R-BAL94**).
        """
        card = a_visa(seed_user)
        paying = _paying(seed_user, "transfer")
        savings, row_id = paying.newest_to_account_id, row_answering(paying, _FEB_5).id
        save_edit(auth_client, paying, recurrence_unit="")

        save_edit(auth_client, paying, to_account_id=str(card.id))
        row = db.session.get(Transfer, row_id)
        assert (row.due_date, row.on_card_from) == (_FEB_14, _FEB_14)
        assert row.first_due_on == _FEB_5

        save_edit(auth_client, paying, to_account_id=str(savings))
        row = db.session.get(Transfer, row_id)
        assert (row.on_card_from, row.first_due_on) == (None, _FEB_5)
