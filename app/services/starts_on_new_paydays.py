"""
Shekel Budget App -- What starts with a paycheck, once the paydays change

A new price, a change of an item's account, a change of pay and a pay stub are each stored as a
day, and that day is the paycheck's where it is what they start with: Gas $60.00 "from Dec 31",
pay of $2,100.00 from Dec 31's paycheck, the stub of Dec 31's.  With that paycheck paid Dec 30,
each left on Dec 31 would start with Jan 14's, or be the stub of no paycheck.  Worked out here
(:func:`starts_moved`) before anything is written, and stored by :meth:`StartsMoved.restate`,
for a rebuild of the paydays and for one put on another day alike (a Decision on step#7747).
Which day each goes to is :meth:`~app.services.payday_move.PaydayMove.day_taking`'s, as it is
for a change of an item's answer for money left over
(:mod:`app.services.pay_period_lines`).

**A price and an account go only where the item is due on its paydays**: one that repeats by
paycheck or waits for the next payday, and a one-time one nobody gave a day.  Both are asked
by the day a bill is due, so $1,200.00 of rent on the 31st, $1,300.00 "from Dec 31", is
$1,300.00 on Dec 31 whatever day the paycheck came.  **And only from a payday**: their owner
types any day, so rent on another account "from Mar 1", between two paydays, is on it from
Mar 1 whichever paycheck is the first after that (a Decision on step#7747).

**A change of pay and a stub always do**, picked from the paydays: each says what a paycheck is
worked out from, the first one from its day on and those after it.  Two of either that one day
would hold are refused: each is what its owner typed, and neither can be dropped for the other.
Of two prices or accounts the later one is what was last said of every bill from there on, so
it is the one kept.

Services-boundary discipline (``CLAUDE.md`` Architecture): rows and plain values in, a plan
out; no Flask symbol.  :meth:`StartsMoved.restate` is the write, and it never commits.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.salary_pay_entry import SalaryPayEntry
from app.models.salary_profile import SalaryProfile
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import (
    NO_GOALS,
    MoneyAccounts,
    accounts_of,
    write_accounts,
)
from app.services.definition_goals import goals_of
from app.services.goal_splits import SideGoals
from app.services.pay_calendar import payday_covering
from app.services.payday_move import PaydayMove
from app.services.rows_on_a_payday import RowMoved, undated_rows
from app.services.template_amount_service import redate_changes
from app.utils.by_day import ByDay
from app.utils.dates import day_with_year_if_not_this


@dataclass(frozen=True)
class StartsMoved:
    """Each thing that starts with a paycheck and goes to another day with it.

    Attributes:
        prices: Each item with a dated price that moves, and the day each of its dated prices
            is from afterwards.
        accounts: Each item with a change of account that moves, with the accounts and the
            goals it is for afterwards, by day.
        papers: Each pay stub and change of pay that moves, with its payday afterwards, in an
            order in which no two of a job's are ever on one day.
    """

    prices: tuple[
        tuple[
            TransactionTemplate | TransferTemplate, Mapping[TemplateAmountVersion, date],
        ], ...
    ] = ()
    accounts: tuple[
        tuple[
            TransactionTemplate | TransferTemplate, ByDay[MoneyAccounts], ByDay[SideGoals],
        ], ...
    ] = ()
    papers: tuple[tuple[PayStub | SalaryPayEntry, date], ...] = ()

    def restate(self) -> None:
        """Store each on its day, and flush.

        An item's counter advances, since a form open on the old day shows a paycheck that is
        on another; a stub's and a change of pay's do by their own write.
        """
        for item, days in self.prices:
            redate_changes(item, days)
        for item, accounts, goals in self.accounts:
            write_accounts(item, accounts, goals)
            item.bump_for_its_rows()
        db.session.flush()
        for paper, payday in self.papers:
            # One statement each, so the database meets them in this order.
            paper.payday = payday
            db.session.flush()


def starts_moved(
    user_id: int, move: PaydayMove, rows: Iterable[RowMoved],
) -> StartsMoved:
    """Return what *move* does to everything of *user_id*'s that starts with a paycheck.

    Archived items and jobs too: what brings one back reads its days as they stand.

    Args:
        user_id: The owner.
        move: The change.
        rows: What it does to each row (:func:`~app.services.rows_on_a_payday.rows_moved`).

    Returns:
        The :class:`StartsMoved`.

    Raises:
        ValidationError: Two of a job's stubs, or two of its changes of pay, would be on one
            day.
    """
    if move.before is None:
        return StartsMoved()
    dated = _ItemsDated(move, frozenset(
        moved.row.template for moved in rows if moved.stays_before_its_payday
    ))
    prices, accounts = [], []
    for item in _items_with_a_start(user_id):
        days = {
            version: dated.day_of(item, version.effective_date, version.series_number)
            for version in item.amount_versions if version.effective_date is not None
        }
        if any(day != version.effective_date for version, day in days.items()):
            prices.append((item, days))
        stood, goals = accounts_of(item), _goals_of(item)
        goes_to = [
            one.starting(lambda day, item=item: dated.day_of(item, day))
            for one in (stood, goals)
        ]
        if goes_to != [stood, goals]:
            accounts.append((item, *goes_to))
    return StartsMoved(
        prices=tuple(prices), accounts=tuple(accounts), papers=_papers_moved(user_id, move),
    )


def _items_with_a_start(user_id: int) -> list[TransactionTemplate | TransferTemplate]:
    """Return each item of *user_id*'s with a dated price or an account it was on before."""
    return [
        item for model in (TransactionTemplate, TransferTemplate)
        for item in db.session.query(model).options(
            selectinload(model.amount_versions), selectinload(model.ended_accounts),
        ).filter(
            model.user_id == user_id,
            or_(
                model.amount_versions.any(TemplateAmountVersion.effective_date.isnot(None)),
                model.ended_accounts.any(),
            ),
        ).order_by(model.id)
    ]


