"""The Taxes tab renders wages that hold an amount taxed but never paid (step#2638, task#5279).

The service figures are graded in
``tests/test_services/test_tax_report_service/test_the_wages_hold_what_is_taxed_not_paid.py``;
this grades what the page says: the ledger's Wages line and the W-2's box 1
read the wages that hold the amount, and the checkpoint form asks for the
Gross Pay as the stub prints it, which counts the amount (ruling#5262: the
gross stays the money paid everywhere else, so the form names whose gross).
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import PaycheckLineKindEnum
from app.services import tax_withholding_service
from app.services.tax_withholding_service import CheckpointFigures
from tests._test_helpers import make_flat_paycheck_line

from ._helpers import _seed_taxes_profile


def _page_text(auth_client):
    """The 2026 Taxes tab's text: tags dropped and whitespace collapsed."""
    resp = auth_client.get("/analytics/taxes?year=2026", headers={"HX-Request": "true"})
    assert resp.status_code == 200
    return " ".join(re.sub(r"<[^>]+>", " ", resp.data.decode()).split())


@pytest.mark.usefixtures("seed_periods")
class TestTheTaxesTabCountsWhatIsTaxedNotPaid:
    """The ledger, the W-2 and the checkpoint form, on a job with a line of the kind."""

    def test_the_wages_line_and_box_1_hold_the_amount(self, app, auth_client, seed_user, db):
        """5,000.00 a paycheck and a 5.00 "Group Life" line of the kind on each of 10 paydays.

        ``seed_periods`` saves 10 paydays of 2026 and no checkpoint is saved,
        so the year is fully modeled:

            wages = 10 x (5,000.00 + 5.00) = 50,050.00 (50,000.00 by the gross)
            federal taxable = 50,050.00 - 16,100.00 = 33,950.00
            federal tax = 12,400.00 x 10% + (33,950.00 - 12,400.00) x 12%
                        = 1,240.00 + 2,586.00 = 3,826.00

        The form opens (nothing is measured yet) and asks for the year-to-date
        Gross Pay as the stub prints it.
        """
        with app.app_context():
            profile = _seed_taxes_profile(seed_user, db)
            make_flat_paycheck_line(
                profile, "Group Life", "5.00", PaycheckLineKindEnum.IMPUTED_INCOME,
            )
            db.session.commit()

            text = _page_text(auth_client)

            assert (
                "Wages (measured + modeled, with any amount taxed but not paid to you) "
                "$50,050.00"
            ) in text
            assert "Federal tax $3,826.00" in text
            assert "Wages (Box 1) $50,050.00" in text
            assert "Medicare wages (Box 5) $50,050.00" in text
            assert "$50,000.00" not in text
            assert (
                "YTD Gross Pay $ As your stub prints it, with any amount taxed but "
                "not paid to you."
            ) in text

    def test_a_checkpoint_shows_its_gross_pay_and_the_wages_add_the_modeled_part(
        self, app, auth_client, seed_user, db,
    ):
        """A checkpoint dated 01-16 measures 2 paydays; the 8 later ones are modeled.

        The stub's year-to-date Gross Pay counts the line: ``2 x 5,005.00 =
        10,010.00``, which the card shows as its Gross Pay.  The modeled 8
        add their taxed gross, ``8 x 5,005.00 = 40,040.00``, so the Wages
        line reads ``10,010.00 + 40,040.00 = 50,050.00`` (``50,010.00`` had
        the modeled part been summed by the gross).  The withholding figures
        are made up and none is read here.
        """
        with app.app_context():
            profile = _seed_taxes_profile(seed_user, db)
            make_flat_paycheck_line(
                profile, "Group Life", "5.00", PaycheckLineKindEnum.IMPUTED_INCOME,
            )
            tax_withholding_service.save_checkpoint(profile.id, CheckpointFigures(
                as_of_date=date(2026, 1, 16), ytd_gross=Decimal("10010.00"),
                ytd_federal=Decimal("1530.00"), ytd_state=Decimal("360.00"),
                ytd_social_security=Decimal("620.62"), ytd_medicare=Decimal("145.14"),
            ))
            db.session.commit()

            text = _page_text(auth_client)

            assert "Gross Pay $10,010.00" in text
            assert (
                "Wages (measured + modeled, with any amount taxed but not paid to you) "
                "$50,050.00"
            ) in text
