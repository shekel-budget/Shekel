"""
Shekel Budget App -- What adding an amount to a row by hand does, in one paycheck

ruling#7985: "I would like to use the Add Transaction button to add an ad-hoc transaction to an
existing row or create a new row".  ruling#8002: one added to spending money "would fit inside
the $600 almost all the time.  I don't need it to ask".  So what an amount is turns on the row
and on what stands in that paycheck, and this is the one answer (:func:`what_adding_does`,
step#6532): Add Transaction says it before Add is pressed, and the save asks it again.

* **Money set aside takes a purchase**, which comes out of it: $40.00 added to Groceries, with
  $264.00 of its $600.00 spent, leaves $296.00.
* **Where nothing is set aside the amount is**, as a new row's is.
* **A bill, or money coming in, is one more of the row's**, beside whatever is there.

**Which rows he has that a typed name could mean** is :func:`rows_he_has`, and which empty
boxes of a page take an amount is :func:`boxes_that_take_one`.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data and rows in, plain values
out; no Flask import, no write and no clock.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import selectinload

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import money_by_key
from app.services.definition_accounts import accounts_of
from app.services.grid_box import BoxKey, BoxSums, GridBox, grid_boxes, sums_of
from app.services.grid_view_service import RowKey
from app.services.money_moved import may_count_in, recorded_load
from app.services.one_off import refusal_of_one_it_runs, those_it_runs
from app.services.pay_calendar import DerivedPeriod
from app.services.plan_parts import PlanPart, plan_parts
from app.services.planned_and_spent import PlannedAndSpent
from app.services.status_seam import closed_at_one_amount
from app.utils.balance_predicates import is_projected
from app.utils.names import name_key, name_key_clause


@dataclass(frozen=True)
class Adding:
    """What an amount added to an item does in one paycheck.

    Attributes:
        item: The item.
        paycheck: The paycheck.
        account: The account the item is on then, which the amount is planned on.
        is_set_aside: Whether the item's money is set aside there, and not a bill's or income.
        bought_from: The plan that takes the amount as a purchase, or ``None`` where the
            amount is a plan of its own.
        money: What *bought_from* was to cost in the paycheck and what was spent on it there;
            ``None`` beside none.  What is left of it is all there.
        standing: What its box on the grid comes to, or ``None`` where nothing in it counts.
    """

    item: TransactionTemplate
    paycheck: DerivedPeriod
    account: Account
    is_set_aside: bool
    bought_from: Transaction | None = None
    money: PlannedAndSpent | None = None
    standing: BoxSums | None = None

    @property
    def there(self) -> Decimal | None:
        """What its box on the grid says it comes to, or ``None`` where that is empty."""
        return None if self.standing is None else self.standing.total

    @property
    def is_planned_there(self) -> bool:
        """Whether any of what is there was for this paycheck.

        And not all of it bought in this paycheck with another one's money (step#6537).
        """
        return self.standing is not None and any(
            part.is_own for part in self.standing.box.live
        )

    @property
    def is_closed(self) -> bool:
        """Whether the plan that takes it is closed: it joins what was bought, not what is left."""
        return self.bought_from is not None and not is_projected(self.bought_from)

    def day_bought(self, today: date) -> date | None:
        """Return the day a purchase here was bought where nobody says one, if it can be known.

        Today, but in a paycheck that has ended, where it is ``None`` and has to be said: a
        purchase shows in the paycheck of its day (ruling#8017), so one dated today would leave
        the paycheck it was added in.

        Args:
            today: The owner's day.
        """
        return None if self.paycheck.end_date < today else today


def what_adding_does(
    item: TransactionTemplate, paycheck: DerivedPeriod, ctx: BalanceContext,
) -> Adding:
    """Return what an amount added to *item* by hand does in *paycheck*.

    Args:
        item: The owner's item, archived or not: one he adds to stays archived.
        paycheck: A saved paycheck of theirs.
        ctx: The owner's read pass, opened after whatever the request wrote.

    Raises:
        ValidationError: Where Shekel makes the item's rows itself
            (:func:`~app.services.one_off.refusal_of_one_it_runs`).
    """
    refusal = refusal_of_one_it_runs(item)
    if refusal is not None:
        raise ValidationError(refusal)
    box = _its_box_in(item, paycheck, ctx)
    standing = () if box is None else box.live
    money = money_by_key([part.item for part in standing], ctx.amounts())
    takes = _the_one_that_takes_it(standing, money)
    return Adding(
        item=item,
        paycheck=paycheck,
        account=db.session.get(
            Account, accounts_of(item).on(paycheck.start_date).account_id,
        ),
        is_set_aside=item.leftover_setting.is_envelope_on(paycheck.start_date),
        bought_from=None if takes is None else takes.item,
        money=None if takes is None else takes.against(money[takes.item.id]),
        standing=sums_of(box, money, {}) if standing else None,
    )


def _its_box_in(
    item: TransactionTemplate, paycheck: DerivedPeriod, ctx: BalanceContext,
) -> GridBox | None:
    """Return the box of the grid that *item*'s row has in *paycheck*, or ``None`` if it is empty.

    Its row is the one under the category it is in now, where what is added shows.  One paid
    under another category before it was moved stays in that heading's row, and is no part of it.

    Args:
        item: The item.
        paycheck: The paycheck.
        ctx: The owner's read pass.
    """
    plans = db.session.query(Transaction).options(recorded_load()).filter(
        Transaction.template_id == item.id,
        Transaction.scenario_id == ctx.scenario_id,
        may_count_in(Transaction, [paycheck.period_id], ctx.calendar()),
        Transaction.is_deleted.is_(False),
    ).order_by(Transaction.id).all()
    return next(
        (
            box for box in grid_boxes(plan_parts(plans, ctx))
            if box.row.category_id == item.category_id and box.paycheck == paycheck
        ),
        None,
    )


def _the_one_that_takes_it(
    standing: Iterable[PlanPart], money: Mapping[int, PlannedAndSpent],
) -> PlanPart | None:
    """Return which of the plans standing in a paycheck takes a purchase, or ``None``.

    Decisions on step#6532: an open one before a closed one, and of several the one with the
    most left, so none goes over while another stands untouched; ties go to the earliest due.
    A closed one takes it as its own window lets it (**ruling#4901**), but for one closed at a
    single amount: a purchase there would take that amount's place, where this one is beside it.

    **Only money set aside in this paycheck** (step#6537).  $40.00 of the next paycheck's
    groceries bought in this one stands here too, and what is left of them is the next one's.

    Args:
        standing: What stands there that counts.
        money: ``{plan id: its figures}``, over each of them.
    """
    takes = [
        part for part in standing
        if part.is_own and part.item.tracks_purchases and not closed_at_one_amount(part.item)
    ]
    return min(
        takes,
        key=lambda part: (
            not is_projected(part.item), -money[part.item.id].left, part.item.due_date,
            part.item.id,
        ),
        default=None,
    )


def rows_he_has(
    user_id: int, account_ids: Collection[int], name: str, *, whole: bool,
) -> list[TransactionTemplate]:
    """Return the items a typed *name* could mean, those whose name begins with it first.

    An archived one is among them, since what is added under its name goes in its row
    (ruling#6571), and one Shekel runs itself is not, since nothing is added to it by hand.

    Of two of one name, the one money goes out of is before the one it comes in by (a Decision on
    step#6532), since the first is where the keyboard is put when he has to say which.

    Args:
        user_id: Their owner.
        account_ids: The accounts the page shows, which its window adds to.
        name: What is typed so far.  None of them where it is blank.
        whole: Whether to answer those called exactly that, capitals and extra spaces aside
            (:mod:`app.utils.names`), and not each whose name holds it.
    """
    typed = name_key(name)
    if not typed:
        return []
    called = name_key_clause(TransactionTemplate.name)
    found = db.session.query(TransactionTemplate).options(
        # What says an item is a paycheck (``one_off.those_it_runs``).
        selectinload(TransactionTemplate.salary_profiles),
    ).filter(
        TransactionTemplate.user_id == user_id,
        TransactionTemplate.newest_account_id.in_(account_ids),
        called == typed if whole else called.contains(typed, autoescape=True),
    ).all()
    it_runs = those_it_runs(found)
    return sorted(
        (item for item in found if item.id not in it_runs),
        key=lambda item: (
            not name_key(item.name).startswith(typed), name_key(item.name), item.is_income,
            item.id,
        ),
    )


def boxes_that_take_one(
    rows: Iterable[RowKey], periods: Iterable[DerivedPeriod], account_ids: Collection[int],
) -> frozenset[BoxKey]:
    """Return which boxes of a page an amount can be added to, were they empty.

    Not a transfer's, whose money is a transfer's; not one of an item Shekel runs itself; not
    one under a category its item has since left, where what is added would show in another
    row; and not one in a paycheck where the item is on an account the page does not show (a
    Decision on step#6532).

    Args:
        rows: The page's rows.
        periods: The paychecks it shows.
        account_ids: The accounts it shows.
    """
    periods = tuple(periods)
    items = {row.row: row.item for row in rows if row.item is not None}
    it_runs = those_it_runs(list(items.values()))
    return frozenset(
        BoxKey(row, period.period_id)
        for row, item in items.items()
        if item.id not in it_runs and item.category_id == row.category_id
        for period in periods
        if accounts_of(item).on(period.start_date).account_id in account_ids
    )


__all__ = [
    "Adding",
    "boxes_that_take_one",
    "rows_he_has",
    "what_adding_does",
]
