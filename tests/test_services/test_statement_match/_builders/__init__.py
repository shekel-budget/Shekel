"""The rows these tests match against.

``seed_user`` creates an account, a scenario and categories and **no
transaction at all** -- a fact this arc has already paid for once, when a test
in the previous leaf compared ``[] == []`` and reported it as proof that
nothing moved.  So every test here builds its own rows.

**A row a case needs PAID is paid through the app** (:func:`tests._events.paid`,
step#6466), by the settle the accept door calls too.  Until that step it was
written bare, so that a broken settle could not also break the fixture that
would have caught it.  What stands in for that is the check ``paid`` makes with
its own SQL: a payment that is not the day, the amount or the account asked for
fails there, in the fixture.

A row of a DEFINITION is the recurrence engine's (plan step balance:X-cf,
:func:`tests._test_helpers.generate_row_of`), because a hand-built
``Transaction(template_id=...)`` was a row the application cannot produce --
undated, owning a figure with ``is_override=False``.

The builders live in this package's modules, one subject each, and what other suites build
on too in modules of ``tests``: the statement's own rows and the page's submission, which
:mod:`tests._events` is built on, in :mod:`tests._statement_rows` and
:mod:`tests._match_submission`, and the ledger's rows in :mod:`tests._ledger_rows`.  This module
imports every name they define, so a case imports any builder from here.
"""

from tests._ledger_rows import (
    a_transaction,
    a_purchase,
    an_assertion,
    an_unpriced_bill,
    the_bank_day,
)
from tests._match_submission import a_submission
from tests._statement_rows import (
    an_import,
    a_merchant,
    a_bank_line,
    a_sighting,
    the_merchant_id,
    a_statement,
    a_rule,
    an_account_whose_books_hide_a_line,
)

from ._adding import add_income, add_purchase, answered, redeemed_by_hand
from ._transfers import a_savings_account, shown_by_the_other_statement
from ._filing_and_the_pass import (
    a_one_off_envelope,
    an_envelope,
    an_unexplained_outflow,
    filed_by,
    filed_acts,
    a_later_period,
    a_payday_on,
    a_scope,
    the_accounts,
    accepted_acts,
    a_bars,
    an_answers,
    no_bars,
    no_cash_back,
    nothing_said,
    a_purchase_in_a_minted_envelope,
    a_basis,
    as_shown,
)
