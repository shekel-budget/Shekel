"""An account's opening and true-ups as ledger lines: the correction rule.

A non-loan account's books open at its stored opening equity and, on an account
whose typed balance sets it, are corrected at every balance assertion to the balance
the owner asserted (Build-Order Step 5, the loan genesis pattern generalised;
checking's books its opening alone, step#1226).  This module is the RULE for what each
correction books, keyed by chart key:

    linked line           (anchor_balance - ledger_before)
    counter line          (ledger_before - anchor_balance)
                          --------------------------------
                          0

``ledger_before`` is the records' own running total just before the assertion
(:func:`._account_walk.account_corrections`; the records' since
task#2525).  The counter line is ruling **R-FO**'s dispatch over the account's
projection kind (:func:`~._chart.anchor_correction_counter_kind`).  The one
public answer is :func:`account_correction_lines`, which the worked-out read
sums; it lived in the stored ledger's writer
(``account_posting_service._anchors``) until task#2526 moved it
here, and the writer reconciled to it until task#3133 deleted it.

**WHEN is ONE fact, the assertion's day** (ruling R-DH: *"an assertion's
period and the civil day it was true are two statements of one fact, and the
moment they can be set independently they can disagree"*).  A correction's
lines carry its ``observed_on`` and name no paycheck, and a reader that
windows by paycheck files them by that day
(:meth:`app.services.ledger_lines.LedgerLine.filed_period_id`,
finding#2875), through the one clamp
:meth:`app.services.pay_calendar.PayCalendar.filing_period` states for cash
and loan alike.  So the balance sheet and the re-type refusal, which read no
paycheck, ask no calendar.

**A correction can be filed in a paycheck its day falls outside, and that is
deliberate.**  Where no paycheck contains the day, the alternative is a
correction filed under no paycheck at all, which a reader by paycheck could
not place (ruling **pay_calendar:R-PC53**).  What the derivation buys is that
the difference is a function of the CALENDAR rather than of which clock a
writer happened to read, and that it heals the moment the containing paycheck
exists.  A stored paycheck beside the day did disagree with it, on production
data (finding N-161, ruling R-EO, which deleted the column); that the ledger's
true-ups file where the grid shows them is pinned by
``TestLedgerAgreesWithTheGridOnAssertionPeriods``.

**Each correction books lines of its own** (ruling#4779), two of one day
included (:mod:`._line`).
"""

from app.models.account import Account
from app.services.account_projection import classify_account

from ._account_walk import AccountAnchorCorrection
from ._chart import (
    account_counter_key,
    anchor_correction_counter_kind,
    linked_key,
)
from ._line import LedgerLine, booking_lines


def account_correction_lines(
    account: Account,
    corrections: list[AccountAnchorCorrection],
) -> list[LedgerLine]:
    """Return an account's opening and true-up lines, two for each correction.

    The ONE answer to "what does this account's anchor history book", which
    the worked-out read sums (task#2526).  Each correction books the
    jump from what the records said just before it to what it declares,
    ``target_balance - ledger_before``, on the account's own line, and its
    negative on the counter line that NAMES what the difference was (ruling
    **R-FO**): the equity opening, interest income, or a change in value.
    One whose records already explain its balance books ``$0.00`` on both,
    which the read drops (:func:`._worked_out.worked_out_lines`).

    **Which correction opens the books is a STORED fact**
    (:attr:`~._account_walk.AccountAnchorCorrection.opens_the_books`, off
    ``budget.account_openings``, plan step X-f3c-2a), never a position in the
    assertion series: while the earliest assertion was elected, a BACK-DATED
    one re-elected the opening and the previous opening silently became a
    true-up.  Nor is it the first correction that books a non-zero delta,
    which was tried and REFUSED: an account whose opening books nothing
    because THE RECORDS ALREADY EXPLAIN IT -- a Roth opened at ``$1,000.00``
    with a ``$1,000.00`` settled transfer already dated before it -- would
    then have its first real ``$150.00`` market gain treated as capital and
    booked to equity, the defect ruling R-FO exists to close (adversarial
    review, 2026-08-14).

    Args:
        account: The non-loan account, with ``account_type`` loaded (the
            dispatch classifies it).
        corrections: Its corrections from
            :func:`._account_walk.account_corrections`, chronological.

    Returns:
        Two lines per correction, in the corrections' order, naming no
        paycheck.

    Raises:
        ValueError: If the counter dispatch has no rule for the account's
            projection kind.
    """
    linked = linked_key(account)
    projection_kind = classify_account(account)
    lines: list[LedgerLine] = []
    for correction in corrections:
        delta = correction.target_balance - correction.ledger_before
        counter = account_counter_key(
            anchor_correction_counter_kind(
                projection_kind, is_opening=correction.opens_the_books,
            ),
            account.id,
        )
        lines.extend(booking_lines(
            {linked: delta, counter: -delta},
            budgeted_period_id=None, entry_date=correction.observed_on,
        ))
    return lines
