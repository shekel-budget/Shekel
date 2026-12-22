"""The fixtures every part of this package shares: the module-level fixtures of
``tests/test_routes/test_salary_stubs.py``, moved verbatim by ``tools/split``.  A fixture here
reaches exactly the tests that module held, at the scope it declared.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import PaycheckLineKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.salary_profile import SalaryProfile
from tests._test_helpers import (
    build_pay_stub_world,
    freeze_today,
    make_flat_paycheck_line,
    make_income_template,
    make_salary_profile,
)


@pytest.fixture(autouse=True)
def _freeze_today(monkeypatch):
    """Today is 2026-03-20: inside the seeded schedule, the 03-27 payday next."""
    freeze_today(monkeypatch, date(2026, 3, 20))


@pytest.fixture(name="world")
def _world(seed_user, seed_periods):  # pylint: disable=unused-argument
    """The worked example's profile and lines, committed; ids only.

    Pylint: ``unused-argument`` -- ``seed_periods`` is requested for the pay
    schedule it writes, which the Dental line's rule and every payday need.
    """
    profile, lines = build_pay_stub_world(seed_user)
    return {
        "profile_id": profile.id,
        "lines": {key: line.id for key, line in lines.items()},
        "kinds": {key: line.paycheck_line_kind_id for key, line in lines.items()},
    }


@pytest.fixture(name="victim")
def _victim(seed_second_user):
    """The SECOND owner's profile, one line and one stub, written past the door."""
    profile = make_salary_profile(seed_second_user, db.session, name="Victim Job")
    db.session.flush()
    make_flat_paycheck_line(
        profile, "Victim Line", "10.00", PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
    )
    stub = PayStub(salary_profile_id=profile.id, payday=date(2026, 3, 27),
                   base_pay=Decimal("1000.00"))
    db.session.add(stub)
    db.session.commit()
    return {"profile_id": profile.id, "stub_id": stub.id}


@pytest.fixture(name="paid_world")
def _paid_world(world, seed_user):
    """The worked example's profile paid into a salary template, so a write regenerates.

    The salary template is what the paycheck rows belong to; the plain
    ``world`` profile has none, and the regeneration skips a profile without
    one.  The template's stated price, ``$2,000.00``, is made up and is no
    paycheck's net.
    """
    profile = db.session.get(SalaryProfile, world["profile_id"])
    template = make_income_template(db.session, seed_user, name="Day Job pay")
    profile.template_id = template.id
    db.session.commit()
    return {**world, "template_id": template.id}
