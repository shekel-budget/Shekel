"""
Shekel Budget App -- The Tax Law

**The ONE copy of the tax law the app prices against** (ruling
**salary:R-SAL74**, plan step **salary:X-at-1**): federal income tax per filing
status, Social Security and Medicare, and each supported state's income tax,
one module per tax year, each naming the documents it was transcribed from.

It replaced a copy PER USER.  Signup copied the seed constants into five
``salary`` tables, every deploy copied any rows a user lacked, and the Settings
page could overwrite a user's state and FICA rows -- so the law lived once in
the code and once per user in the database, kept equal by nothing.  (On
production, 2026-09-24, both users' 2025 and 2026 copies of the bracket sets
and their ladders, the child deduction tiers and the FICA rows equalled the
code field for field, and the state rows' tax type did; the state rate and
deduction were graded by re-pricing instead: every projected paycheck and the
Taxes tab, whose figures read them, priced from the code as they did from the
copies, and a planted North Carolina rate moved the result.)  A copy could not
reach a year its owner never received, and a correction to the code never
reached a row already copied.  Now nothing in the app writes the law: a new year, or a
correction, is a release that edits these modules.  The copies' five tables went
at plan step salary:X-at-2.

**Adding a tax year** is a new ``_year_<YYYY>.py`` beside the others, listed
in :data:`LAW` below.  It hands over what the year's own documents print
(:class:`PublishedYear`), and :func:`year_law` adds five federal figures a
statute fixes: the Social Security, Medicare and Additional Medicare rates, the
wages Additional Medicare is withheld above, and the credit for other
dependents.  Those are stated once, in ``_federal_statutes.py``, and a year is
refused until each statute has been read for it (step#3408).  Its federal rules
must cover every filing status, it states its child credit once for all of them
(ruling#3340), and it must cite its sources, or the app does not start
(:mod:`app.tax_law._types`); the bracket ladders are checked for gaps and for
rates that climb, a refundable child credit cap for staying within its credit,
and the years for none skipped (``_types``' module docstring lists every check).
A year added before its Pub 15-T and Form W-4 are final says so in its module
and names the step that re-checks it against them: a withholding figure left
unset says they print the return's, and no alarm asks again (step#3353).
Which year's law prices a given year is the resolver's rule,
:func:`app.services.tax_config_service.resolve_tax_year`, not this package's.

**The states the law lists are the states the app supports** (ruling
salary:R-SAL78, plan step salary:X-at-3): the salary profile form offers only
those, both profile doors refuse another, and the paycheck engine refuses a
profile in another rather than pricing its state tax at $0.00.  It lists North
Carolina alone (ruling salary:R-SAL128).  **Adding a state** lists it from the
law's first year, or importing fails (ruling salary:R-SAL129), and in every
later year, or the tax-law alarms name it; its year modules cite where its
figures come from.  A taxed state states what its employers withhold on beside
its return's figures (:class:`StateWithholding`, step#2682).  A state with no
income tax is an explicit entry of tax type ``NONE`` with no rate and nothing
to deduct, which prices $0.00.

**Forgetting to add one is loud** (rulings salary:R-SAL74, R-SAL86, R-SAL87):
from November 1 every owner page shows a banner and a weekly GitHub run fails
until next year is here, and from December 1 CI refuses every pull request and
no release image is built (salary:R-SAL88).
"Here" means the year, listing every state an earlier year lists -- a year may
ship federal first and a state later, and the alarms name the state until it
lands.  The one check behind every alarm is :mod:`app.services.tax_law_alarm`;
``python -m scripts.check_tax_law notice`` runs it by hand.
"""

from app.tax_law._assembly import ChildCredit, FederalStatutes, PublishedYear, year_law
from app.tax_law._federal_statutes import FEDERAL_STATUTES
from app.tax_law._statute import EnactedValue, StatutoryFigure
from app.tax_law._types import (
    Bracket,
    ChildDeductionTier,
    FederalCredits,
    FederalRules,
    FicaRules,
    StateWithholding,
    StateYearLaw,
    TaxLaw,
    TaxYearLaw,
    ladder,
    name_states,
)
from app.tax_law._year_2025 import YEAR_2025
from app.tax_law._year_2026 import YEAR_2026
from app.tax_law._year_2027 import YEAR_2027

#: Every tax year the app carries, oldest first.
LAW = TaxLaw(years=tuple(
    year_law(published, FEDERAL_STATUTES)
    for published in (YEAR_2025, YEAR_2026, YEAR_2027)
))

__all__ = [
    "FEDERAL_STATUTES",
    "LAW",
    "Bracket",
    "ChildCredit",
    "ChildDeductionTier",
    "EnactedValue",
    "FederalCredits",
    "FederalRules",
    "FederalStatutes",
    "FicaRules",
    "PublishedYear",
    "StateWithholding",
    "StateYearLaw",
    "StatutoryFigure",
    "TaxLaw",
    "TaxYearLaw",
    "ladder",
    "name_states",
    "year_law",
]
