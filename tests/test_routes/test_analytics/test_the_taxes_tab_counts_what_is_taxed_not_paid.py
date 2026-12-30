"""The Taxes tab renders wages that hold an amount taxed but never paid (step#2638, task#5279).

The service figures are graded in
``tests/test_services/test_tax_report_service/test_the_wages_hold_what_is_taxed_not_paid.py``;
this grades what the page says: the ledger's Wages line and the W-2's box 1
read the wages that hold the amount, and the year-to-date card names the
stub's year-to-date figure its Gross Pay, which counts the amount (ruling#5262:
the gross stays the money paid everywhere else, so the card names whose gross).
The card reads the stub's year-to-date column since step#2637 (ruling#5247),
which deleted the checkpoint form this file once graded too.
"""

import re
from datetime import date

import pytest

from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from tests._test_helpers import (
    add_test_pay_stub,
    make_flat_paycheck_line,
    record_test_pay_stub_year_to_date,
)

from ._helpers import _seed_taxes_profile


def _page_text(auth_client):
    """The 2026 Taxes tab's text: tags dropped and whitespace collapsed."""
    resp = auth_client.get("/analytics/taxes?year=2026", headers={"HX-Request": "true"})
    assert resp.status_code == 200
    return " ".join(re.sub(r"<[^>]+>", " ", resp.data.decode()).split())


@pytest.mark.usefixtures("seed_periods")
class TestTheTaxesTabCountsWhatIsTaxedNotPaid:
    """The ledger, the W-2 and the year-to-date card, on a job with a line of the kind."""

    def test_the_wages_line_and_box_1_hold_the_amount(self, app, auth_client, seed_user):
        """5,000.00 a paycheck and a 5.00 "Group Life" line of the kind on each of 26 paydays.

        ``seed_periods`` saves 10 paydays of 2026, the other 16 are still to
        come (step#7663), and no stub records its year to date, so the year is
        fully modeled:

            wages = 26 x (5,000.00 + 5.00) = 130,130.00 (130,000.00 by the gross)
            federal taxable = 130,130.00 - 16,100.00 = 114,030.00
            federal tax = 12,400.00 x 10% + 38,000.00 x 12% + 55,300.00 x 22%
                          + (114,030.00 - 105,700.00) x 24%
                        = 1,240.00 + 4,560.00 + 12,166.00 + 1,999.20 = 19,965.20
        """
        with app.app_context():
            profile = _seed_taxes_profile(seed_user)
            make_flat_paycheck_line(
                profile, "Group Life", "5.00", PaycheckLineKindEnum.IMPUTED_INCOME,
            )
            db.session.commit()

            text = _page_text(auth_client)

            assert (
                "Wages (measured + modeled, with any amount taxed but not paid to you) "
                "$130,130.00"
            ) in text
            assert "Federal tax $19,965.20" in text
            assert "Wages (Box 1) $130,130.00" in text
            assert "Medicare wages (Box 5) $130,130.00" in text
            assert "$130,000.00" not in text

    def test_a_measured_stub_shows_its_gross_pay_and_the_wages_add_the_modeled_part(
        self, app, auth_client, seed_user,
    ):
        """A stub dated 01-16 recording its year to date measures 2 paydays; 24 are modeled.

        The stub's year-to-date Gross Pay counts the line: ``2 x 5,005.00 =
        10,010.00``, which the card shows as its Gross Pay.  The modeled 24
        add their taxed gross, ``24 x 5,005.00 = 120,120.00``, so the Wages
        line reads ``10,010.00 + 120,120.00 = 130,130.00`` (``130,010.00`` had
        the modeled part been summed by the gross).  The withholding figures,
        this paycheck's and the year's, are made up and none is read here.
        """
        with app.app_context():
            profile = _seed_taxes_profile(seed_user)
            group_life = make_flat_paycheck_line(
                profile, "Group Life", "5.00", PaycheckLineKindEnum.IMPUTED_INCOME,
            )
            kinds = (
                WithholdingKindEnum.FEDERAL_INCOME, WithholdingKindEnum.STATE_INCOME,
                WithholdingKindEnum.SOCIAL_SECURITY, WithholdingKindEnum.MEDICARE,
            )
            stub = add_test_pay_stub(
                profile, date(2026, 1, 16), "5000.00",
                taxes=dict(zip(kinds, ("765.00", "180.00", "310.31", "72.57"))),
                lines=((group_life, "5.00"),),
            )
            record_test_pay_stub_year_to_date(stub, "10010.00", dict(zip(
                kinds, ("1530.00", "360.00", "620.62", "145.14"),
            )))
            db.session.commit()

            text = _page_text(auth_client)

            assert "Gross Pay $10,010.00" in text
            assert (
                "Wages (measured + modeled, with any amount taxed but not paid to you) "
                "$130,130.00"
            ) in text
