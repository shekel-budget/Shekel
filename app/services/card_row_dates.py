"""
Shekel Budget App -- the dates a pass writes on a repeating row, on a card and off it

**Ruling plan#4836**: each row of a repeating bill, or of a standing transfer, saves the
day it came onto its card (``on_card_from``), and its due date is worked out from that
day: the later of it and the day the rule gives the row
(:func:`~app.services.card_today.day_on_a_card`, which says what a row dated earlier
costs).  A pass works every unheld row's date out again from the rule, so a day kept
nowhere is lost on the next rename: the rule names the paycheck's first day, or a day of
the month already past, and a true-up made since holds the row.

:class:`RowDating` is which day that is, for one definition in one pass.  Both engines ask
it of every row they write, so the two kinds cannot come to date one differently.  What it
answers for a row a card counts from its date:

* **A row the create form makes is on the card from the "Starts on" day typed** (ruling
  **plan#4837**), which is today where the box was left alone.  Typed Jan 18 on Jan 22 it
  is dated Jan 18, where a paycheck's repeat stores only the payday, Jan 16 (R-R16).
* **A row already on the card keeps its day**, through a rename, a new price or a new
  repeat: "Later edits can't change it."
* **A row an edit moves onto the card is on it from today** (rulings plan#2965,
  plan#4598).
* **A row an edit adds is on it from the start typed in that edit**, or from today where
  the edit typed none.
* **A row a pass that is no save adds is on it from its own day**, or from today where
  that is still ahead: a paycheck the schedule gained, an unarchive, a card payment the
  card's new terms move to another day.  The bill was there already, so a paycheck
  recorded late is not dated late, and a payment due on the 20th stays due then.

**Off a card the day is ``None``** and the rule's day stands, as it does for an envelope,
which no card counts from its date (``balance_at._cash_plan._day_it_counts_from``), and
for the card's own worked-out payment, whose rows are placed by its repeat (rulings
plan#2669, plan#2671).

It reads today's date through :func:`~app.services.card_today.today_on_a_card` and the
definition's account by primary key; it writes nothing and imports no Flask.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import NamedTuple

from app.extensions import db
from app.models.account import Account
from app.models.recurrence_rule import RecurrenceRule
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.card_today import day_on_a_card, today_on_a_card
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import compute_due_date


class RowDates(NamedTuple):
    """The two dates a definition's pass writes on one row.

    Attributes:
        due_date: The day the row is due.
        on_card_from: The day it came onto its card, ``None`` for a row no card counts
            from its date.
    """

    due_date: date
    on_card_from: date | None


def _destination_id(
    side: TransactionTemplate | TransferTemplate | Transaction | Transfer,
) -> int:
    """Return the account a card would count *side* on: a transfer's destination, else its own.

    A card is refused as a transfer's source
    (``transfer_service._validation._reject_unmodeled_source``), so only the account the
    money arrives at can be one.

    Args:
        side: A definition or one of its rows.

    Returns:
        The account's id, off the column an edit writes rather than a relationship it
        may have left stale.
    """
    if isinstance(side, (Transfer, TransferTemplate)):
        return side.to_account_id
    return side.account_id


def _today_its_card_counts_from(
    definition: TransactionTemplate | TransferTemplate,
) -> date | None:
    """Return the owner's day where a card counts *definition*'s rows by date, else ``None``.

    Args:
        definition: The transaction or transfer template, any edit of it applied.

    Returns:
        :func:`~app.services.card_today.today_on_a_card`'s answer, and ``None`` for the
        card's own worked-out payment.
    """
    account = db.session.get(Account, _destination_id(definition))
    if isinstance(definition, TransactionTemplate):
        return today_on_a_card(account, is_envelope=definition.is_envelope)
    today = today_on_a_card(account)
    # The settings are read only for a transfer into a card: no other has any.
    if today is None or definition.card_payment_settings is not None:
        return None
    return today


@dataclass(frozen=True)
class RowDating:
    """How one pass dates the rows of one definition.

    Attributes:
        rule: The definition's recurrence rule, or ``None`` when it does not repeat.
        account_id: The account its rows are on, a transfer's destination.
        today: The owner's day where that account is a card counting these rows from
            their dates, else ``None``, and then every row takes its rule's day.
        comes_on: The day the rows this pass adds come onto the card, or ``None`` where
            the pass is no save of the definition
            (:attr:`~app.services.generation_schedule.GenerationSchedule.comes_on`).
    """

    rule: RecurrenceRule | None
    account_id: int
    today: date | None
    comes_on: date | None

    @classmethod
    def of(
        cls, definition: TransactionTemplate | TransferTemplate, *,
        comes_on: date | None = None,
    ) -> RowDating:
        """Return how a pass over *definition* dates its rows.

        Args:
            definition: The transaction or transfer template, any edit of it applied.
            comes_on: See :attr:`comes_on`.

        Returns:
            The :class:`RowDating`.
        """
        return cls(
            rule=definition.recurrence_rule,
            account_id=_destination_id(definition),
            today=_today_its_card_counts_from(definition),
            comes_on=comes_on,
        )

    def of_an_added_row(self, occurrence: date, period: DerivedPeriod) -> RowDates:
        """Return the dates of a row a pass adds to its definition.

        Args:
            occurrence: The date it answers.
            period: The paycheck it is funded in.

        Returns:
            Its :class:`RowDates`: from the day the save states, else from its own day,
            or today while that is ahead.
        """
        rule_day = compute_due_date(self.rule, occurrence, period)
        if self.today is None:
            return RowDates(rule_day, None)
        return _dates_since(
            min(self.today, rule_day) if self.comes_on is None else self.comes_on,
            rule_day,
        )

    def of_a_kept_row(
        self, row: Transaction | Transfer, period: DerivedPeriod,
    ) -> RowDates:
        """Return the dates an edit leaves on *row*, whose occurrence its rule still names.

        **A row on the card with no day saved was not counted from its date until now**:
        its envelope box has just been unticked, or its account has just become a card.
        So it comes on today, as one arriving from another account does.

        Args:
            row: The row, before any write.
            period: The paycheck the rule funds its occurrence in, which is not the one
                it sits in when its owner moved it.

        Returns:
            Its :class:`RowDates`.
        """
        rule_day = compute_due_date(self.rule, row.occurs_on, period)
        if self.today is None:
            return RowDates(rule_day, None)
        if row.on_card_from is not None and _destination_id(row) == self.account_id:
            return _dates_since(row.on_card_from, rule_day)
        return _dates_since(self.today, rule_day)

    def of_a_row_put_here(self, row: Transaction | Transfer) -> RowDates:
        """Return the dates of *row*, put on the definition's account by no rule's pass.

        For a row changed by hand that its owner moves with its bill, a deleted one
        brought back with it, and a definition's that does not repeat.  Its own date
        stands where no rule's does: one already past is today (ruling plan#2965), one
        ahead stays.

        Args:
            row: The row, before any write.

        Returns:
            Its :class:`RowDates`; *row*'s own where it is on that account already.
        """
        if _destination_id(row) == self.account_id:
            return RowDates(row.due_date, row.on_card_from)
        if self.today is None:
            return RowDates(row.due_date, None)
        return _dates_since(self.today, row.due_date)


def _dates_since(since: date, day: date) -> RowDates:
    """Return the dates of a row on its card since *since*, due on *day* off one."""
    return RowDates(day_on_a_card(day, since), since)


__all__ = ["RowDates", "RowDating"]
