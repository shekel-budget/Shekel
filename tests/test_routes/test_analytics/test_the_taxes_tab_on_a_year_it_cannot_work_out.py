"""The Taxes tab on a year with a paycheck missing (step#7663, ruling#7705).

The records open inside the year and no pay stub says what the earlier
paychecks were.  The tab shows no refund, says why, and links the pay stub to
fill in; of the year it shows what the stub already gives.
"""

import re
from datetime import date
from html import unescape

import pytest

from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from tests._test_helpers import (
    add_test_pay_stub,
    make_flat_paycheck_line,
    make_tax_profile,
    rebuild_calendar,
    record_test_pay_stub_year_to_date,
)

_TAXES = (
    WithholdingKindEnum.FEDERAL_INCOME, WithholdingKindEnum.STATE_INCOME,
    WithholdingKindEnum.SOCIAL_SECURITY, WithholdingKindEnum.MEDICARE,
)

#: What a year the tab works out shows and this one must not: each needs every paycheck.
_NEEDS_THE_WHOLE_YEAR = (
    "Estimated refund", "Estimated amount owed", "Effective rate", "Marginal rate",
    "Next pay stub", "Assumptions", "How the estimate is derived", "W-2 preview",
    "Schedule A check",
)


@pytest.fixture(name="job")
def _job(seed_user):
    """A job paying 5,000.00 every 14 days with a 401k line, the records opening 2026-03-13."""
    rebuild_calendar(seed_user["user"].id, date(2026, 3, 13), 10, 14)
    profile = make_tax_profile(seed_user, name="Day Job", first_payday=date(2026, 3, 13))
    line = make_flat_paycheck_line(
        profile, "401k", "200.00", PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
    )
    db.session.commit()
    return profile, line


def _stub(job, year_to_date):
    """The job's 2026-06-19 stub, with its gross and taxes for the year so far or none."""
    profile, line = job
    stub = add_test_pay_stub(
        profile, date(2026, 6, 19), "5000.00",
        taxes=dict(zip(_TAXES, ("530.00", "180.00", "310.00", "72.50"))),
        lines=((line, "200.00"),),
    )
    if year_to_date:
        record_test_pay_stub_year_to_date(stub, "65000.00", dict(zip(
            _TAXES, ("6900.00", "2340.00", "4030.00", "942.50"),
        )))
    db.session.commit()
    return stub


def _tab(auth_client, year=2026):
    """The tab's HTML, and its visible text one space apart."""
    resp = auth_client.get(f"/analytics/taxes?year={year}", headers={"HX-Request": "true"})
    assert resp.status_code == 200
    html = resp.data.decode()
    return html, " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def test_a_stub_without_its_deductions_is_linked_and_its_figures_shown(auth_client, job):
    """The hero says which figures the stub lacks; the card shows the rest of its column."""
    stub = _stub(job, year_to_date=True)
    html, text = _tab(auth_client)

    assert (
        "Estimated 2026 refund Can't be worked out yet "
        "Your Jun 19 pay stub doesn't have its pre-tax deductions for the year so far. "
        "Shekel's records start on Mar 13, so only the stub can say what was taken from "
        "your 2026 paychecks before then. Enter them on your Jun 19 stub"
    ) in text
    assert (
        "Measured through Jun 19, 2026, as your Jun 19 pay stub prints it. "
        "Gross Pay $65,000.00 Pre-tax deductions not entered yet Federal $6,900.00 "
        "State $2,340.00 Social Security $4,030.00 Medicare $942.50"
    ) in text
    assert re.search(rf'href="/salary/stubs/{stub.id}" class="btn btn-primary', html)
    assert not [words for words in _NEEDS_THE_WHOLE_YEAR if words in text]


def test_a_stub_without_any_year_to_date_is_asked_for_all_of_it(auth_client, job):
    """Nothing of the year is known, so the hero stands alone."""
    stub = _stub(job, year_to_date=False)
    html, text = _tab(auth_client)

    assert (
        "Can't be worked out yet Your Jun 19 pay stub doesn't have its year-to-date "
        "figures. Shekel's records start on Mar 13, so only the stub can say what you were "
        "paid earlier in 2026, and what was taken from it. Enter them on your Jun 19 stub"
    ) in text
    assert f'href="/salary/stubs/{stub.id}"' in html
    assert "Year to date, from your pay stub" not in text


def test_a_year_with_no_stub_links_the_page_that_enters_one(auth_client, job):
    """No 2026 stub is used for pricing."""
    html, text = _tab(auth_client)

    assert (
        "Can't be worked out yet Shekel's records start on Mar 13. Only the year-to-date "
        "figures on a pay stub from then on can say what you were paid earlier in 2026, and "
        "what was taken from it. Enter a pay stub"
    ) in text
    assert f'href="/salary/{job[0].id}/stubs/new"' in html
    assert "Year to date, from your pay stub" not in text


def test_a_year_before_the_records_asks_for_nothing(auth_client, job):
    """A stub is entered on a payday the records hold, so none could answer 2025."""
    html, text = _tab(auth_client, 2025)

    assert text.endswith(
        "Estimated 2025 refund Can't be worked out yet Shekel has none of your 2025 paychecks."
    )
    assert f"/salary/{job[0].id}/stubs/new" not in html


def test_an_owner_with_no_payday_is_told_so(auth_client, seed_user, job):
    """No page takes the last payday away; the calendar's answer for none is still a sentence."""
    db.session.query(PayPeriod).filter_by(user_id=seed_user["user"].id).delete()
    db.session.commit()
    html, text = _tab(auth_client)

    assert text.endswith("Can't be worked out yet Shekel has none of your 2026 paychecks.")
    assert f"/salary/{job[0].id}/stubs/new" not in html


def test_two_jobs_are_named_and_only_the_short_one_is_asked_for(auth_client, seed_user, job):
    """The first job's stub gives its whole column; the second has none."""
    profile, line = job
    stub = _stub(job, year_to_date=True)
    record_test_pay_stub_year_to_date(stub, "65000.00", {}, deductions={line: "2400.00"})
    second = make_tax_profile(
        seed_user, name="Night Job", pay="1000.00", sort_order=1, first_payday=date(2026, 3, 13),
    )
    db.session.commit()
    html, text = _tab(auth_client)

    assert "Can't be worked out yet Night Job: Shekel's records start on Mar 13." in text
    assert "Day Job: " not in text
    assert "Day Job Measured through Jun 19, 2026" in text
    assert "Pre-tax deductions $2,400.00" in text
    assert f'href="/salary/{second.id}/stubs/new"' in html
    assert f'href="/salary/{profile.id}/stubs/new"' not in html


def test_the_tab_works_the_year_out_once_the_stub_is_filled_in(auth_client, job):
    """The same stub with its 401k for the year: the refund is back.

    26 x 5,000.00 = 130,000.00 of wages, and 2,400.00 + 13 x 200.00 = 5,000.00
    of deductions: 13 paychecks come after 06-19.
    """
    _, line = job
    stub = _stub(job, year_to_date=True)
    record_test_pay_stub_year_to_date(stub, "65000.00", {}, deductions={line: "2400.00"})
    db.session.commit()
    _, text = _tab(auth_client)

    assert "Can't be worked out yet" not in text
    assert "Less pre-tax deductions ($2,400.00 measured + $2,600.00 modeled) $5,000.00" in text
