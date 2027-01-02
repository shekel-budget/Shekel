"""A job's paycheck is an item of the job's name, and one name is one item (step#6532).

A job made or renamed to a name that one of the owner's own items holds, in Income: Salary on the
account its pay goes to, is refused, and another name asked for.
"""

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.ref import FilingStatus
from app.models.salary_profile import SalaryProfile
from app.models.transaction_template import TransactionTemplate
from app.services.category_service import category_named
from app.services.one_off import OneOffToPlace, item_for
from app.utils.dates import display_today
from tests._definition_edits import as_flashed
from tests._salary_profiles import day_job_profile
from tests._stub_period import stub_period_on
from tests._test_helpers import leftover_answer_for

_FIRST_PAYDAY = "2026-01-02"


@pytest.fixture(name="bonus")
def _bonus(seed_user):
    """An item of his own called Bonus, in Income: Salary on checking."""
    item = item_for(OneOffToPlace(
        user_id=seed_user["user"].id, account_id=seed_user["account"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME), name="Bonus",
        category_id=category_named(seed_user["user"].id, "Income", "Salary").id,
        leftover_answer_id=leftover_answer_for(),
    ), display_today())
    db.session.commit()
    return item


def _states(name):
    """What the salary form posts of a job called *name*."""
    return {
        "name": name,
        "filing_status_id": db.session.query(FilingStatus).filter_by(name="single").one().id,
        "state_code": "NC",
    }


def _in_use(seed_user):
    """What the page says of the name."""
    return as_flashed(
        f"You already have Bonus on {seed_user['account'].name}. Use another name.",
    )


@pytest.mark.usefixtures("seed_periods", "bonus")
def test_a_new_job_of_that_name_is_refused(auth_client, seed_user):
    """Nothing of it is kept: no job, and no second Bonus."""
    page = auth_client.post("/salary", data={
        **_states("bonus"), "pay_amount": "2884.62", "pay_payday": _FIRST_PAYDAY,
        **stub_period_on(_FIRST_PAYDAY),
    }, follow_redirects=True)

    assert _in_use(seed_user) in page.data
    assert db.session.query(SalaryProfile).count() == 0
    assert db.session.query(TransactionTemplate).count() == 1


@pytest.mark.usefixtures("seed_periods", "bonus")
def test_a_job_is_not_renamed_to_it(auth_client, seed_user):
    """It keeps its name, and so does its paycheck."""
    profile = day_job_profile(seed_user)
    paycheck = profile.template
    was = (profile.name, paycheck.name)

    page = auth_client.post(
        f"/salary/{profile.id}", data=_states("Bonus"), follow_redirects=True,
    )

    assert _in_use(seed_user) in page.data
    db.session.expire_all()
    assert (profile.name, paycheck.name) == was


@pytest.mark.usefixtures("seed_periods")
def test_its_own_name_written_another_way_is_its_own(auth_client, seed_user):
    """DAY JOB over Day Job: the same item, so nothing is in the way."""
    profile = day_job_profile(seed_user)

    auth_client.post(f"/salary/{profile.id}", data=_states("DAY JOB"), follow_redirects=True)

    db.session.expire_all()
    assert (profile.name, profile.template.name) == ("DAY JOB", "DAY JOB")
