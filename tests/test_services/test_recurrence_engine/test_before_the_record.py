"""A bill that began before the owner's first recorded paycheck, as rows (finding#1507, step#1084).

Under "the first paycheck on or after the date" every earlier date answered the first recorded
paycheck, so a bill repeating since 2019 wrote one row a month into it.  A date an earlier
paycheck funds now writes none.  What the edge IS is
``test_recurrence_occurrence/test_placement_and_the_horizon.py``'s; this grades the rows.

``seed_periods``' paydays run every two weeks from 2026-01-02, so the payday below the record is
2025-12-19 and the one before that 2025-12-05.
"""

from collections import Counter
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum, StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import pay_period_admin, recurrence_engine
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.period_population import populate_periods_from_active_templates
from tests._test_helpers import (
    bare_expense_template,
    cadence_payload,
    make_cadence_rule,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY_FIRST

#: Eighty-four months before the record opens: 2019-01 to 2025-12.
_BILLED_SINCE = date(2019, 1, 1)

_FIRST_PAYDAY = date(2026, 1, 2)


def _phone_allowance(seed_user):
    """A $39.54 bill of the first paycheck on or after each 1st, since 2019, no row made yet."""
    template = bare_expense_template(db.session, seed_user, name="Phone Allowance")
    state_template_price(template, Decimal("39.54"))
    make_cadence_rule(template, MONTHLY_FIRST, starts_on=_BILLED_SINCE)
    return template


def _generate(seed_user, template):
    """Generate *template* over the owner's whole schedule and flush."""
    created = recurrence_engine.generate_for_template(
        template,
        GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id)),
        seed_user["scenario"].id,
    )
    db.session.flush()
    return created


def _filed(template):
    """Return ``{the date a row answers: its paycheck's payday}`` for *template*."""
    return {
        row.occurs_on: row.pay_period.start_date
        for row in db.session.query(Transaction).filter_by(template_id=template.id)
    }


@pytest.mark.usefixtures("seed_periods")
class TestABillFromBeforeTheRecord:
    """The rows a "first paycheck on or after the 1st" bill dated 2019-01-01 writes."""

    def test_the_first_paycheck_holds_one_month_of_it(self, seed_user):
        """January 1st's falls after 2025-12-19, so it is Jan 2's; 2019 to December 2025 are not.

        Eighty-five rows stood in the Jan 2 paycheck before: those
        eighty-four months and January's.  The rest are each month's first
        payday on the record: 02-13, 03-13, 04-10 and 05-08.
        """
        template = _phone_allowance(seed_user)
        _generate(seed_user, template)
        assert _filed(template) == {
            date(2026, 1, 1): _FIRST_PAYDAY,
            date(2026, 2, 1): date(2026, 2, 13),
            date(2026, 3, 1): date(2026, 3, 13),
            date(2026, 4, 1): date(2026, 4, 10),
            date(2026, 5, 1): date(2026, 5, 8),
        }

    def test_adding_earlier_paychecks_files_the_dates_they_fund_and_moves_none(self, seed_user):
        """Paychecks of 2025-12-05 and 12-19 are added: December's row is 12-05's.

        November's 1st is on or before 11-21, the payday now below the record,
        so it is still on none, and every row written before stays where it is.
        """
        user_id = seed_user["user"].id
        template = _phone_allowance(seed_user)
        _generate(seed_user, template)
        before = _filed(template)
        added = pay_period_admin.add_earlier_pay_periods(user_id, 2)
        populate_periods_from_active_templates(
            BalanceContext.build(user_id), [period.id for period in added],
        )
        db.session.flush()
        assert _filed(template) == {date(2025, 12, 1): date(2025, 12, 5), **before}

    def test_a_row_already_piled_onto_it_is_kept(self, seed_user, seed_periods):
        """A row an earlier release wrote for 2025-06-01 stays in its paycheck through an edit.

        The bill still falls on that date and no pass can write it again, so an
        edit is not what removes it (ruling#4960).  Nor does the pass write the
        others back.
        """
        template = _phone_allowance(seed_user)
        _generate(seed_user, template)
        piled = db.session.query(Transaction).filter_by(
            template_id=template.id, occurs_on=date(2026, 1, 1),
        ).one()
        old = Transaction(**{
            column.key: getattr(piled, column.key)
            for column in Transaction.__mapper__.column_attrs
            if column.key not in {"id", "created_at", "updated_at"}
        })
        old.occurs_on = date(2025, 6, 1)
        # Its place in the line: the 78th month from January 2019.
        old.place_in_line = 78
        db.session.add(old)
        db.session.flush()
        before = _filed(template)
        assert Counter(before.values())[_FIRST_PAYDAY] == 2
        recurrence_engine.regenerate_for_template(
            template,
            GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id)),
            seed_user["scenario"].id,
        )
        db.session.flush()
        assert _filed(template) == before
        assert old.pay_period_id == seed_periods[0].id
        assert old.status_id == ref_cache.status_id(StatusEnum.PROJECTED)


@pytest.mark.usefixtures("seed_periods")
def test_the_forms_preview_names_each_paycheck_once(auth_client):
    """The five paychecks the form shows for the same bill: one a month, not Jan 2 five times."""
    response = auth_client.get("/templates/preview-recurrence", query_string=cadence_payload(
        unit=RecurrenceUnitEnum.MONTH,
        placement=PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
        starts_on=_BILLED_SINCE,
    ))
    assert response.status_code == 200
    body = response.data.decode()
    assert [
        body.count(day)
        for day in ("Jan 02, 2026", "Feb 13, 2026", "Mar 13, 2026", "Apr 10, 2026", "May 08, 2026")
    ] == [1, 1, 1, 1, 1]
