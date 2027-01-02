"""
Shekel Budget App -- Joining two items that come to share a name into one row

ruling#8003 ("4B"): where a row renamed, or a repeating item added, has a name already in use,
Shekel asks and then joins the two (step#6532).  The page that asks is the route's
(:mod:`app.routes.templates._join`); which of them stays, what the joined row says and why two
cannot be joined are decided here, from the items as the save leaves them.

**The one that repeats stays, else the one that had the name** (a Decision on step#6532), with
its schedule, its answer for money left over and who sees it.  So the one that goes is never one
that repeats: two that do each plan what is owed, and one row has one schedule.

**What was paid, and when, stays as it is.**  Each purchase of the one that goes takes the other's
name and category and keeps its amount, its account, its day and its bank match, so no balance
moves.  Two amounts set aside in one paycheck stay two, each worth what it was.

**A paycheck from before the joined row had anything keeps what it said about money left over**
(the same Decision): a bill from January on leaves June's purchases in the spending money they were
bought from.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, sentences out, no Flask import.
:meth:`Join.make` MUTATES and FLUSHES and does NOT commit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import definition_delete, statement_match
from app.services.card_row_dates import dates_once_turned
from app.services.definition_accounts import accounts_of
from app.services.item_of_a_name import ItemName, item_named
from app.services.leftover_setting_service import (
    restate_changes,
    what_only_an_envelope_holds,
)
from app.services.one_off import PlacedDates, refusal_of_one_it_runs, state_dates
from app.utils.balance_predicates import is_projected
from app.utils.dates import day_with_year_if_not_this
from app.utils.leftover import LeftoverChange, LeftoverSetting


@dataclass(frozen=True)
class Join:
    """Two items of one name, and what joining them makes.

    Attributes:
        saved: The one being saved, as the save leaves it.
        there: The one that has the name already.
        since: The first day of the first paycheck the one that stays has anything in, or of the
            current one where it has nothing yet.
        purchases: Every row of the one that goes, hidden ones too, the earliest paycheck first.
    """

    saved: TransactionTemplate
    there: TransactionTemplate
    since: date
    purchases: tuple[Transaction, ...]

    @property
    def stays(self) -> TransactionTemplate:
        """Return the item the joined row is."""
        return self.saved if self.saved.recurs else self.there

    @property
    def goes(self) -> TransactionTemplate:
        """Return the item whose purchases the joined row takes."""
        return self.there if self.saved.recurs else self.saved

    @property
    def setting(self) -> LeftoverSetting:
        """Return what the joined row says happens to money left over, paycheck by paycheck.

        The setting of the one that stays, where each earlier purchase reads the same by it.
        Else what the one that goes said, until :attr:`since`.
        """
        kept, was = self.stays.leftover_setting, self.goes.leftover_setting
        if all(
            kept.answer_on(row.payday) == was.answer_on(row.payday)
            for row in self.purchases if row.payday < self.since
        ):
            return kept
        before = LeftoverSetting(was.first, tuple(
            change for change in was.changes if change.effective_date < self.since
        ))
        from_then_on = tuple(
            change for change in kept.changes if change.effective_date > self.since
        )
        answer = kept.answer_on(self.since)
        if before.answer_on(self.since) != answer:
            from_then_on = (LeftoverChange(self.since, answer), *from_then_on)
        return LeftoverSetting(before.first, before.changes + from_then_on)

    def refusal(self) -> str | None:
        """Return why the two cannot be one row, or ``None`` where they can."""
        for item in (self.there, self.saved):
            runs_itself = refusal_of_one_it_runs(item)
            if runs_itself is not None:
                return runs_itself
        if self.goes.recurs:
            return "Both repeat, and a row has one schedule, so they can't be joined."
        if any(row.is_deleted for row in self.purchases):
            return (
                f"{self._says_goes} is in the Archived list with something unpaid in it. "
                "Bring it back or delete it on the Recurring page first."
            )
        return self._refusal_of_a_purchase()

    def _refusal_of_a_purchase(self) -> str | None:
        """Return why one of the purchases cannot go in the row that stays, or ``None``.

        An unpaid one on another account than that row is on in its paycheck, which joined it
        would leave; or one holding what only spending money does in a paycheck where that row
        is a bill.
        """
        accounts, setting = accounts_of(self.stays), self.setting
        for row in self.purchases:
            paycheck = f"the {day_with_year_if_not_this(row.payday)} paycheck"
            account_id = accounts.on(row.day_off_a_card).account_id
            if is_projected(row) and account_id != row.account_id:
                return (
                    f"{self._says_goes} has something unpaid on {row.account.name} in "
                    f"{paycheck}, but {self._says_stays} is on another account then."
                )
            held = (
                None if setting.is_envelope_on(row.payday) else what_only_an_envelope_holds(row)
            )
            if held is not None:
                return (
                    f"{self._says_goes} {held.in_the_paycheck} {paycheck}, but "
                    f"{self._says_stays} is a bill then, and a bill can't hold any."
                )
        return None

    @property
    def _says_goes(self) -> str:
        """Return the words for the one that goes, at the start of a sentence."""
        if self.goes is self.saved:
            return self.saved.name
        return f"The {self.there.name} row you already have"

    @property
    def _says_stays(self) -> str:
        """Return the words for the one that stays, inside a sentence."""
        if self.stays is self.saved:
            return "the one you are saving"
        return f"the {self.there.name} row you already have"

    def make(self) -> None:
        """Put every purchase of the one that goes in the one that stays, and delete the first.

        **In one statement**, because money carried from one purchase to another is held to one
        item (``fk_transactions_rolled_into``), which the database asks as the statement ends.
        Each purchase's counter advances, so a window open on one is told it is out of date.
        An unpaid one that turns from a bill into spending money, or back, is dated as an answer
        that turns it dates it (:func:`~app.services.card_row_dates.dates_once_turned`).

        A merchant's answer that names the one that goes names the one that stays, and a forecast
        written down before reads it as that one
        (:func:`~app.services.definition_delete.end_in_another`).
        """
        goes, stays, setting = self.goes, self.stays, self.setting
        turned = [
            (row, dates_once_turned(row, is_envelope=setting.is_envelope_on(row.payday)))
            for row in self.purchases
            if is_projected(row)
            and row.tracks_purchases != setting.is_envelope_on(row.payday)
        ]
        for row, dates in turned:
            state_dates(row, PlacedDates(dates.due_date, dates.on_card_from))
        if setting != stays.leftover_setting:
            restate_changes(stays, setting)
        db.session.flush()
        db.session.query(Transaction).filter(Transaction.template_id == goes.id).update(
            {
                Transaction.template_id: stays.id,
                Transaction.name: stays.name,
                Transaction.category_id: stays.category_id,
                Transaction.version_id: Transaction.version_id + 1,
            },
            synchronize_session=False,
        )
        for row in self.purchases:
            db.session.expire(row)
        statement_match.answer_with_another(goes, stays)
        db.session.expire(goes)
        definition_delete.end_in_another(goes, stays)
        db.session.flush()


def join_for(
    saved: TransactionTemplate, called: ItemName, *, this_payday: date,
) -> Join | None:
    """Return the join a save of *saved* asks for, or ``None`` where nothing else has its name.

    Args:
        saved: The item, as the save leaves it but for a name or category not written yet.
        called: What makes it the one of its name once it is saved.
        this_payday: The first day of the current paycheck.

    Returns:
        The join, which :meth:`Join.refusal` may still refuse.
    """
    there = item_named(called, besides=saved)
    if there is None:
        return None
    stays, goes = (saved, there) if saved.recurs else (there, saved)
    first = db.session.query(func.min(PayPeriod.start_date)).join(
        Transaction, Transaction.pay_period_id == PayPeriod.id,
    ).filter(Transaction.template_id == stays.id).scalar()
    purchases = (
        db.session.query(Transaction)
        .join(PayPeriod, PayPeriod.id == Transaction.pay_period_id)
        .filter(Transaction.template_id == goes.id)
        .order_by(PayPeriod.start_date, Transaction.id)
    )
    return Join(
        saved=saved, there=there, since=this_payday if first is None else first,
        purchases=tuple(purchases),
    )


__all__ = ["Join", "join_for"]
