"""Where an account's books START, which is not always its opening record.

:class:`BooksStart`, :func:`books_starts` over many accounts,
:func:`books_start` and :func:`required_books_start` over one (card
step#2436, **ruling#3954**).  A configured loan's books start on
its origination, owing its original principal, because that is where its
balance starts; every other account's start on its governing opening record
(:mod:`app.services.typed_balances._openings`).
The boundary every movement, line and recurring occurrence is judged against
asks that, so a configured loan's opening record bounds nothing.  The fold's
LEVEL is still the record: a configured loan is never folded as cash.

Reads only: no write of its own.  Each query autoflushes what the caller's
session holds pending, as every query in the session does.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cache

from sqlalchemy import inspect

from app.extensions import db
from app.models.account import Account
from app.services.loan_loaders import load_loans_params, loan_dispatch
from app.services.typed_balances import (
    CashOpeningFact,
    governing_openings,
    required_openings,
)


class BooksStartKind(enum.Enum):
    """Which of the three starts an account's books have, and so its remedy.

    Read by the movement refusal (``_books._movement_refusal``), which sends
    the owner to the one door that can move each kind of start
    (task#4207).

    Members:
        RESTATABLE_OPENING: The governing opening record of an account whose
            kind does not amortize.  The owner restates it on the account's
            edit page (``routes/accounts/opening.restate_opening``).
        LOAN_NOT_SET_UP: The governing opening record of an account whose
            kind amortizes and whose loan terms were never entered.  The
            restatement door refuses every amortizing account
            (``opening_service.AmortizingAccountOpeningError``), so only the
            loan's setup moves this start, to the loan's origination.
        LOAN_TERMS: A configured loan's origination, from its terms.  It is
            part of the terms, so the money is re-dated instead.
    """

    RESTATABLE_OPENING = enum.auto()
    LOAN_NOT_SET_UP = enum.auto()
    LOAN_TERMS = enum.auto()


@dataclass(frozen=True)
class BooksStart:
    """Where an account's books START: the day, and the figure that day holds.

    The one answer to "from when may money move in this account?" (card
    step#2436, **ruling#3954**), with the balance's own dispatch: a
    CONFIGURED loan's books start on its origination, owing its original
    principal, and every other account's on its governing opening record
    (:class:`CashOpeningFact`).  Either way the figure is the balance at the
    CLOSE of :attr:`opened_on` (ruling **R-HG**; **ruling#4040** for a
    loan), so money may move only on a later day
    (:func:`~app.utils.books_boundary.books_hold`).

    **Why a loan's start is not its opening record.**  A configured loan's
    balance starts from its terms
    (``loan_loaders.synthesize_origination_anchor``), and no door writes or
    corrects its ``budget.account_openings`` row: account creation dates it
    on the creation form's day, and migration ``d3b6f1c8a274`` dated the two
    production loans' rows by the app's own records.  Bounding a loan by that
    row refused the Van Loan's April payment on the bank's own day, three
    years after the loan began.  The database tier answers the same way
    (``budget.account_books_opened_on``, task#3960), so the
    service refuses exactly what a COMMIT would.

    Attributes:
        opened_on: The civil day the books start.  Money may move only after
            it.
        figure: What the books start with, as a refusal names it: an opening
            record's equity, ledger-native and signed as
            :attr:`CashOpeningFact.opening_equity` is; a loan's original
            principal, the amount it OWED, positive.
        kind: Which of the three starts this is (:class:`BooksStartKind`),
            which is how a refusal knows which door to send the owner to.
    """

    opened_on: date
    figure: Decimal
    kind: BooksStartKind


def books_starts(account_ids: Collection[int]) -> dict[int, BooksStart]:
    """Return where each of *account_ids*' books start, for those that start.

    :class:`BooksStart`'s non-raising producer, over every account a caller
    asks about at once (card step#4524, **ruling#4626**): a read pass
    past the owner's last saved paycheck bounds every recurring definition the
    owner has by the books of the accounts it moves money in, and asking each
    account's start apart made a page's cost grow with the owner's accounts.

    Args:
        account_ids: The accounts, assumed already scoped to their owner by
            the caller.

    Returns:
        ``{account id: its BooksStart}``.  An account whose books start
        nowhere is absent, exactly where the SQL tier's
        ``budget.account_books_opened_on`` answers NULL: one that is no
        configured loan and carries no opening record, a broken invariant that
        a reader of the day treats as bounding nothing (the recurrence floor
        does).
    """
    return _books_starts(account_ids, governing_openings)


def books_start(account_id: int) -> BooksStart | None:
    """Return where *account_id*'s books start, or ``None`` for no record.

    :func:`books_starts`' batch of one, the twin of
    :func:`governing_account_opening`.

    Args:
        account_id: The account, assumed already scoped to its owner by the
            caller.

    Returns:
        The :class:`BooksStart`, or ``None`` where :func:`books_starts`
        answers nothing for the account.
    """
    return books_starts((account_id,)).get(account_id)


def required_books_start(account_id: int) -> BooksStart:
    """Return where *account_id*'s books start, refusing an account with none.

    :class:`BooksStart`'s raising producer, the twin of
    :func:`account_opening_fact`, for a refusal that must not answer "then
    anything is allowed" over a broken invariant.

    Args:
        account_id: The account, assumed already scoped to its owner by the
            caller.

    Returns:
        The :class:`BooksStart`.

    Raises:
        RuntimeError: When the account is no configured loan and carries no
            ``AccountOpening`` row (:func:`account_opening_fact`'s refusal).
    """
    return _books_starts((account_id,), required_openings)[account_id]


def _books_starts(
    account_ids: Collection[int],
    openings_of: Callable[[Collection[int]], dict[int, CashOpeningFact]],
) -> dict[int, BooksStart]:
    """Return each account's :class:`BooksStart`, the openings read by *openings_of*.

    The ONE dispatch the producers above share, so no two can come to
    disagree about which home a configured loan's start is read from.  The
    loan question is :func:`app.services.loan_loaders.loan_dispatch`, whose
    terms half is the one the balance's dispatch asks
    (``balance_at._resolution.configured_loan``), with the terms loaded
    directly: this tier holds no read pass.  Its kind half is what tells a
    loan not yet set up from an account that is no loan
    (:class:`BooksStartKind`), from the same one read of the kind.  An
    account row that does not exist is no loan, and its opening read answers
    for it.

    **At most three statements, however many accounts**: the account rows the
    session does not already hold (:func:`_accounts_of`), the loan terms of
    the whole batch, asked the first time an account's kind amortizes and
    never when none does, and the opening records of the accounts that are no
    configured loan.

    Args:
        account_ids: The accounts.
        openings_of: :func:`governing_openings` or :func:`required_openings`,
            which decides what an account with no opening record gets.

    Returns:
        ``{account id: its BooksStart}``, without an account *openings_of*
        answers nothing for.
    """
    terms = cache(lambda: load_loans_params(account_ids))
    loans = {
        account_id: loan_dispatch(
            account, lambda loan_id=account_id: terms().get(loan_id),
        )
        for account_id, account in _accounts_of(account_ids).items()
    }
    starts = {
        account_id: BooksStart(
            opened_on=loan.terms.origination_date,
            figure=Decimal(str(loan.terms.original_principal)),
            kind=BooksStartKind.LOAN_TERMS,
        )
        for account_id, loan in loans.items()
        if loan.terms is not None
    }
    openings = openings_of(
        [account_id for account_id in account_ids if account_id not in starts],
    )
    for account_id, opening in openings.items():
        loan = loans.get(account_id)
        starts[account_id] = BooksStart(
            opened_on=opening.opened_on,
            figure=opening.opening_equity,
            kind=(
                BooksStartKind.LOAN_NOT_SET_UP
                if loan is not None and loan.amortizes
                else BooksStartKind.RESTATABLE_OPENING
            ),
        )
    return starts


def _accounts_of(account_ids: Collection[int]) -> dict[int, Account]:
    """Return the accounts *account_ids* names, reading only those not loaded.

    What ``Session.get`` does for one id, over many: an account the session
    holds is handed back as it stands, and the rest, with any the session
    holds EXPIRED, are read in one statement.  Reading every id each time
    would add a statement to each account a page asks about one at a time,
    and reading each missing id apart would grow with their number.

    Args:
        account_ids: The accounts' ids.

    Returns:
        ``{account id: its Account}``; an id no row carries is absent.
    """
    session = db.session
    accounts: dict[int, Account] = {}
    unread: list[int] = []
    for account_id in account_ids:
        held = session.identity_map.get(session.identity_key(Account, account_id))
        if held is None or inspect(held).expired:
            unread.append(account_id)
        else:
            accounts[account_id] = held
    if unread:
        for account in session.query(Account).filter(Account.id.in_(unread)):
            accounts[account.id] = account
    return accounts
