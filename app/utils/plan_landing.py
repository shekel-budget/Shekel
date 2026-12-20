"""
Shekel Budget App -- The Day a Plan Lands

Rulings **R-G** (cash) and **D1** (loan): a plan cannot have already happened.
A planned row, a movement still in flight, an estimated occurrence, a loan's
planned or estimated payment and a contract installment each have a day of
their own, and each becomes visible to a balance on that day or on the day
after the reader's as-of, whichever is later.  An overdue bill therefore moves
forward rather than being absorbed by the next balance assertion's reset, and
an estimate or an installment owed by a day already gone lands tomorrow
rather than in the past.

**One function, called by every reader that places a plan** (task plan#4154,
finding C-L2 of the review plan#3917).  The rule was written at six sites
with three ``_ONE_DAY`` constants: the cash fold's planned rows and in-flight
movements (``balance_at._cash_fold._cash_plan``), the cash estimate
(``balance_at._cash_estimate.EstimatedCashTier.day_nets_through``), the
loan's planned payments and its contract-only estimate (``balance_at._plan``)
and its definitions' estimate (``balance_at._plan_definitions``).
``_cash_fold`` said the loan's rule and the cash rule were "meant to read as
one"; this is that one.  Plan step recurrence:R16-f added the contract line's
remaining installments (:func:`app.services.loan_ledger.contract_projections`)
and made the contract-only estimate read them, so those two are one site.  A
card's worked-out payment asked of a due date
(``balance_at._card_payment.CardPayments.statements_to_fall_due``, plan step
credit_card:CC-6) was written apart on its branch and calls this since the
merge that met it.  What each site passes is its own day: a row's attribution
day, a payment's due date, an installment's due date, a purchase's day.

**Why a module of its own, below the seam** (ruling **plan#4805**).  Task
plan#4154 placed the function in the seam (``balance_at._landing``), where
every caller then sat.  Plan step recurrence:R16-f gave it callers the seam
cannot serve: the contract line, which the loan ledger builds, and which the
cash ledger's pricer builds too for a loan's closing payment
(:func:`app.services.loan_ledger.closing_cash`); neither package may import
the seam.  That step stated the rule a second time in the loan ledger
(``loan_ledger._visible.projection_visible_on``), and the two homes met in a
merge of dev into it, so the one left moved to the tier every caller can
reach: ``CLAUDE.md`` rule 14's placement clause, the move
:mod:`app.utils.books_boundary` made.

Pure date arithmetic -- no Flask, no SQLAlchemy, no clock.
"""

from datetime import date, timedelta

# The step from the reader's as-of to the first day a plan can still happen.
_ONE_DAY = timedelta(days=1)


def landing_day(day: date, as_of: date) -> date:
    """Return the day a plan item whose own day is *day* lands for a read dated *as_of*.

    ``max(day, as_of + 1 day)`` (rulings R-G and D1): an item whose day is
    after the read counts on that day, and one whose day is on or before it
    -- a payment due last week that nothing has paid -- is money still to
    move, so it counts from the day after the read.  Made-up dates, read on
    Mar 20: an item due Feb 15 lands Mar 21, one due Mar 20 lands Mar 21, and
    one due Mar 22 lands Mar 22.

    **Only the day it COUNTS moves**, never the day the item is dated by.  A
    loan's projection keeps its due date as its contract-time date, so it
    splits as its installment would (ruling plan#4029), unless a later
    recorded fact pushes it
    (:func:`app.services.loan_ledger.projection_boundary`); a cash
    row keeps its attribution day.

    Args:
        day: The item's own day: a planned row's or an estimate's
            attribution day, a loan payment's or a contract installment's due
            date, or the day a movement in flight happened.
        as_of: The read pass's as-of, the reader's now.

    Returns:
        *day* when it is after *as_of*, else the day after *as_of*.
    """
    return max(day, as_of + _ONE_DAY)


__all__ = ["landing_day"]
