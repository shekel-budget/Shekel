"""A pay stub's gross for the year to date is a dollar more.

Its own page says it and no other does, where the year is not worked from this stub: a later one
of the year is there, and has every figure the year is worked from if this one does.  Those are its
gross and each of its pre-tax deductions for the year to date.
"""

from decimal import Decimal

from tests.figures.names import BETWEEN, figure_text
from tests.figures.readings import of_families, replace_one

_DOLLAR = Decimal(1)

#: Every stub that has its gross for the year to date, and a later stub of its job and year that
#: has it too and does not lack a deduction's where this one has them all: its id and its gross,
#: the newest first.
_STUBS = """
WITH deductions AS (
    SELECT pay_stub_id, paycheck_line_kind_id, ytd_amount FROM salary.pay_stub_line_amounts
    UNION ALL
    SELECT pay_stub_id, paycheck_line_kind_id, ytd_amount FROM salary.pay_stub_one_offs
), stubs AS (
    SELECT s.*, NOT EXISTS (
        SELECT 1 FROM deductions d JOIN ref.paycheck_line_kinds k ON k.id = d.paycheck_line_kind_id
        WHERE d.pay_stub_id = s.id AND d.ytd_amount IS NULL
        AND k.name IN ('pre_tax_deduction', 'pre_fica_deduction')) AS whole
    FROM salary.pay_stubs s WHERE s.ytd_gross IS NOT NULL
)
SELECT s.id, s.ytd_gross FROM stubs s
WHERE EXISTS (
    SELECT 1 FROM stubs l
    WHERE l.salary_profile_id = s.salary_profile_id AND l.payday > s.payday
    AND extract(year FROM l.payday) = extract(year FROM s.payday) AND (l.whole OR NOT s.whole))
ORDER BY s.payday DESC, s.id DESC
"""
_GROSS = "UPDATE salary.pay_stubs SET ytd_gross = ytd_gross + %s WHERE id = %s"


def planted(figures, records):
    """Raise the gross of the newest such stub whose page says it once."""
    for stub, gross in records.execute(_STUBS):
        page, said = f"page/salary/stubs/{stub}", figure_text(gross)
        if figures[page].split(BETWEEN).count(said) != 1:
            continue
        becomes = of_families(figures, "page")
        replace_one(becomes, page, said, figure_text(gross + _DOLLAR))
        records.execute(_GROSS, (_DOLLAR, stub))
        return becomes
    return None
