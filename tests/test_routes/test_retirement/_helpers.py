"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_retirement.py``, moved verbatim by ``tools/split``.
"""

import re
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import EmployerContributionTypeEnum
from app.models.pension_profile import PensionProfile
from app.utils.error_fragments import DESIGNED_FRAGMENT_HEADER, RETARGET_HEADER
from app.models.user import UserSettings
from app.models.investment_params import InvestmentParams
from app.services import account_service
from app.models.ref import AccountType
from app.utils.dates import add_months
from tests._salary_profiles import main_job_profile
from tests.test_routes._retirement_page import RAISE_ROW_MARKUP


def _create_pension(seed_user, db_session, salary_profile=None, name="State Pension"):
    """Helper to create a pension profile."""
    pension = PensionProfile(
        user_id=seed_user["user"].id,
        salary_profile_id=salary_profile.id if salary_profile else None,
        name=name,
        benefit_multiplier=Decimal("0.01850"),
        consecutive_high_years=4,
        hire_date=date(2018, 7, 1),
        planned_retirement_date=date(2048, 7, 1),
    )
    db_session.add(pension)
    db_session.commit()
    return pension


def _seed_overfunded(seed_user, db_session):
    """Salary + settings retirement date + a $5M 401(k), no pension.

    Deterministically ALREADY FUNDED: $5,000,000 at 7% projects to well
    over $30M by +240 months against an ~$1.4M requirement (net biweekly
    ~ $2,200 * 26 / 0.04), so both levers report already_funded at their
    baselines.  Shared by the acceptance-fix-3 override-rendering tests.
    """
    main_job_profile(seed_user)
    settings = (
        db_session.query(UserSettings)
        .filter_by(user_id=seed_user["user"].id)
        .one()
    )
    settings.planned_retirement_date = add_months(date.today(), 240)
    acct_type = db_session.query(AccountType).filter_by(name="401(k)").one()
    account = account_service.create_account(
        account_service.AccountSpec(
            user_id=seed_user["user"].id,
            account_type_id=acct_type.id,
            name="Big 401k",
            anchor_balance=Decimal("5000000.00"),
        ),
    )
    db_session.flush()
    db_session.add(InvestmentParams(
        account_id=account.id,
        assumed_annual_return=Decimal("0.07000"),
        employer_contribution_type_id=ref_cache.employer_contribution_type_id(
            EmployerContributionTypeEnum.NONE,
        ),
    ))
    db_session.commit()


def rail_controls(html):
    """Every ``whatif-param`` control the rail's raise rows render: name -> value."""
    rows = re.findall(RAISE_ROW_MARKUP, html, re.S)
    assert rows, "the dashboard rendered no recurring-raise row"
    controls = {}
    for _raise_id, row in rows:
        select = re.search(
            r'<select[^>]*name="(raise_end_mode_\d+)"[^>]*>(.*?)</select>',
            row, re.S,
        )
        assert select and "whatif-param js-whatif-input" in select.group(0)
        selected = re.search(r'<option value="(\w+)" selected>', select.group(2))
        controls[select.group(1)] = selected.group(1) if selected else ""
        year = re.search(
            r'<input[^>]*name="(raise_end_year_\d+)"[^>]*value="([^"]*)"',
            row, re.S,
        )
        assert year and "whatif-param js-whatif-input" in year.group(0)
        controls[year.group(1)] = year.group(2)
    return controls


class _TestTheRailProbesARaisesEndYearMembers:
    """The rail's end-year pair is a WHAT-IF the readiness GET carries (S3-f-2b).

    Plan step **salary:S3-f-2b** (rulings **R-SAL20**, **R-SAL21**, **R-SAL13**).
    Each recurring-raise row renders the salary form's pair -- a mode select
    and a year input, both ``whatif-param js-whatif-input`` -- so the existing
    debounce fires the readiness GET with them and the plan point resolves
    them against the rows.  The cases post WHAT THE TEMPLATE EMITS
    (``feedback_a_route_test_must_post_what_the_template_emits``): the first
    reads the rendered controls back off the dashboard and submits exactly
    those, which must be the stored plan; the rest vary one control.
    """

    def _fragment(self, auth_client, params):
        """GET the readiness fragment with *params*; return ``(status, html)``."""
        resp = auth_client.get(
            "/retirement/readiness", query_string=params,
            headers={"HX-Request": "true"},
        )
        return resp.status_code, resp.data.decode()

    def _refused(self, auth_client, params):
        """GET with *params* expecting the rail at 422; return its html.

        The refusal's shape since plan step salary:S3-f-4 (ruling
        **R-SAL33**): the designed-fragment marker, htmx's retarget at the
        rail's region (this request targets the readiness CARD), and the
        rail itself as the body.
        """
        resp = auth_client.get(
            "/retirement/readiness", query_string=params,
            headers={"HX-Request": "true"},
        )
        assert resp.status_code == 422
        assert resp.headers.get(DESIGNED_FRAGMENT_HEADER) == "1"
        assert resp.headers.get(RETARGET_HEADER) == "#assumptions-region"
        html = resp.data.decode()
        assert 'id="assumptions-panel"' in html
        return html

    @staticmethod
    def _rows(html):
        """Every rendered raise row, keyed by its id as a string."""
        return dict(re.findall(RAISE_ROW_MARKUP, html, re.S))
