"""The spending report of every window: ``spending/<window>/<part>/...``.

Its parts, as ``spending_report_service.SpendingReport`` has them:

* ``hero``: what was spent, against the window before and the average, and how timely the bills
  were;
* ``series``: what was spent in each of the windows the chart draws, by how many back it is, and
  which window that is;
* ``breakdown``: each category and each group of them;
* ``changes``: each category beside the window before;
* ``surprises``: each plan that came out different, and what they come to;
* ``scope``: the account and the window the page says it is of.

Each category and plan has its names beside its amounts, as the page shows them.
"""

from collections.abc import Iterator
from dataclasses import asdict
from datetime import date

from app.extensions import db
from app.models.user import User
from app.services.balance_at import BalanceContext
from app.services.spending_report_service import (
    SpendingGroupRow,
    SpendingReport,
    SpendingWindow,
    compute_spending_report,
)
from tests.figures.names import fact, fields_of, owners_words, plan_name
from tests.figures.owners import Owner, paydays
from tests.figures.report_days import window_name, windows


def read(owner: Owner) -> "Iterator[tuple[tuple[str, ...], object]]":
    """Yield every figure of every window's report.

    An owner with no account the grid can show has no report, in any window.
    """
    ctx = BalanceContext.build(owner.user_id)
    settings = db.session.get(User, owner.user_id).settings
    payday_of = paydays(ctx)
    for window, selected in windows(ctx):
        report = compute_spending_report(ctx, SpendingWindow(**selected), user_settings=settings)
        if report is not None:
            for parts, value in _figures(report, payday_of):
                yield (window, *parts), value


def _figures(
    report: SpendingReport, payday_of: "dict[int, date]",
) -> "Iterator[tuple[tuple[str, ...], object]]":
    """Yield each figure of one report, by its part and what it is about."""
    for figure, value in fields_of(report.scope, "beside_names", "card_names"):
        yield ("scope", figure), value
    yield ("scope", "beside_names"), "; ".join(report.scope.beside_names) or "none"
    yield ("scope", "card_names"), "; ".join(report.scope.card_names) or "none"
    hero = report.hero
    yield ("hero", "spent_total"), hero.spent_total
    yield ("hero", "moved_total"), hero.moved_total
    for against in ("vs_prior", "vs_average"):
        for figure, value in fields_of(getattr(hero, against)):
            yield ("hero", against, figure), value
    for figure, value in (hero.payment_timing or {}).items():
        yield ("hero", "payment_timing", figure), fact(value)
    for back, point in enumerate(reversed(report.series)):
        yield ("series", f"{back}-back"), fact(point.total)
        yield ("series", f"{back}-back", "window"), fact(
            point.window and window_name(asdict(point.window), payday_of))
    for about, value in _breakdown(report.breakdown):
        yield ("breakdown", *about), value
    for change in report.changes:
        for figure, value in fields_of(change, "category_id"):
            yield ("changes", f"category-{change.category_id}", figure), value
    for row in report.surprises.rows:
        plan = plan_name(row.item_key)
        for figure, value in fields_of(row, "item_key", "money", "payday"):
            yield ("surprises", plan, figure), value
        yield ("surprises", plan, "estimated"), row.estimated
        yield ("surprises", plan, "actual"), row.actual
        yield ("surprises", plan, "delta"), row.delta
    yield ("surprises", "net"), report.surprises.net


def _breakdown(
    groups: "list[SpendingGroupRow]",
) -> "Iterator[tuple[tuple[str, str], object]]":
    """Yield each figure of each group of categories, then of each category in it."""
    for group in groups:
        for figure, value in fields_of(group, "group_name", "items"):
            yield (f"group-{owners_words(group.group_name)}", figure), value
        for item in group.items:
            for figure, value in fields_of(item, "category_id"):
                yield (f"category-{item.category_id}", figure), value
