"""
Shekel Budget App -- what payroll and an employer put into an investment account.

Two values, and no database access:

* :class:`AccountPayrollFeed` -- what an account's payroll puts in on a payday
  and the gross of the paycheck that did it, priced by the paycheck engine
  (plan step **salary:R14-b**, ruling **R-SAL2**).  The loader,
  :func:`app.services.projection_inputs.load_payroll_feeds`, builds it.
* :func:`employer_contribution_params` -- the employer rule an account states,
  in the one shape the formula takes.

**Nothing here projects** (ruling#4198 and ruling#4842).  This package held
the growth engine's inputs until task#4847: an average of an account's
past transfers, two year-to-date sums over them, and a timeline folding the
average and the payroll into one figure per paycheck.  The balance seam reads
each transfer itself, on its own day, so nothing averages one.  The average
credited a $500.00 monthly transfer to all 26 paychecks of a year, $13,000.00
where $6,000.00 moved (finding#1788 and finding#3923).
"""

from app.services.investment_projection._employer import (
    employer_contribution_params,
)
from app.services.investment_projection._feed import AccountPayrollFeed

__all__ = [
    "AccountPayrollFeed",
    "employer_contribution_params",
]
