"""The Medicare wages a year's Medicare withheld stands for: the Medicare rule run backwards
(step#2637, ruling#5247).

Made-up FICA rules: Medicare 1.45% on every dollar, 0.9% more above
``$200,000.00``, so the line sits at ``200,000.00 x 1.45% = 2,900.00`` of
Medicare withheld.
"""

from decimal import Decimal

from app.services.tax_calculator import (
    FicaYearToDate,
    calculate_fica,
    medicare_wages_of_year_to_date,
)

from ._helpers import _FakeFicaRules


class _NoMedicare(_FakeFicaRules):
    """The made-up rules with a Medicare rate of zero, which ``FicaRules`` admits."""

    def __init__(self):
        super().__init__()
        self.medicare_rate = Decimal("0.0000")


class TestTheWagesAYearsMedicareStandsFor:
    """Each side of the surtax line, the line itself, and a law that prices no Medicare."""

    def test_below_the_line_the_base_rate_alone(self):
        """2,755.00 / 1.45% = 190,000.00."""
        assert medicare_wages_of_year_to_date(
            Decimal("2755.00"), _FakeFicaRules(),
        ) == Decimal("190000")

    def test_at_the_line_exactly(self):
        """2,900.00 / 1.45% = 200,000.00, the threshold itself."""
        assert medicare_wages_of_year_to_date(
            Decimal("2900.00"), _FakeFicaRules(),
        ) == Decimal("200000")

    def test_above_the_line_both_rates(self):
        """200,000 + (4,075.00 - 2,900.00) / 2.35% = 200,000 + 50,000 = 250,000.00."""
        assert medicare_wages_of_year_to_date(
            Decimal("4075.00"), _FakeFicaRules(),
        ) == Decimal("250000")

    def test_it_runs_calculate_ficas_rule_backwards(self):
        """``$250,000.00`` charged in one sum withholds 4,075.00, which stands for 250,000.00.

        ``calculate_fica`` from nothing: ``250,000.00 x 1.45% = 3,625.00``
        plus ``50,000.00 x 0.9% = 450.00``.
        """
        withheld = calculate_fica(
            Decimal("250000.00"), _FakeFicaRules(),
            FicaYearToDate(social_security=Decimal("0"), medicare_wages=Decimal("0")),
            Decimal("0"),
        )["medicare"]
        assert withheld == Decimal("4075.00")
        assert medicare_wages_of_year_to_date(withheld, _FakeFicaRules()) == Decimal("250000")

    def test_a_law_pricing_no_medicare_stands_for_no_wages(self):
        """No FICA rules, or a Medicare rate of zero: no figure stands for any wages."""
        assert medicare_wages_of_year_to_date(Decimal("2755.00"), None) == Decimal("0")
        assert medicare_wages_of_year_to_date(Decimal("2755.00"), _NoMedicare()) == Decimal("0")
