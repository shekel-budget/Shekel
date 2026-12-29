"""
Shekel Budget App -- a row with no place does not take a place another row holds

Step#5216, its task#5768.  A row with no place is given one only where its schedule's line
begins (:mod:`app.services.line_start`), and never by a pass, whatever date the schedule
names later.  The migration (``6b51949c2c1b``) left rows on
dates their schedule did not name with no place: four on the 2026-12-22 dump, one rule's
months on the 7th after its day moved to the 12th, a cancelled 7th among them.  An edit can
make the rule name such a date while the row the line placed there holds its place, and two
live rows on one place is what ``idx_transactions_template_scenario_place`` refuses.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27 and every 14 days to May 8; today is
Feb 26.  A $50.00 bill is due the 1st from Feb 1, places 1 to 4 for Feb to May.  The state
is planted as the migration leaves it and as an edit naming its date would meet it: a
cancelled row with no place on Mar 1, beside the row holding Mar 1's place 2.
"""

from datetime import date

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.status_seam import apply_status_change
from tests._held_clock import held_at
from tests._recurring_items import monthly_bill, row_answering
from tests.test_routes.test_card_repeating_row_moved import _regenerate

_FEB_1 = date(2026, 2, 1)
_MAR_1 = date(2026, 3, 1)
_APR_1 = date(2026, 4, 1)


@pytest.fixture(name="on_feb_26", autouse=True)
def _on_feb_26():
    """Today is Feb 26, inside Feb 13's paycheck."""
    with held_at(date(2026, 2, 26)):
        yield


@pytest.mark.usefixtures("seed_periods")
def test_a_row_on_a_held_places_date_keeps_answering_its_date(seed_user):
    """The cancelled Mar 1 row holds no place after a pass; the placed one keeps place 2.

    Planted from the April row: its date moved to Mar 1, its place taken away and its
    status Cancelled, the shape the migration left on the 7th.  The pass writes April
    again at its place 3, which nothing holds now.
    """
    bill = monthly_bill(seed_user, seed_user["account"], _FEB_1, price="50.00")
    leftover = row_answering(bill, _APR_1)
    leftover.occurs_on = _MAR_1
    leftover.stated_due_date = _MAR_1
    leftover.place_in_line = None
    apply_status_change(leftover, ref_cache.status_id(StatusEnum.CANCELLED))
    db.session.commit()

    assert _regenerate(bill, seed_user["scenario"].id) is None

    db.session.expire_all()
    assert db.session.get(Transaction, leftover.id).place_in_line is None
    lines = sorted(
        (row.occurs_on, row.place_in_line, row.status_id)
        for row in db.session.query(Transaction).filter_by(
            template_id=bill.id, is_deleted=False,
        )
        if row.id != leftover.id
    )
    projected = ref_cache.status_id(StatusEnum.PROJECTED)
    assert lines == [
        (_FEB_1, 1, projected), (_MAR_1, 2, projected),
        (_APR_1, 3, projected), (date(2026, 5, 1), 4, projected),
    ]
