"""
Shekel Budget App -- What an owner stated of an account's balance

Two things only the owner can say of an account: what it held when its books opened, and
each balance typed for it since.  This package loads both, and says which typed balance
holds which money.

* :mod:`._openings` -- the opening an account's balance starts from
  (:class:`CashOpeningFact`).
* :mod:`._facts` -- each typed balance (:class:`CashAnchorFact`), in the order they close.
* :mod:`._holding` -- the ONE rule for which of them holds a given line
  (:class:`StatementCoverage`, ruling **R-FL**).

**It stands below the reader of money that moved, and that placement is the point**
(step#7250).  These were :mod:`app.services.cash_ledger`'s own.  The day a card counts a
payment from is worked out from the balances typed for that card, and
:mod:`app.services.money_moved`, which answers that day, is imported by the cash ledger and so
could not ask it: the day was worked out above both, once, as a payment was saved, and kept,
and a balance typed later left it wrong (finding#6793).  ``cash_ledger`` re-exports the names
its callers know.

Services-boundary discipline: plain data in, frozen values out; no Flask import, no write.
All money is :class:`~decimal.Decimal`.
"""

from ._facts import (
    CashAnchorFact,
    anchor_facts_by_account,
    cash_anchor_facts,
    coverage_by_account,
    coverage_for,
    statement_coverage,
)
from ._holding import StatementCoverage
from ._openings import (
    CashOpeningFact,
    account_opening_fact,
    from_the_opening_on_clause,
    governing_account_opening,
    governing_openings,
    required_openings,
)

__all__ = [
    "CashAnchorFact",
    "CashOpeningFact",
    "StatementCoverage",
    "account_opening_fact",
    "anchor_facts_by_account",
    "cash_anchor_facts",
    "coverage_by_account",
    "coverage_for",
    "from_the_opening_on_clause",
    "governing_account_opening",
    "governing_openings",
    "required_openings",
    "statement_coverage",
]
