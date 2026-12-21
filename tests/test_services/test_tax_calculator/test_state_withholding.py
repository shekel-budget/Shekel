"""A paycheck's state withholding: North Carolina's NC-30 (ruling#5239, step#2682).

The employer's formula, :func:`app.services.tax_calculator.calculate_state_withholding`,
NC-30's Annualized Method on the employee's NC-4:

    base     = max(pay x paychecks - deduction - 2,500 x allowances, 0)
    withheld = base x rate / paychecks, to the whole dollar, half up
               + NC-4 line 2

where a blank NC-4 (no certificate on file) is withheld as single with no
allowances (ruling#5241).  The first cases grade the formula on North
Carolina's 2026 figures stated here by hand from the NC-30 2026 booklet (rate
3.99% plus 0.1% = 4.09%; $12,750 for a single, married or surviving-spouse
filer, $19,125 a head of household; $2,500 an allowance), on real
:class:`app.services.tax_config_service.StateTaxRules`.  The last class
prices the booklets' own worked example on the law the app ships, through the
resolver, so a figure transcribed wrong into :mod:`app.tax_law` fails it.
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.enums import FilingStatusEnum, TaxTypeEnum
from app.extensions import db
from app.models.ref import FilingStatus
from app.services.tax_calculator import StateCertificate, calculate_state_withholding
from app.services.tax_config_service import (
    StateTaxRules,
    StateWithholdingRules,
    profile_tax_series,
)

#: Biweekly: the paychecks a year the card's worked table is priced at.
BIWEEKLY = Decimal("26")

#: The card's made-up paycheck: $3,000.00 taxable, every two weeks.
TAXABLE = Decimal("3000.00")


def _nc_2026(status_deduction: str, return_deduction: str = "12750.00") -> StateTaxRules:
    """Return North Carolina's 2026 rules for one filing status, from the NC-30 2026 booklet.

    Args:
        status_deduction: The status's withholding standard deduction.
        return_deduction: The status's return deduction, which withholding
            does not read (a joint filer's $25,500 is the one that differs).
    """
    return StateTaxRules(
        state_code="NC",
        tax_type=TaxTypeEnum.FLAT,
        flat_rate=Decimal("0.0399"),
        standard_deduction=Decimal(return_deduction),
        child_deduction_tiers=(),
        withholding=StateWithholdingRules(
            rate=Decimal("0.0409"),
            standard_deduction=Decimal(status_deduction),
            allowance=Decimal("2500.00"),
            no_certificate_deduction=Decimal("12750.00"),
        ),
    )


SINGLE = _nc_2026("12750.00")
MARRIED_JOINTLY = _nc_2026("12750.00", return_deduction="25500.00")
HEAD_OF_HOUSEHOLD = _nc_2026("19125.00", return_deduction="19125.00")


class TestTheWorkedTable:
    """Each filer of the card's worked table: $3,000.00 taxable biweekly in 2026, no stub."""

    @pytest.mark.parametrize(("rules", "allowances", "expected"), [
        # (78,000 - 12,750) x 4.09% / 26 = 65,250 x 0.0409 / 26
        #   = 2,668.725 / 26 = 102.6433 -> 103
        (SINGLE, 0, Decimal("103.00")),
        # The same: a joint filer withholds on $12,750, not the return's $25,500.
        (MARRIED_JOINTLY, 0, Decimal("103.00")),
        # (78,000 - 12,750 - 2 x 2,500) = 60,250 x 0.0409 / 26
        #   = 2,464.225 / 26 = 94.7779 -> 95
        (MARRIED_JOINTLY, 2, Decimal("95.00")),
        # (78,000 - 12,750 - 4 x 2,500) = 55,250 x 0.0409 / 26
        #   = 2,259.725 / 26 = 86.9125 -> 87
        (MARRIED_JOINTLY, 4, Decimal("87.00")),
        # (78,000 - 19,125) = 58,875 x 0.0409 / 26 = 2,407.9875 / 26 = 92.6149 -> 93
        (HEAD_OF_HOUSEHOLD, 0, Decimal("93.00")),
    ])
    def test_a_filer_on_an_nc4(self, rules, allowances, expected):
        """A filer with an NC-4 on file withholds on its status's deduction and allowances."""
        withheld = calculate_state_withholding(
            TAXABLE, BIWEEKLY, rules, StateCertificate(allowances=allowances),
        )
        assert withheld == expected

    def test_no_nc4_is_single_with_no_allowances(self):
        """A head of household with no NC-4 is withheld as a single filer (ruling#5241).

        (78,000 - 12,750) x 4.09% / 26 = 102.6433 -> 103, where 0 allowances
        on an NC-4 as head of household is 93 (the case above).
        """
        withheld = calculate_state_withholding(
            TAXABLE, BIWEEKLY, HEAD_OF_HOUSEHOLD, StateCertificate(allowances=None),
        )
        assert withheld == Decimal("103.00")

    def test_the_additional_amount_is_added_each_paycheck(self):
        """NC-4 line 2 is added after the rounding (ruling#5240).

        Married, 4 allowances: 86.9125 -> 87, plus $20 = 107.
        """
        withheld = calculate_state_withholding(
            TAXABLE, BIWEEKLY, MARRIED_JOINTLY,
            StateCertificate(allowances=4, additional_withholding=Decimal("20.00")),
        )
        assert withheld == Decimal("107.00")


class TestTheEdges:
    """The floor, the rounding, and the states nothing is withheld for."""

    def test_pay_at_or_below_the_deduction_withholds_nothing(self):
        """$490.38 biweekly is 12,749.88 a year, under the $12,750 deduction.

        max(12,749.88 - 12,750, 0) = 0 -> 0.00; the additional $5 still added.
        """
        withheld = calculate_state_withholding(
            Decimal("490.38"), BIWEEKLY, SINGLE, StateCertificate(allowances=0),
        )
        with_extra = calculate_state_withholding(
            Decimal("490.38"), BIWEEKLY, SINGLE,
            StateCertificate(allowances=0, additional_withholding=Decimal("5.00")),
        )
        assert withheld == Decimal("0.00")
        assert with_extra == Decimal("5.00")

    def test_allowances_past_the_pay_withhold_nothing(self):
        """Married, 30 allowances: 78,000 - 12,750 - 75,000 < 0, floored at 0 -> 0.00."""
        withheld = calculate_state_withholding(
            TAXABLE, BIWEEKLY, MARRIED_JOINTLY, StateCertificate(allowances=30),
        )
        assert withheld == Decimal("0.00")

    def test_half_a_dollar_rounds_up(self):
        """Made up: 5% on $210.00 biweekly, no deduction.

        210 x 26 = 5,460 x 0.05 = 273 / 26 = 10.50 -> 11 (half up; half-even
        would give 10).
        """
        rules = StateTaxRules(
            state_code="XX", tax_type=TaxTypeEnum.FLAT, flat_rate=Decimal("0.0500"),
            standard_deduction=Decimal("0.00"), child_deduction_tiers=(),
            withholding=StateWithholdingRules(
                rate=Decimal("0.0500"), standard_deduction=Decimal("0.00"),
                allowance=Decimal("1000.00"), no_certificate_deduction=Decimal("0.00"),
            ),
        )
        withheld = calculate_state_withholding(
            Decimal("210.00"), BIWEEKLY, rules, StateCertificate(allowances=0),
        )
        assert withheld == Decimal("11.00")

    def test_a_state_with_no_income_tax_withholds_nothing(self):
        """Nothing is withheld for it, so no additional amount either."""
        rules = StateTaxRules(
            state_code="XX", tax_type=TaxTypeEnum.NONE, flat_rate=None,
            standard_deduction=Decimal("0.00"), child_deduction_tiers=(),
        )
        withheld = calculate_state_withholding(
            TAXABLE, BIWEEKLY, rules,
            StateCertificate(allowances=2, additional_withholding=Decimal("20.00")),
        )
        assert withheld == Decimal("0.00")

    def test_no_rules_withholds_nothing(self):
        """A filing status the law does not model resolves no rules: 0.00."""
        assert calculate_state_withholding(
            TAXABLE, BIWEEKLY, None, StateCertificate(allowances=0),
        ) == Decimal("0.00")

    def test_a_flat_state_stating_no_withholding_figures_is_refused(self):
        """It has nothing to withhold on, so the formula names it rather than price 0.00."""
        rules = StateTaxRules(
            state_code="XX", tax_type=TaxTypeEnum.FLAT, flat_rate=Decimal("0.0500"),
            standard_deduction=Decimal("0.00"), child_deduction_tiers=(),
        )
        with pytest.raises(ValueError, match="XX's rules state no withholding figures"):
            calculate_state_withholding(
                TAXABLE, BIWEEKLY, rules, StateCertificate(allowances=0),
            )

    def test_a_bracket_state_is_refused(self):
        """No formula prices a bracket ladder (plan step salary:X-at-3)."""
        rules = StateTaxRules(
            state_code="XX", tax_type=TaxTypeEnum.BRACKET, flat_rate=None,
            standard_deduction=Decimal("0.00"), child_deduction_tiers=(),
        )
        with pytest.raises(ValueError, match="no formula prices state tax type"):
            calculate_state_withholding(
                TAXABLE, BIWEEKLY, rules, StateCertificate(allowances=0),
            )


class TestTheBookletsExample:
    """NC-30's own worked Annualized Method example, on the law the app ships.

    Each booklet (2025, 2026, 2027) prints it: $450.00 weekly, single, 2
    allowances.  52 x 450 = 23,400 - 12,750 - 2 x 2,500 = 5,650 a year, so:

    * 2025: 5,650 x 4.35% = 245.775 / 52 = 4.7264 -> $5
    * 2026: 5,650 x 4.09% = 231.085 / 52 = 4.4439 -> $4
    * 2027: 5,650 x 3.59% = 202.835 / 52 = 3.9007 -> $4
    """

    @pytest.mark.parametrize(("tax_year", "expected"), [
        (2025, Decimal("5.00")),
        (2026, Decimal("4.00")),
        (2027, Decimal("4.00")),
    ])
    def test_the_published_figure(self, app, tax_year, expected):
        """The resolver's single-filer slice of the shipped law withholds the booklet's figure."""
        with app.app_context():
            status_id = db.session.query(FilingStatus).filter_by(
                name=FilingStatusEnum.SINGLE.value,
            ).one().id
            profile = SimpleNamespace(
                id=None, name="NC-30 example", filing_status_id=status_id,
                state_code="NC",
            )
            rules = profile_tax_series(profile).state_configs[tax_year]

        withheld = calculate_state_withholding(
            Decimal("450.00"), Decimal("52"), rules, StateCertificate(allowances=2),
        )
        assert withheld == expected
