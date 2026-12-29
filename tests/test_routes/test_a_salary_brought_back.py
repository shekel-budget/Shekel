"""
Shekel Budget App -- a salary made active again brings its paychecks back as Unarchive does

Step#5217, its task#7236 and Decision.  A salary's income item is put away by two buttons: Archive
on the Recurring page hides its unpaid paychecks, and deactivating the salary leaves them showing.
Reactivating the salary brings back whichever it was.

**The failing control**, measured on the code before this: with both pressed, every planned
paycheck stayed hidden on an item no longer archived, so no page offered them.

The salary pays every second Friday from Jan 2, 2026, the last on Dec 18.  It is put away Mar 15,
none of its paychecks marked received, and made active again May 20.
"""

from datetime import date

import pytest

from app.extensions import db
from app.models.salary_profile import SalaryProfile
from app.services import recurrence_engine
from tests._empty import EMPTY_LIST
from tests._held_clock import signed_in_on
from tests._recurring_items import every_row_of, schedule_of
from tests._salary_profiles import day_job_profile
from tests._test_helpers import rebuild_calendar
from tests.test_routes.test_a_date_typed_after_a_new_rhythm import _to_pay
from tests.test_routes.test_an_archived_item_brought_back import _press

# pylint: enable=shekel-private-module-import

_MAR_13, _MAR_15 = date(2026, 3, 13), date(2026, 3, 15)
_MAY_20, _MAY_22 = date(2026, 5, 20), date(2026, 5, 22)

#: What is said of the paydays it was away for, the day after it was put away to yesterday.
_NOT_OWED = "What came due while it was archived, from 2026-03-16 to 2026-05-19, is not owed."


@pytest.fixture(name="salary")
def _salary(auth_client, seed_user):
    """The salary and its 26 paychecks.  Today is Mar 15."""
    rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 26, 14)
    with signed_in_on(auth_client, _MAR_15):
        profile = day_job_profile(seed_user)
        recurrence_engine.generate_for_template(
            profile.template, schedule_of(seed_user["user"].id), seed_user["scenario"].id,
        )
        db.session.commit()
        yield profile


def _press_on_the_salary(client, salary, button):
    """Press *button* on *salary*'s page; the page it lands on."""
    answer = client.post(f"/salary/{salary.id}/{button}", follow_redirects=True)
    assert answer.status_code == 200
    db.session.expire_all()
    return answer.data.decode()


def test_archived_on_the_recurring_page_too(auth_client, salary):
    """Its six paychecks to Mar 13 are due again and it goes on with May 22's, each as it was."""
    planned = _to_pay(salary.template, _MAR_15)
    assert len(planned) == 26
    _press(auth_client, salary.template, "archive")
    _press_on_the_salary(auth_client, salary, "delete")
    assert _to_pay(salary.template, _MAR_15) == EMPTY_LIST

    with signed_in_on(auth_client, _MAY_20):
        page = _press_on_the_salary(auth_client, salary, "reactivate")

        assert db.session.get(SalaryProfile, salary.id).is_active is True
        assert salary.template.is_active is True
        assert _to_pay(salary.template, _MAY_20) == [
            (day, amount) for day, amount in planned if day <= _MAR_13 or day >= _MAY_22
        ]
        assert len(_to_pay(salary.template, _MAY_20)) == 6 + 16
        assert not any(row.is_deleted for row in every_row_of(salary.template).values())
        assert "reactivated" in page and _NOT_OWED in page


def test_deactivated_alone(auth_client, salary):
    """Its 26 paychecks were showing all along, so none is given up and nothing is said of one."""
    planned = _to_pay(salary.template, _MAR_15)
    _press_on_the_salary(auth_client, salary, "delete")
    assert _to_pay(salary.template, _MAR_15) == planned

    with signed_in_on(auth_client, _MAY_20):
        page = _press_on_the_salary(auth_client, salary, "reactivate")

        assert _to_pay(salary.template, _MAY_20) == planned
        assert "reactivated" in page and "is not owed" not in page


def test_its_item_brought_back_first(auth_client, salary):
    """Unarchive on the Recurring page, then Reactivate: nothing is archived, and all 26 stay."""
    planned = _to_pay(salary.template, _MAR_15)
    _press(auth_client, salary.template, "archive")
    _press_on_the_salary(auth_client, salary, "delete")
    _press(auth_client, salary.template, "unarchive")

    page = _press_on_the_salary(auth_client, salary, "reactivate")

    assert _to_pay(salary.template, _MAR_15) == planned
    assert "reactivated" in page and "is not owed" not in page
