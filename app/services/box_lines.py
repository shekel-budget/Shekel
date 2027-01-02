"""
Shekel Budget App -- What the list of a box says of each thing in it.

A press on a box of several lists what it holds (ruling#7985): each purchase's day, its
amount, the account it was on and what the bank calls it, which is how three purchases under
one name are told apart.  A companion's page lists the same (ruling#8074), but for the bank's
words: they are shown no bank line of the owner's (rulings **R-CC130**, **R-CC132**).

**A line's amount is the very figure the box's total adds up** (:func:`~app.services.grid_box
.left_of`), so the lines of a list always come to the total above them.

**Its day is the one its own window says**, which a press on the line opens: the day it was
closed, else the last day any of it was paid or bought.  Of a plan paid in several paychecks
(step#6537) the line is what was paid in this one, and its day is that money's.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask symbol and no write.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.services.grid_box import GridBox, left_of
from app.services.hand_paid_bills import HandPaidMark
from app.services.money_moved import matches_of
from app.services.movement_account import OwnerAccounts
from app.services.plan_parts import PartKey, PlanPart
from app.services.planned_and_spent import PlannedAndSpent
from app.services.statement_match import merchant_label
from app.utils.balance_predicates import is_cancelled


@dataclass(frozen=True)
class BoxLine:
    """One thing a box holds, as its list draws it.

    Attributes:
        part: What its plan has in the paycheck.
        left: What is still to be paid or spent on it: ``0`` once it is finished or cancelled.
        accounts: What its owner calls each account its money moved through, or the one it is
            planned on while none has.
        store: What the bank calls the one thing recorded for it, or what its owner called a
            purchase no bank line is matched to, or any purchase on a companion's page;
            ``None`` for nothing recorded, and for several.
        mark: How it stands, where it is a bill its owner pays by hand.
    """

    part: PlanPart
    left: Decimal
    accounts: tuple[str, ...]
    store: str | None
    mark: HandPaidMark | None

    @property
    def amount(self) -> Decimal:
        """What the box's total counts for it: what was paid or spent, and what is left."""
        return self.part.spent + self.left

    @property
    def is_cancelled(self) -> bool:
        """Whether it counts for nothing (ruling#6683)."""
        return is_cancelled(self.part.item)

    @property
    def is_finished(self) -> bool:
        """Whether it is paid, received or closed."""
        return self.part.settled is not None

    @property
    def day(self) -> date | None:
        """The day it was paid, received or closed; ``None`` while it is not."""
        if not self.is_finished:
            return None
        if self.is_closed:
            return self.part.item.closed_on
        return max(share.happened.day for share in self.part.recorded)

    @property
    def is_closed(self) -> bool:
        """Whether it was closed rather than paid, as spending money is.

        Not of what was bought in another paycheck than its plan's own, which was spent there
        whether or not the plan is closed yet.
        """
        return self.is_finished and self.part.is_own and self.part.item.closed_on is not None

    @property
    def is_refund(self) -> bool:
        """Whether it is money that came back for an expense."""
        return self.is_finished and not self.part.item.is_income and self.amount < 0

    @property
    def can_be_paid(self) -> bool:
        """Whether the list offers its Paid: a bill or a deposit nobody has marked yet.

        Spending money is closed in its own window, which asks what becomes of the rest.
        """
        return not (
            self.is_finished or self.is_cancelled or self.part.item.tracks_purchases
        )


def lines_of(
    box: GridBox,
    money: Mapping[int | tuple[int, int], PlannedAndSpent],
    marks: Mapping[PartKey, HandPaidMark],
    owner: OwnerAccounts,
    *, shows_the_bank: bool,
) -> list[BoxLine]:
    """Return what the list of *box* draws, the earliest paid first.

    Then what is not paid yet, in the order the box holds it, and the cancelled last.

    Args:
        box: The box.
        money: What each plan in it was to cost and what was used of it
            (:func:`~app.services.cash_ledger.money_by_key`).
        marks: The marks of the bills its owner pays by hand
            (:func:`~app.services.hand_paid_bills.marks_by_part`).
        owner: The accounts of the plans' owner
            (:func:`~app.services.movement_account.owner_accounts`).
        shows_the_bank: Whether whoever reads it is shown what the bank calls a thing: the
            owner is, and a companion is not.
    """
    stores = _stores_of(box.parts, shows_the_bank=shows_the_bank)
    lines = [
        BoxLine(
            part=part,
            left=left_of(part, money),
            accounts=_accounts_of(part, owner),
            store=stores.get(part.key),
            mark=marks.get(part.key),
        )
        for part in box.parts
    ]
    # What is not paid has no day, so it is after all that is.
    return sorted(lines, key=lambda line: (line.is_cancelled, line.day or date.max))


def _accounts_of(part: PlanPart, owner: OwnerAccounts) -> tuple[str, ...]:
    """Return what *owner* calls each account *part*'s money is on, each once.

    Args:
        part: What one plan has in the paycheck.
        owner: The plan's owner's accounts.
    """
    ids = [share.side.account_id for share in part.recorded] or [part.item.account_id]
    return tuple(owner.by_id[account_id].name for account_id in dict.fromkeys(ids))


def _stores_of(
    parts: Collection[PlanPart], *, shows_the_bank: bool,
) -> dict[PartKey, str]:
    """Return what to call the one thing recorded for each of *parts*, where one was.

    Args:
        parts: What some plans have in one paycheck.
        shows_the_bank: As :func:`lines_of`'s.
    """
    alone = {part.key: part.recorded[0] for part in parts if len(part.recorded) == 1}
    matches = (
        matches_of([share.side.id for share in alone.values()]) if shows_the_bank else {}
    )
    said = {
        line.id: merchant_label(line.merchant_name, line.description)
        for line in db.session.scalars(
            select(BankStatementLine).where(
                BankStatementLine.id.in_(
                    [match.line.line_id for match in matches.values()],
                ),
            )
        ).unique()
    } if matches else {}
    stores = {}
    for key, share in alone.items():
        match = matches.get(share.side.id)
        if match is not None:
            stores[key] = said[match.line.line_id]
        elif share.is_purchase:
            stores[key] = share.name
    return stores


__all__ = ["BoxLine", "lines_of"]
