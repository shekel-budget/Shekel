"""The windows and the days the reports are read on: the same ones, whatever moved between them.

They come from the calendar and never from the ledger's own days, so a line that moves leaves two
versions reading the same reports.
"""

from collections.abc import Iterator, Mapping
from datetime import date, timedelta

from app.services.balance_at import BalanceContext
from app.services.pay_calendar import PeriodWindow
from tests.figures.owners import accounts_of, civil_days, saved_paychecks


def windows(ctx: BalanceContext) -> "Iterator[tuple[str, dict[str, int | str]]]":
    """Yield each window a report is read over: its name, and the fields that select it.

    Every saved paycheck, then every calendar month and every year the daily figures touch
    (:func:`tests.figures.owners.civil_days`).
    """
    yield from windows_over(saved_paychecks(ctx), civil_days(ctx, accounts_of(ctx.user_id)))


def windows_over(
    saved: PeriodWindow, days: "list[date]",
) -> "Iterator[tuple[str, dict[str, int | str]]]":
    """Yield each paycheck of *saved*, then each month and each year *days* touch.

    Each is a name and the fields that select it, which are those of
    ``ledger_report_service.StatementWindow``, and a month's or a year's those of
    ``spending_report_service.SpendingWindow`` too.
    """
    payday_of = {period.period_id: period.start_date for period in saved}
    for selected in (
        *({"window_type": "pay_period", "period_id": period_id} for period_id in payday_of),
        *({"window_type": "month", "year": year, "month": month}
          for year, month in sorted({(day.year, day.month) for day in days})),
        *({"window_type": "year", "year": year} for year in sorted({day.year for day in days})),
    ):
        yield window_name(selected, payday_of), selected


def window_name(
    selected: "Mapping[str, int | str | None]", payday_of: "dict[int, date]",
) -> str:
    """Return the name of the window *selected* selects, by the fields :func:`windows_over` gives.

    A paycheck is named by its payday, which *payday_of* holds by its id.
    """
    if selected["window_type"] == "pay_period":
        return f"paycheck-{payday_of[selected['period_id']]}"
    if selected["window_type"] == "month":
        return f"month-{selected['year']}-{selected['month']:02d}"
    return f"year-{selected['year']}"


def balance_sheet_days(ctx: BalanceContext) -> "list[date]":
    """Return the days a balance sheet is read on, none after *ctx*'s own, as its page clamps.

    Every day from the day before the first paycheck, and before that the last day of each
    month: until then only a loan's opening is on the books, years before, and a sheet reads
    the whole ledger again (45 ms on a production copy, 2026-12-23).
    """
    daily_from = saved_paychecks(ctx)[0].start_date - timedelta(days=1)
    return [
        day for day in civil_days(ctx, accounts_of(ctx.user_id))
        if day <= ctx.as_of
        and (day >= daily_from or (day + timedelta(days=1)).day == 1)
    ]
