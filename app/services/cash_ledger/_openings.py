"""An account's books OPENING: the level a cash fold starts from, loaded once.

The governing :class:`~app.models.account_opening.AccountOpening` row of an
account, as a fact (:class:`CashOpeningFact`), and its one load
(:func:`_governing_openings`) over one account's ids or every account one
owner holds (**ruling#2623**), with the two doors that read it -- the
WRITE door's question (:func:`governing_account_opening`, ``None`` for no
row) and the READER's (:func:`account_opening_fact`, which refuses one).

**And where an account's books START, which is not always that row**
(:class:`BooksStart`, :func:`books_starts` over many accounts,
:func:`books_start` and :func:`required_books_start` over one; card
step#2436, **ruling#3954**).  A configured loan's books start on
its origination, owing its original principal, because that is where its
balance starts; every other account's start on its governing opening record.
The boundary every movement, line and recurring occurrence is judged against
asks that, so a configured loan's opening record bounds nothing.  The fold's
LEVEL is still the record: a configured loan is never folded as cash.

They were :mod:`._events`' own until task#2648 gave the loads a
scope, which took that module to one line under the 1,000-line ceiling: the
opening is the one fact kind there that is no event in the stream but the
level the stream starts from, and so the seam the ceiling was measuring, as
WHOSE movements was for :mod:`._movement_scope`.

Reads only: no write of its own.  Each query autoflushes what the caller's
session holds pending, as every query in the session does.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import cache

from sqlalchemy import inspect

from app.extensions import db
from app.models.account import Account
from app.models.account_opening import AccountOpening
from app.services.loan_loaders import load_loans_params, loan_dispatch
from app.utils.dates import utc_instant


@dataclass(frozen=True)
class CashOpeningFact:
    """What an account held BEFORE its records begin, as a loaded fact.

    The governing :class:`~app.models.account_opening.AccountOpening` row for
    one account (plan step **X-f3c-2a**, ruling **R-GX**), read once per walk
    and carried on :class:`~._walk.CashLedgerWalk` beside the assertions and the
    movements.  It is the LEVEL the fold's running total starts from: every
    balance the app renders is this figure plus what the records say happened
    since.

    **It replaces a derivation, and the model docstring lists the four defects
    that derivation caused.**  Until this step the same quantity was recomputed
    on every read as "the earliest assertion minus the movements dated at or
    before it" (ruling **R-I**), which made it move when an assertion was
    back-dated, differ between scenarios, impossible to correct, and derived a
    second time by the posted ledger.

    Attributes:
        opening_id: The ``budget.account_openings`` row's own id -- the
            restatement this fact is, so a reader can tell two apart.
        account_id: The account whose books these are.
        opened_on: The civil day the books opened.  The worked-out
            ledger's ``account_opening`` correction is dated on it, which is
            what stops a back-dated assertion re-dating that correction.
        opening_equity: The capital the books opened with, LEDGER-NATIVE and
            in the same sign convention as
            :attr:`CashAnchorFact.anchor_balance`.
        source_id: ``ref.account_opening_sources.id`` -- whether a human stated
            this figure or the X-f3c-2a migration derived it.  Carried because
            a derived figure is the old inference frozen and may be WRONG
            (finding **N-275** measures one wrong by ``$436.05``), so a surface
            must be able to tell a guess from an observation.  The walk itself
            never branches on it: an opening is an opening whatever wrote it.
        recorded_at: The RECORDING instant, aware-UTC.  It is what ORDERS the
            restatements (see :func:`account_opening_fact`) and it dates
            nothing -- :attr:`opened_on` is the business date, the same
            two-clock split :attr:`CashAnchorFact.asserted_at` documents one
            table over.  Carried since plan step **X-f3c-2b** so the history
            card can caption a RESTATED opening the way it captions a
            back-dated assertion: books opening in March, recorded in August,
            is a fact the owner should be able to see rather than infer.
        opening_rewards: The cash back a credit card held at the close of
            :attr:`opened_on` (step#1038, **ruling#5567**), or ``None`` where
            nobody stated one -- every account that is not a card, and a card
            whose owner has not said.  The level the card's rewards walk
            starts from, and the fourth value the write door's did-this-change
            compare reads; the cash fold never reads it.
    """

    opening_id: int
    account_id: int
    opened_on: date
    opening_equity: Decimal
    source_id: int
    recorded_at: datetime
    opening_rewards: Decimal | None


def governing_account_opening(account_id: int) -> CashOpeningFact | None:
    """Return *account_id*'s governing opening record, or ``None`` for no row.

    **The WRITE door's question**, and the non-raising twin of
    :func:`account_opening_fact` exactly as
    :func:`~._facts.governing_anchor_on` is :func:`~._facts.resolve_anchor`'s
    (plan step **X-f3c-2b-2a**).  Before appending a restatement, the door has
    to know what already stands so it can decline a submission that changes
    nothing (ruling **R-EQ**'s rule, one table over) -- and
    ``account_service.create_account`` reaches the same writer with an account
    that by construction carries none.  "This account has no opening yet" is an
    honest answer to a writer where it is a broken invariant to a reader, which
    is why the two policies are two functions over ONE query rather than one
    function with a flag.

    **The order is ``id`` DESC alone, and the term it LOST is the interesting
    half.**  The positional read plan step X-f3c-2a deleted
    (``is_opening = index == 0``) ordered by ``observed_on``, a business date
    any owner may back-date, so an ordinary act silently re-elected the
    opening.  Its replacement led on ``created_at``, justified as "set by the
    database on INSERT and therefore monotone in recording order" -- **which is
    false, and plan step X-f3c-2b-2a's review measured what it cost.**
    :class:`app.models.mixins.CreatedAtMixin` defaults the column to
    ``db.func.now()``, and PostgreSQL's ``now()`` is ``transaction_timestamp()``
    -- the instant the transaction BEGAN.  Two restatements from two tabs can
    therefore commit in the opposite order to their instants, and the second
    one's row sorts BELOW the row it was meant to supersede: the owner is told
    "Books restated" and nothing moves.
    :func:`app.services.loan_anchor_service._governing_loan_anchor` already stated
    the ``now()`` fact for the loan twin; this door never carried it across.

    ``id`` is a sequence value allocated when the INSERT executes, and
    :func:`app.services.opening_service.stage_account_opening` runs under the
    owner's write lock across its compare-and-append wherever another
    transaction could reach the account (a signed-in request's transaction
    takes it before reading any of the owner's data, plan step
    ``balance:X-bn``; at registration the account is uncommitted and no
    other transaction can see it), so within one account
    the id order IS the order the owner made the statements.  The SQL tier
    orders identically from one stated constant
    (:data:`app.opening_infrastructure.GOVERNING_ORDER_SQL`), so the Python
    reader and the database constraint cannot disagree about which restatement
    is in force.

    Args:
        account_id: The account whose opening to load.

    Returns:
        The governing :class:`CashOpeningFact`, or ``None`` when the account
        carries no ``budget.account_openings`` row at all.
    """
    return _governing_openings((account_id,)).get(account_id)


def _governing_openings(
    account_ids: Collection[int],
) -> dict[int, CashOpeningFact]:
    """Return the governing opening of each of *account_ids* that carries one.

    The ONE load of the opening table, over one account's ids or every
    account one owner holds (**ruling#2623**: each loader of a fact kind
    takes one scope, as :mod:`._movement_scope` does for movements), so the
    per-account doors above and below and the owner's walks
    (:func:`~._walk.owner_cash_records`) read one statement of which row
    governs.  The rows arrive ``id`` DESC and the first per account is
    kept: the greatest id, :func:`governing_account_opening`'s order and its
    reason (an ``ORDER BY id DESC LIMIT 1`` over one account until
    task#2648).  One statement whatever the number of accounts, and none for
    no account.

    Args:
        account_ids: The accounts whose openings to load.

    Returns:
        ``{account id: its governing CashOpeningFact}``; an account carrying
        no row is absent, which each door answers by its own policy.
    """
    if not account_ids:
        return {}
    rows = (
        db.session.query(AccountOpening)
        .filter(AccountOpening.account_id.in_(account_ids))
        .order_by(AccountOpening.id.desc())
        .all()
    )
    governing: dict[int, AccountOpening] = {}
    for row in rows:
        governing.setdefault(row.account_id, row)
    return {
        row.account_id: CashOpeningFact(
            opening_id=row.id,
            account_id=row.account_id,
            opened_on=row.opened_on,
            opening_equity=Decimal(str(row.opening_equity)),
            source_id=row.source_id,
            # Normalised the same way ``cash_anchor_facts`` normalises an
            # assertion's instant: PostgreSQL hands back an aware value, and
            # ``utc_instant`` is where a naive one from a fixture is refused
            # rather than compared against an aware one further downstream.
            recorded_at=utc_instant(row.created_at),
            # Built from a STRING as ``opening_equity`` is, and ``None`` kept
            # as ``None``: an unstated figure is not ``$0.00``.
            opening_rewards=(
                None if row.opening_rewards is None
                else Decimal(str(row.opening_rewards))
            ),
        )
        for row in governing.values()
    }


def account_opening_fact(account_id: int) -> CashOpeningFact:
    """Return *account_id*'s GOVERNING opening-equity record.

    The level a cash fold starts from (plan step **X-f3c-2a**).  The table is
    append-only, so an account may carry several rows -- each a restatement of
    what its books opened with -- and the one with the greatest ``id`` governs.
    Which row that is comes from :func:`governing_account_opening`, whose
    docstring states why the order lost its ``created_at`` term at plan step
    **X-f3c-2b-2a**; this adds the READER's policy for an account that carries
    none, and nothing else.

    **It RAISES on an account with no row, and that is reachable only through a
    broken invariant.**  Every account gets one at creation
    (``account_service.create_account``) and migration ``a7c41f9d2b60``
    backfilled every account that predated the table -- including the two
    amortizing loans, because ``balance_at.balance_at`` falls through to this
    fold for an amortizing account carrying no ``LoanParams``.  Answering a
    missing row with ``Decimal("0.00")`` was the alternative and it is exactly
    the fabrication that step exists to delete: it would silently move every
    balance on the account to a level nothing recorded.  The same fail-loud
    placement :func:`~._facts.resolve_anchor` documents for the assertion half.

    Args:
        account_id: The account whose opening to load.

    Returns:
        The account's governing :class:`CashOpeningFact`.

    Raises:
        RuntimeError: When the account carries no ``AccountOpening`` row --
            a broken invariant, not an empty state.
    """
    return _required_openings((account_id,))[account_id]


def _required_openings(
    account_ids: Collection[int],
) -> dict[int, CashOpeningFact]:
    """Return each of *account_ids*' governing opening, refusing a missing one.

    :func:`account_opening_fact`'s READER policy over the one load
    (:func:`_governing_openings`), for one account or every account one owner
    holds (:func:`~._walk.owner_cash_records`), so the refusal and its message
    are stated once for both scopes.

    Args:
        account_ids: The accounts whose openings to load.

    Returns:
        ``{account id: its governing CashOpeningFact}``, one per account.

    Raises:
        RuntimeError: When an account carries no ``AccountOpening`` row --
            the first such account in *account_ids*' order is named.
    """
    openings = _governing_openings(account_ids)
    for account_id in account_ids:
        if account_id not in openings:
            raise RuntimeError(
                f"account_opening_fact: account id={account_id} has zero "
                "AccountOpening rows.  Every account carries one -- "
                "account_service.create_account writes it and migration "
                "a7c41f9d2b60 backfilled every account that predated the "
                "table -- so investigate any code path that constructed the "
                "Account row without routing through the canonical factory.  "
                "A balance cannot be folded without the level it starts from, "
                "and answering 0.00 would move every figure on this account "
                "silently."
            )
    return openings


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
    return _books_starts(account_ids, _governing_openings)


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
    return _books_starts((account_id,), _required_openings)[account_id]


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
        openings_of: :func:`_governing_openings` or :func:`_required_openings`,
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
