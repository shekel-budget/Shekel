"""Both reports over the ledger, line by line, by chart account.

``income/<window>/<section>/<chart account>`` and ``sheet/<day>/<section>/<chart account>``, with
each section's ``total`` and each report's own totals beside them.  A line's ``.../called`` is the
name its amount is shown under, and ``income/<window>/called`` the window's: a page is read for its
amounts alone, so money under the wrong name shows nowhere else.  The two lines of a balance sheet
that close the books are on no chart account, so what they are called names them.
"""

from collections.abc import Iterator
from datetime import date

from app.services.balance_at import BalanceContext
from app.services.ledger_report_service import (
    BalanceSheetReport,
    IncomeStatementReport,
    StatementWindow,
    compute_balance_sheet,
    compute_income_statement,
)
from app.utils.dates import display_today
from tests.figures.lines import chart_name
from tests.figures.names import fields_of
from tests.figures.owners import Owner
from tests.figures.report_days import balance_sheet_days, windows


def read_income(owner: Owner) -> "Iterator[tuple[tuple[str, ...], object]]":
    """Yield every figure of the income statement of every window."""
    ctx = _read_pass(owner)
    for window, selected in windows(ctx):
        report = compute_income_statement(ctx, StatementWindow(**selected))
        yield from _sections(window, report, ("income", "expense", "unrealized"))
        yield (window, "called"), report.window_label
        yield (window, "net_income"), report.net_income
        yield (window, "comprehensive_income"), report.comprehensive_income


def read_sheets(owner: Owner) -> "Iterator[tuple[tuple[date | str, ...], object]]":
    """Yield every figure of the balance sheet of every day, whether it ties out among them."""
    ctx = _read_pass(owner)
    for day in balance_sheet_days(ctx):
        report = compute_balance_sheet(ctx, day)
        yield from _sections(day, report, ("assets", "liabilities", "equity"))
        for name, value in fields_of(report.tie_out):
            yield (day, "tie_out", name), value


def _read_pass(owner: Owner) -> BalanceContext:
    """Return the read pass both reports' pages build: the owner's today, where a report stops."""
    return BalanceContext.build(owner.user_id, as_of=display_today())


def _sections(
    where: "date | str",
    report: "IncomeStatementReport | BalanceSheetReport",
    sections: "tuple[str, ...]",
) -> "Iterator[tuple[tuple[date | str, ...], object]]":
    """Yield each line, what it is called and the total of each of a report's *sections*."""
    for name in sections:
        section = getattr(report, name)
        for line in section.lines:
            if line.key is None:
                yield (where, name, line.label), line.amount
                continue
            booked_on = chart_name(line.key)
            yield (where, name, booked_on), line.amount
            yield (where, name, booked_on, "called"), line.label
        yield (where, name, "total"), section.total
