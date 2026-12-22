"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_statement_match/test_propose.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app.services.pay_calendar import DerivedPeriod
from app.services.statement_match._offers import BankLine
from app.services.statement_match._subjects import CandidateRow, RowKind
from app.services.statement_match._propose import propose


def _offers(lines, rows):
    """Return just the PROPOSALS of one proposing pass, as a list.

    :func:`~app.services.statement_match._propose.propose` answers with a
    :class:`~app.services.statement_match.ProposedMatches` since plan step
    **X-f6a-3c-2** -- the offers PLUS the days its group search declined to
    look at, which is finding **N-322**'s fix -- and the cases below are about
    the offers.  The other half is asserted by
    :class:`TestTheSearchReportsTheDaysITSkipped`, which is where the
    population question actually lives.

    Args:
        lines: The bank lines to propose against.
        rows: The candidate rows.

    Returns:
        The proposals, as a ``list`` so an ``== []`` reads naturally.
    """
    return list(propose(lines, rows).proposals)


_DAY = date(2026, 5, 1)


#: A pay period, as every one of the developer's 62 is: 14 days, start to end.
_PERIOD = (date(2026, 5, 1), date(2026, 5, 14))


def _period(first, last):
    """Return the paycheck spanning *first* .. *last*, as a row carries it.

    A :class:`~app.services.pay_calendar.DerivedPeriod` since plan step
    ``bank_import:X-gz``, which put the whole period on the row so the MATCH
    pane can name it; ``expected_on`` and ``expected_through`` are its two
    ends, derived.  Identity and projection are immaterial to every case
    here, so they are fixed.
    """
    return DerivedPeriod(
        period_id=1, period_index=0, start_date=first, end_date=last,
        end_is_projected=False,
    )


def _line(line_id, amount, posted_on=_DAY, description="ACH DEBIT",
          transaction_on=None):
    """Return one bank line.

    ``transaction_on`` defaults to ``None`` -- a source stating no separate
    transaction day, which is 179 of the developer's own 361 lines.
    """
    return BankLine(
        line_id=line_id, posted_on=posted_on,
        amount=Decimal(amount), description=description,
        transaction_on=transaction_on,
    )


def _row(row_id, amount, settled_on=_DAY, is_settled=True, label=None,
         period=_PERIOD):
    """Return one SETTLED candidate app row, whose window is that one day.

    **It carries a pay period too, because ``_candidates`` fills one on every
    row including a settled one** -- and a settled row's window is its settle
    day REGARDLESS of that period, which is the "observation beats belief" half
    of :attr:`~._subjects.CandidateRow.expected_window`.  Building these without
    a period left that branch order ungraded: a mutation reading
    ``expected_on`` first passed the whole file.  Found by adversarial
    financial review 2026-08-19.
    """
    return CandidateRow(
        version_id=1,
        kind=RowKind.TRANSACTION, row_id=row_id,
        label=label or f"row {row_id}", cash_amount=Decimal(amount),
        settled_on=settled_on, is_settled=is_settled, states_own_figure=True,
        period=_period(*period),
    )


def _bill(row_id, amount, period=_PERIOD, label=None):
    """Return one UNSETTLED transaction budgeted in *period*.

    The shape finding **N-312** is about: a row the app has never marked as
    paid, whose only claim about when the money moves is the paycheck it is
    budgeted in.  Both ends of that period travel, because the bound is the
    SPAN and not its opening day (plan step ``bank_import:X-f6a-3c``).
    """
    return CandidateRow(
        version_id=1,
        kind=RowKind.TRANSACTION, row_id=row_id,
        label=label or f"bill {row_id}", cash_amount=Decimal(amount),
        settled_on=None, is_settled=False, states_own_figure=True,
        period=_period(*period),
    )
