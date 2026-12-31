"""WHICH DAY EACH OF A DEFINITION'S ROWS CAME ONTO ITS CARD -- what the books compare.

Plan step ``credit_card:CC-6``, its task#4849 (finding#4848;
**ruling#4836**, **ruling#4837** and **ruling#4879**).  A repeating row on a card is due the
later of its repeat's day and the day it came onto the card, and the books compare the day
a row is due (ruling **R-PC86**).  The recurrence walk decides which occurrences the books
drop and reads no row, so this module reads those days for it:
:func:`definition_card_days`, laid on the resolved recurrence beside the books floor and
the due dates by the one composition (:func:`~app.services.balance_at.resolved_with_books`).

**It decides no day.**  Which day a row came on is
:class:`~app.services.card_row_dates.RowDating`'s answer, the one the passes write rows
by, so the walk and the writers cannot date one row two ways; what the definition's save
says of a row it adds is :class:`~app.services.recurrence.RowsComeOn`'s.  This module is
the reading: which rows, and once.

**Only rows answering an occurrence on or before the books' opening are read.**  A row is
never due before its occurrence (``recurrence._row_day.date_row``) and a card only moves
its day later, so the books hold no later row whatever day it came on.  Hidden and settled
rows are read too: an unarchive asks whether the books hold a hidden row, and a revert
whether they hold a paid one.  So is what a deleted month keeps of its row
(:func:`~app.services.deleted_occurrences.cards_they_were_on`): the item's page asks whether the
books would hold it, brought back.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain values
out; no Flask symbol and no writes.  **It reads the owner's day**, through ``RowDating``:
a row its definition would bring onto the card, and has not yet, comes on today.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.card_row_dates import OnItsAccount, RowDating
from app.services.definition_accounts import accounts_of, moves_money_in
from app.services.deleted_occurrences import cards_they_were_on
from app.services.recurrence import CardDays, RowsComeOn
from app.utils.by_day import ByDay


@dataclass(frozen=True)
class CardRowMemo:
    """What one pass has read of cards and of the rows on them, filled as it is asked.

    Attributes:
        accounts: ``account id -> Account`` for every destination asked about
            (:meth:`account`).  **Held so the session keeps it**: the identity map holds
            weak references, so a page reading fifty definitions over one account would
            otherwise load it fifty times.
        rows: ``(definition model, card id, opening day) -> {definition id:
            {what the row answers: (the account it is on, the day it saved)}}``, one
            query per key, so a card with fifty repeating bills costs one read and not fifty.
    """

    accounts: dict[int, Account | None] = field(default_factory=dict)
    rows: dict[tuple[type, int, date], dict[int, dict]] = field(default_factory=dict)

    def account(self, account_id: int) -> Account | None:
        """Return the account *account_id* names, read once a pass (:attr:`accounts`)."""
        if account_id not in self.accounts:
            self.accounts[account_id] = db.session.get(Account, account_id)
        return self.accounts[account_id]


def definition_card_days(
    definition: object | None, opened: ByDay[date | None], memo: CardRowMemo,
    comes_on: RowsComeOn | None = None,
) -> ByDay[CardDays | None]:
    """Return the days *definition*'s rows came onto its card, ``None`` for those off one.

    **By the day a row is due**, as its account is (step#5218): a bill moved to a card from
    Mar 1 has its card's days from Mar 1's on, and none before.

    Args:
        definition: What moves the money: a transaction or transfer template, the form
            preview's :class:`~app.services.recurring_definition.UnsavedDefinition`,
            which has no rows, or ``None`` (a payroll line's rule).  Assumed the pass
            owner's, as the books floor assumes its accounts are.
        opened: The day the definition's books open
            (:attr:`~._definition_books.DefinitionBooks.opened`); ``None`` compares
            nothing, so nothing is read.
        memo: The pass's :class:`CardRowMemo`, filled here.
        comes_on: What the save this pass is, or a form's preview of one, says of the
            rows it adds; ``None`` for any other pass and screen.

    Returns:
        The :class:`~app.services.recurrence.CardDays`; ``None`` off a card, where no
        books bound it, and where it would say nothing.  It holds an envelope's rows with
        the rest, and nothing reads them: the walk compares an envelope on its paycheck's
        last day (:meth:`~app.services.recurrence.ResolvedRecurrence.books_day`).
    """
    if definition is None:
        return ByDay(None)
    accounts = accounts_of(definition)
    # Read before the dating reads each again, which holds none of them.
    asked = [
        held.destination_id for held in accounts.answers if held.destination_id is not None
    ]
    if not asked or not any(opened.answers):
        return ByDay(None)
    for account_id in asked:
        memo.account(account_id)
    dating = RowDating.of(definition, comes_on=comes_on).accounts
    # By the item's own stretches: a transfer's source can move while its card stays, and
    # the books with it.
    return ByDay.of(
        _days_on(definition, dating.newest, opened.newest, memo, comes_on),
        [
            (until_day, _days_on(
                definition, dating.on(until_day), opened.on(until_day), memo, comes_on,
            ))
            for until_day, _held in accounts.ended
        ],
    )


def _days_on(
    definition: object, on: OnItsAccount, opened_on: date | None, memo: CardRowMemo,
    comes_on: RowsComeOn | None,
) -> CardDays | None:
    """Return :func:`definition_card_days`' answer for the rows on one of its accounts.

    Args:
        definition: See :func:`definition_card_days`.
        on: The account, and the owner's day where it is a card.
        opened_on: The day the books of the accounts they are on open.
        memo: See :func:`definition_card_days`.
        comes_on: See :func:`definition_card_days`.
    """
    if opened_on is None or on.today is None:
        return None
    answered = tuple(
        (answers, on.came_on(on_account, saved))
        for answers, (on_account, saved) in {
            **cards_they_were_on(definition),
            **_rows_of(definition, on.account_id, opened_on, memo),
        }.items()
    )
    if not answered and comes_on is None:
        return None
    return CardDays(answered=answered, added=comes_on)


def _rows_of(
    definition: object, card_id: int, opened_on: date, memo: CardRowMemo,
) -> dict[int | date, tuple[int, date | None]]:
    """Return *definition*'s rows whose date in its line is on or before *opened_on*.

    Read for every definition on the card at once (:attr:`CardRowMemo.rows`).  **By what
    each answers**: its place in the line, so two live rows a change of dates left on one
    date are both read (step#5216), or its date where it has no place.  **Where two rows
    answer one thing the live one speaks**, then the newest: a place holds one live row
    and any number of hidden ones, and a date with no place can hold two live ones a
    cleared transfer schedule left (ruling#5996).

    Args:
        definition: A stored template, or an unsaved definition, which has no rows.
        card_id: The card its rows are on.
        opened_on: The day its books open.
        memo: The pass's :class:`CardRowMemo`.

    Returns:
        ``{place or date: (the account its row is on, the day it saved)}``.
    """
    if not isinstance(definition, (TransactionTemplate, TransferTemplate)):
        return {}
    key = (type(definition), card_id, opened_on)
    if key not in memo.rows:
        memo.rows[key] = _rows_on_the_card(*key)
    return memo.rows[key].get(definition.id, {})


def _rows_on_the_card(
    model: type[TransactionTemplate] | type[TransferTemplate],
    card_id: int, opened_on: date,
) -> dict[int, dict[int | date, tuple[int, date | None]]]:
    """Return :attr:`CardRowMemo.rows`'s value for every definition of *model* on a card.

    Args:
        model: The kind of definition.
        card_id: The card its rows are on.
        opened_on: The day their books open.

    Returns:
        ``{definition id: {place or date: (the account the row is on, the day it
        saved)}}``.
    """
    if model is TransferTemplate:
        row, template_id = Transfer, Transfer.transfer_template_id
        row_account = Transfer.to_account_id
    else:
        row, template_id = Transaction, Transaction.template_id
        row_account = Transaction.account_id
    by_definition: dict[int, dict] = {}
    for owner_id, place, occurrence, on_account, saved in (
        db.session.query(
            template_id, row.place_in_line, row.occurs_on, row_account, row.on_card_from,
        )
        .join(model, model.id == template_id)
        .filter(moves_money_in(model, card_id), row.occurs_on <= opened_on)
        .order_by(row.is_deleted.desc(), row.id)
        .all()
    ):
        answers = occurrence if place is None else place
        by_definition.setdefault(owner_id, {})[answers] = (on_account, saved)
    return by_definition


__all__ = ["CardRowMemo", "definition_card_days"]
