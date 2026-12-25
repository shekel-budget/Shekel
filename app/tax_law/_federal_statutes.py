"""Five federal tax figures a statute fixes until Congress amends it, each stated once.

Every tax year's law reads these (:func:`app.tax_law._assembly.year_law`), and
no year's module states one.  How a figure states its years, and what
``read_for`` promises, is :mod:`app.tax_law._statute`'s to say.  A sixth, the
seven bracket rates of IRC sec. 1(j)(2), is still typed in every year's ladders
(step#6777).

**Adding a tax year** is refused until each statute below is read for it.
Read the section at https://uscode.house.gov, its amendment notes with it, and
any act that overrides it without amending it: P.L. 111-312 sec. 601, as
amended, took Social Security to 4.2% for 2011 and 2012 and left sec. 3101(a)
reading 6.2%.  Where the figure stands, move its ``read_for``.  Where it was
amended, first add the new value after the ones already there, from the first
tax year it applies to, and leave those as they are: every earlier year is
priced on them, and one typed over, or a new one started a year early, reprices
a past year without a refusal.

**Read 2026-12-24** (step#3408), in Cornell LII's text of 26 U.S.C. 24, 3101 and
3102 with their notes: all five stand for 2025, 2026 and 2027.
"""

from decimal import Decimal
from types import MappingProxyType

from app.tax_law._assembly import FederalStatutes
from app.tax_law._statute import EnactedValue, StatutoryFigure

FEDERAL_STATUTES = FederalStatutes(
    federal_credits=MappingProxyType({
        # From 2018 by P.L. 115-97 sec. 11022, which wrote it to end after 2025;
        # P.L. 119-21 sec. 70104 struck the end.  Not indexed: sec. 24(i)
        # adjusts the child credit and its refundable part alone.
        "other_dependent_credit_amount": StatutoryFigure(
            what="credit for other dependents",
            read_for=2027,
            enacted=(EnactedValue(2018, Decimal("500.00"), "IRC sec. 24(h)(4)"),),
        ),
    }),
    fica=MappingProxyType({
        # The section has said 6.2% since 1990; the run starts in 2013 because
        # P.L. 111-312 sec. 601, as amended, set 4.2% for 2011 and 2012.
        "ss_rate": StatutoryFigure(
            what="Social Security rate",
            read_for=2027,
            enacted=(EnactedValue(2013, Decimal("0.0620"), "IRC sec. 3101(a)"),),
        ),
        # P.L. 111-148 sec. 9015 wrote this paragraph for years after 2012.  The
        # rate itself is older: 1.45% stood in the table it replaced.
        "medicare_rate": StatutoryFigure(
            what="Medicare rate",
            read_for=2027,
            enacted=(EnactedValue(2013, Decimal("0.0145"), "IRC sec. 3101(b)(1)"),),
        ),
        # Added for years after 2012 by P.L. 111-148 sec. 9015, at 0.5%, which
        # the same act's sec. 10906(a) made 0.9% before any year used it.
        "medicare_surtax_rate": StatutoryFigure(
            what="Additional Medicare rate",
            read_for=2027,
            enacted=(EnactedValue(2013, Decimal("0.0090"), "IRC sec. 3101(b)(2)"),),
        ),
        # Added for years after 2012 by P.L. 111-148 sec. 9015.  What an
        # employer withholds past, whatever the filing status; the return's own
        # thresholds are sec. 3101(b)(2)'s.
        "medicare_surtax_threshold": StatutoryFigure(
            what="wages above which an employer withholds Additional Medicare",
            read_for=2027,
            enacted=(EnactedValue(2013, Decimal("200000.00"), "IRC sec. 3102(f)"),),
        ),
    }),
)
