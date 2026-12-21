"""The pay stub door's route suites' worked example, the one home of what they share.

``test_salary_stubs.py`` and ``test_salary_stub_gross_setting.py`` both post
the example below.  They were one module until task#5277 (plan step salary
**step#2638**) split the gross-setting tests out of it, the suite having passed
1,000 lines, and the fixtures and helpers both use moved here rather than into
both, so the two suites cannot drift apart.  Each suite imports the names it
uses under the names it always used; importing ``freeze_fixture`` and
``world_fixture`` registers the ``_freeze_today`` (autouse) and ``world``
fixtures in that suite.

The figures are the service suite's worked example
(``tests/test_services/_pay_stub_example.py``): the 03-27 stub prints a gross
of ``$2,999.62`` and nets ``$2,102.62``.  Today is frozen at 2026-03-20, so
03-27 is the next payday.
"""

from datetime import date

import pytest

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from tests._test_helpers import build_pay_stub_world, freeze_today

PAYDAY = "2026-03-27"


@pytest.fixture(name="_freeze_today", autouse=True)
def freeze_fixture(monkeypatch):
    """Today is 2026-03-20: inside the seeded schedule, the 03-27 payday next."""
    freeze_today(monkeypatch, date(2026, 3, 20))


@pytest.fixture(name="world")
def world_fixture(seed_user, seed_periods):  # pylint: disable=unused-argument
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


def tax_field(member):
    """The form field of one tax."""
    return f"tax-{ref_cache.withholding_kind_id(member)}"


def payload(  # pylint: disable=too-many-arguments
    world, *, payday=PAYDAY, printed_net="2102.62", printed_gross="2999.62",
    roth="110.00", one_off=("Retro pay", "55.00"),
):
    """The worked example as the form posts it: every field the template emits.

    Vision is left blank (the stub does not print it).  Every line posts its
    kind select at the line's own kind, as the form pre-sets it (ruling
    R-SAL58; ``_printed_under`` in ``test_salary_stubs.py`` moves one).  A new
    stub's form renders two one-off rows; the first carries the one-off and
    the second is posted blank, as a browser posts it.

    Pylint: ``too-many-arguments`` (6/5) -- the world and the five figures a
    case varies, each keyword-only and defaulting to the worked example's own.
    """
    lines = world["lines"]
    taxable = str(ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.TAXABLE_EARNING))
    return {
        "payday": payday,
        "base_pay": "2884.62",
        f"line-{lines['health']}": "280.00",
        f"line-{lines['vision']}": "",
        f"line-{lines['dental']}": "35.00",
        f"line-{lines['roth']}": roth,
        f"line-{lines['phone']}": "60.00",
        **{f"line-kind-{lines[key]}": str(world["kinds"][key]) for key in lines},
        tax_field(WithholdingKindEnum.FEDERAL_INCOME): "150.00",
        tax_field(WithholdingKindEnum.STATE_INCOME): "100.00",
        tax_field(WithholdingKindEnum.SOCIAL_SECURITY): "180.00",
        tax_field(WithholdingKindEnum.MEDICARE): "42.00",
        "one_off_name": [one_off[0], ""],
        "one_off_kind": [taxable, ""],
        "one_off_amount": [one_off[1], ""],
        "notes": "",
        "printed_gross": printed_gross,
        "printed_net": printed_net,
    }


def record(client, world, **overrides):
    """POST the record door; return the response."""
    return client.post(
        f"/salary/{world['profile_id']}/stubs", data=payload(world, **overrides),
    )


def stub():
    """The one stub, freshly read."""
    db.session.expire_all()
    return db.session.query(PayStub).one()
