"""Every figure of each credit card's own page: ``card/<account>/...``.

* ``owed`` and ``owed_on``, and the payments stated under them, ``pays_it`` and ``taken_off``;
* ``unexplained``: what its typed balances are lower by that its records do not explain, the
  day of the last, and what each payment asked about for it would be filled in with;
* ``latest``: the last statement, what pays it and what is left of it;
* ``credit_used``, and ``cycle``, the open cycle's first day and its last;
* ``charged/<day>/<recorded or planned>``: every charge of the cycle on that day, smallest first;
* ``owes/<day>``: what is owed at the end of each day of the page's path, and ``closes`` and
  ``due_dates``, the days marked on it.

A card with no terms has only what it owes and its payments; its ``statement`` reads ``None``.
"""

from collections import defaultdict
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from app.services.account_projection import is_revolving
from app.services.balance_at import BalanceContext
from app.services.card_page import CardPageFigures, CardStatementFigures, card_page_figures
from app.services.card_terms import load_card_term_versions
from tests.figures.names import BETWEEN, facts_in, fact, figures_text
from tests.figures.owners import Owner, accounts_of

#: One figure of a card: the rest of its name, and its value.
_Figure = tuple[tuple[str | date, ...], Decimal | str]


def read(owner: Owner) -> "Iterator[tuple[tuple[int | str | date, ...], Decimal | str]]":
    """Yield every figure of the page of each of the owner's cards."""
    ctx = BalanceContext.build(owner.user_id)
    for account in accounts_of(owner.user_id):
        if is_revolving(account):
            page = card_page_figures(account, ctx, load_card_term_versions(account.id))
            for parts, value in _figures(page):
                yield (account.id, *parts), value


def _figures(page: CardPageFigures) -> "Iterator[_Figure]":
    """Yield what a card owes, its payments, and what its terms decide."""
    yield from facts_in(page, "payments", "unexplained", "went_down", "statement")
    yield from facts_in(page.payments, "taken_off")
    for payment in page.payments.taken_off:
        for parts, value in facts_in(payment, "dated_on"):
            yield ("taken_off", payment.dated_on, *parts), value
    if page.unexplained is None:
        yield ("unexplained",), fact(None)
    else:
        yield ("unexplained", "by"), page.unexplained.lower_by
        yield ("unexplained", "on"), fact(page.unexplained.read_on)
        for payment in page.unexplained.asks({}):
            asks = payment.amount if payment.yes.sent is None else payment.yes.sent
            yield ("unexplained", "asks", payment.dated), asks
    if page.went_down is None:
        yield ("went_down",), fact(None)
    else:
        yield ("went_down", "by"), page.went_down.by
        yield ("went_down", "on"), fact(page.went_down.on)
    if page.statement is None:
        yield ("statement",), fact(None)
    else:
        yield from _of_its_terms(page.statement)


def _of_its_terms(statement: CardStatementFigures) -> "Iterator[_Figure]":
    """Yield the last statement, the open cycle and its charges, and the path day by day."""
    yield from facts_in(statement, "purchases", "day_path")
    cycle = statement.purchases.cycle
    yield ("cycle", "opens"), fact(cycle.opens)
    yield ("cycle", "closes"), fact(cycle.closes)
    charged = defaultdict(list)
    for charge in statement.purchases.charges:
        charged[charge.on, "recorded" if charge.recorded else "planned"].append(charge.owed)
    for (day, how), amounts in charged.items():
        yield ("charged", day, how), figures_text(sorted(amounts))
    path = statement.day_path
    for day, owed in path.owed_by_day:
        yield ("owes", day), owed
    yield ("closes",), BETWEEN.join(fact(day) for day in path.closes)
    yield ("due_dates",), BETWEEN.join(fact(day) for day in path.due_dates)
