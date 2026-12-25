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
whether they hold a paid one.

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
from app.services.card_row_dates import RowDating
from app.services.definition_accounts import accounts_of
from app.services.recurrence import CardDays, RowsComeOn


@dataclass(frozen=True)
class CardRowMemo:
    """What one pass has read for :func:`definition_card_days`, filled by it.

    Attributes:
        accounts: ``account id -> Account`` for every destination asked about.  **Held
            so the session keeps it**: the identity map holds weak references, so a page
            reading fifty definitions over one account would otherwise load it fifty
            times.
        rows: ``(definition model, card id, opening day) -> {definition id:
            {what the row answers: (the account it is on, the day it saved)}}``, one
            query per key, so a card with fifty repeating bills costs one read and not fifty.
    """

    accounts: dict[int, Account | None] = field(default_factory=dict)
    rows: dict[tuple[type, int, date], dict[int, dict]] = field(default_factory=dict)


def definition_card_days(
    definition: object | None, opened_on: date | None, memo: CardRowMemo,
    comes_on: RowsComeOn | None = None,
) -> CardDays | None:
    """Return the days *definition*'s rows came onto its card, or ``None`` off a card.

    Args:
        definition: What moves the money: a transaction or transfer template, the form
            preview's :class:`~app.services.recurring_definition.UnsavedDefinition`,
            which has no rows, or ``None`` (a payroll line's rule).  Assumed the pass
            owner's, as the books floor assumes its accounts are.
        opened_on: The day the definition's books open
            (:attr:`~._definition_books.DefinitionBooks.opened_on`); ``None`` compares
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
    if definition is None or opened_on is None:
        return None
    account_id = accounts_of(definition).newest.destination_id
    if account_id is None:
        return None
    if account_id not in memo.accounts:
        memo.accounts[account_id] = db.session.get(Account, account_id)
    dating = RowDating.of(definition, comes_on=comes_on)
    if dating.today is None:
        return None
    answered = tuple(
        (answers, dating.came_on(on_account, saved))
        for answers, (on_account, saved) in _rows_of(
            definition, account_id, opened_on, memo,
        ).items()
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
    and any number of deleted ones, and a date with no place can hold two live ones a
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
        on_card, row_account = TransferTemplate.newest_to_account_id, Transfer.to_account_id
    else:
        row, template_id = Transaction, Transaction.template_id
        on_card, row_account = TransactionTemplate.newest_account_id, Transaction.account_id
    by_definition: dict[int, dict] = {}
    for owner_id, place, occurrence, on_account, saved in (
        db.session.query(
            template_id, row.place_in_line, row.occurs_on, row_account, row.on_card_from,
        )
        .join(model, model.id == template_id)
        .filter(on_card == card_id, row.occurs_on <= opened_on)
        .order_by(row.is_deleted.desc(), row.id)
        .all()
    ):
        answers = occurrence if place is None else place
        by_definition.setdefault(owner_id, {})[answers] = (on_account, saved)
    return by_definition


__all__ = ["CardRowMemo", "definition_card_days"]
