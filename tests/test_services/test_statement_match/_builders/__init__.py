"""The rows these tests match against, built without the code under test.

``seed_user`` creates an account, a scenario and categories and **no
transaction at all** -- a fact this arc has already paid for once, when a test
in the previous leaf compared ``[] == []`` and reported it as proof that
nothing moved.  So every test here builds its own rows, through the ORM rather
than through the services the accept door calls, so a broken settle verb cannot
also break the fixture that would have caught it.

**A row of a DEFINITION is the one exception, and it is not an exception to
that argument** (plan step balance:X-cf): the recurrence engine generates it
(:func:`tests._test_helpers.generate_row_of`), because a hand-built
``Transaction(template_id=...)`` was a row the application cannot produce --
undated, owning a figure with ``is_override=False``.  The engine is not the
code under test here; the settle still is, and it stays bare.

The builders live in this package's modules, one subject each.  This module
imports every name they define, so a case imports any builder from here.
"""

from ._ledger_rows import (
    a_transaction,
    a_purchase,
    an_assertion,
    an_unpriced_bill,
    the_bank_day,
)
from ._statement_rows import (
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
from ._transfers import shown_by_the_other_statement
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
    a_submission,
    as_shown,
    _attribution,
)