def _goals_of(item: TransactionTemplate | TransferTemplate) -> ByDay[SideGoals]:
    """Return the goals *item*'s money is for, by day: none for a bill."""
    return goals_of(item) if isinstance(item, TransferTemplate) else NO_GOALS


@dataclass(frozen=True)
class _ItemsDated:
    """What a day an item's price or account starts from becomes.

    Attributes:
        move: The change, with a calendar before it.
        stays: The items with a row that stays due before the payday it is in now: one whose
            paycheck is paid later than it was.
    """

    move: PaydayMove
    stays: frozenset[TransactionTemplate | TransferTemplate]

    def day_of(
        self, item: TransactionTemplate | TransferTemplate, day: date,
        series_number: int | None = None,
    ) -> date:
        """Return the day *item*'s price or account from *day* on is from afterwards.

        **It stands for one of** :attr:`stays`.  A charge a typed balance of its card holds is
        due Dec 31 still, in Jan 2's paycheck, and from Jan 2 on $60.00 would leave it at
        $50.00.  Every other bill of the item is due on a payday, so none is due between the
        two days to read the difference.

        Args:
            item: The item.
            day: The first day it is from.
            series_number: The price's own series, or ``None`` for an account, which every
                schedule the item has had reads.

        Returns:
            :meth:`~app.services.payday_move.PaydayMove.day_taking`'s answer where *day* is a
            payday the item is due on, and *day* itself elsewhere.
        """
        if (
            payday_covering(self.move.before, day) != day or item in self.stays
            or not self._is_due_on(item, day, series_number)
        ):
            return day
        return self.move.day_taking(day)

    def _is_due_on(
        self, item: TransactionTemplate | TransferTemplate, payday: date,
        series_number: int | None,
    ) -> bool:
        """Whether what *item* has in *payday*'s paycheck is due on the payday itself.

        By the terms in force that day, of the schedule the price belongs to.  **One with no
        schedule then is asked by its rows**: a one-time bill nobody gave a day is due on its
        payday by that alone.
        """
        rule = item.recurrence_rule
        terms = [] if rule is None else sorted(
            (one for one in rule.stretches if series_number in (None, one.series_number)),
            key=lambda one: one.from_place,
        )
        if not terms:
            period_id = {day: row_id for row_id, day in self.move.before.paydays}.get(payday)
            return period_id is not None and any(
                row.template is item for row in undated_rows(period_id)
            )
        in_force = [one for one in terms if one.starts_on <= payday]
        newest = in_force[-1] if in_force else terms[0]
        return (
            newest.unit_id == ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)
            or newest.placement_id == ref_cache.period_placement_id(
                PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
            )
        )


def _papers_moved(
    user_id: int, move: PaydayMove,
) -> tuple[tuple[PayStub | SalaryPayEntry, date], ...]:
    """Return each pay stub and change of pay of *user_id*'s that moves (:class:`StartsMoved`)."""
    profiles = db.session.query(SalaryProfile).options(
        selectinload(SalaryProfile.pay_entries), selectinload(SalaryProfile.pay_stubs),
    ).filter(SalaryProfile.user_id == user_id).order_by(SalaryProfile.id)
    return tuple(
        moved for profile in profiles
        for papers, refusal in (
            (profile.pay_entries, _TWO_CHANGES_OF_PAY), (profile.pay_stubs, _TWO_STUBS),
        )
        for moved in _each_on_a_day_of_its_own(papers, move, refusal)
    )


#: Said where two would be on one day: the two days they are on, and the one both would be.
_TWO_STUBS = (
    "Your {first} and {second} pay stubs would both be on {day}, so nothing was changed. "
    "Delete the one that is wrong on the Salary page, and try again."
)
_TWO_CHANGES_OF_PAY = (
    "Your pay from {first} and your pay from {second} would both start on {day}, so nothing "
    "was changed. Remove the one that is wrong on the Salary page, and try again."
)


def _each_on_a_day_of_its_own(
    papers: Iterable[PayStub] | Iterable[SalaryPayEntry], move: PaydayMove, refusal: str,
) -> list[tuple[PayStub | SalaryPayEntry, date]]:
    """Return each of one job's *papers* that moves with its payday, in the order to write them.

    **Those going later first, from the last**, then those going earlier, from the first: each
    day is free by the time one goes to it, which the key of one a payday asks of every
    statement.

    Args:
        papers: The job's stubs, or its changes of pay.
        move: The change.
        refusal: What is said where one day would hold two.

    Raises:
        ValidationError: Where it would.
    """
    goes_to = {}
    held = {}
    for paper in sorted(papers, key=lambda one: one.payday):
        day = move.day_taking(paper.payday)
        if day in held:
            raise ValidationError(refusal.format(
                first=day_with_year_if_not_this(held[day].payday),
                second=day_with_year_if_not_this(paper.payday),
                day=day_with_year_if_not_this(day),
            ))
        held[day] = paper
        goes_to[paper] = day
    moved = [(paper, day) for paper, day in goes_to.items() if day != paper.payday]
    return [
        *(one for one in reversed(moved) if one[1] > one[0].payday),
        *(one for one in moved if one[1] < one[0].payday),
    ]


__all__ = ["StartsMoved", "starts_moved"]
