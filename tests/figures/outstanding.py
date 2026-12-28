"""What has not reached the bank yet: ``outstanding/<account>/...``, the reconcile list.

* ``outstanding/<account>/<purchases' count or total>`` and
  ``outstanding/<account>/settles/<noun>/<count or total>``: what the list says it offers in all;
* ``outstanding/<account>/<plan>/settle/<figure>``: ticking a plan itself, what that would book
  and the day the forecast has it on;
* ``outstanding/<account>/<plan>/bought/<day>``: every purchase in the plan made that day and
  not seen by the bank, smallest first.

A purchase is a movement, so it is named by its plan and its day and never by its id.  What a plan
or a purchase is called is not read (step#6509).
"""

from collections import defaultdict
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from app.routes.accounts.reconcile import reconcile_statement
from app.services.account_resolver import holds_anchored_cash
from app.services.balance_at import BalanceContext
from app.services.reconcile_service import OutstandingGroup, outstanding_set
from tests.figures.names import facts_in, fields_of, figures_text, plan_name
from tests.figures.owners import Owner, accounts_of

#: What a tick is named by, and what its caption asks about a typed balance, the card's or the
#: one its other account was opened with, whose amount the page family reads.
_NOT_FIGURES = ("key", "balance_question", "opening_question")


def read(owner: Owner) -> "Iterator[tuple[tuple[int | str | date, ...], Decimal | str]]":
    """Yield what each account's list offers against the last balance typed for it.

    An account of a kind that has no such list has none, nor one no balance was ever typed for.
    """
    ctx = BalanceContext.build(owner.user_id)
    for account in accounts_of(owner.user_id):
        if not holds_anchored_cash(account):
            continue
        statement = reconcile_statement(account, ctx)
        if statement is None:
            continue
        offered = outstanding_set(statement, ctx)
        for parts, value in facts_in(offered, "groups"):
            yield (account.id, *parts), value
        for group in offered.groups:
            for parts, value in _offers(group):
                yield (account.id, plan_name(group.key), *parts), value


def _offers(group: OutstandingGroup) -> "Iterator[tuple[tuple[str | date, ...], Decimal | str]]":
    """Yield the plan's own tick, where it has one, and its purchases by day."""
    if group.settle is not None:
        for figure, value in fields_of(group.settle, *_NOT_FIGURES):
            yield ("settle", figure), value
    bought = defaultdict(list)
    for purchase in group.purchases:
        bought[purchase.purchased_on].append(purchase.amount)
    for day, amounts in bought.items():
        yield ("bought", day), figures_text(sorted(amounts))
