"""WHERE A RECURRING DEFINITION'S BOOKS OPEN -- the floor its occurrences start above.

Plan step ``pay_calendar:C18-a``, rulings **R-PC85** and **R-PC86**
(developer, 2026-09-22).  A recurring definition's occurrences run from the
LATER of its own first occurrence and the day after the books open on every
account it moves money in -- the opening end's mirror of how its closing
already composes the owner's end date with a loan's payoff.  The rule says
when it fires; the ACCOUNT says where the app keeps books, and money on or
before an account's opening day is already inside its opening equity (ruling
**balance:R-HG**).  A loan's start bounds the day a payment is DUE as well
(:class:`~app.utils.books_boundary.BooksFloor`).  This module answers the account half:
:func:`books_floor_of`, read by
:meth:`~app.services.balance_at.BalanceContext.resolved_for` and attached to
the resolved value the recurrence walk then bounds by
(``recurrence._placement._lands_inside_the_books``) -- beside the one fact
about the DEFINITION that walk also asks, whether it is an envelope, whose
row the books compare on its paycheck's last day rather than its due day
(ruling **R-PC89**).  :func:`definition_books` reads both as ONE value, so
the pass's memo keys on the pair and cannot serve an envelope's walk to a
bill stating the same cadence over the same accounts.  It reads the months
its owner deleted beside them (step#5217), which no walk may keep either.

**Why this is a fact about ACCOUNTS and never about the rule.**  A rule's
``starts_on`` is its first occurrence (ruling **R-R16**) -- the rhythm's
anchor and, for a rule that begins in the future, its start -- and it is
authored.  "Not before my account's books" is where the account's books
START (``cash_ledger.books_starts``; card step#2436, **ruling#3954**): a
configured loan's origination, from its terms, and every other account's
governing ``budget.account_openings`` row, which is RESTATED.  **An item moved
from a day on is on two accounts**, each for its own bills, so the floor is
asked by the day a bill is due (step#5218).  A copy of
either on the rule would be a second home needing a reconciler
(``CLAUDE.md`` rule 14); reading it here, on every pass, is what makes the
bound follow a restatement with nothing to keep in step.  Until
task#4087 this read the opening record for a loan too, so a recurring
transfer into a loan whose record a migration dated years after its
origination dropped every occurrence between the two days, though the
loan's balance and every movement into it start at the origination.

**Why it is a module of its own**: ``_context.py`` stood within a hundred
lines of pylint's 1,000-line ceiling at this step (the next merge crossed it,
and ruling R-BAL146 split it), and the two questions below -- which
accounts a definition moves money in, and where the latest of their books
opens -- are this step's, not the pass's.  The pass keeps the MEMO (one read
per account per pass) and the one composition; this keeps the reading.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
plain values out; no Flask symbol, no writes, no clock.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

from app.extensions import db
from app.models.account import Account
from app.services.account_projection import AccountProjectionKind, classify_account
from app.services.card_statement import DueDateSchedule
from app.services.cash_ledger import BooksStartKind, books_starts
from app.services.definition_accounts import accounts_of, accounts_on
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    AuthoredLine,
    CardDays,
    ResolvedRecurrence,
    resolved_line,
)
from app.services.deleted_occurrences import places_deleted
from app.utils.books_boundary import BooksFloor
from app.utils.by_day import ByDay
from app.utils.leftover import EnvelopePaychecks, leftover_setting_of
from app.utils.money_day import ClosedDays


@dataclass(frozen=True)
class DefinitionBooks:
    """Where a definition's books bound its rows, by which row day, and what was deleted.

    The facts of its own :meth:`~app.services.balance_at.BalanceContext.resolved_for`
    attaches to a resolved recurrence (plan step ``pay_calendar:C18-a``), held
    as one hashable value because the pass memoises by it: two definitions
    stating one cadence share a resolution only when ALL agree.

    Attributes:
        opened: The latest books start among the accounts the definition
            moves money in (:func:`books_floor_of`), or ``None``
            for no floor, by the day a bill of it is due.
        loans_began: The latest day a loan among them began, or ``None`` for no loan, by
            the same day.
        envelopes: For each paycheck, whether the row there is an envelope, by
            what the definition says happens to money left over (step#6530): one
            is compared on its paycheck's LAST day (ruling **R-PC89**).  Never
            for anything that says nothing of it, a transfer template or a
            payroll line's rule.
        deleted: The places of the months its owner deleted (step#5217,
            :func:`~app.services.deleted_occurrences.places_deleted`).  **An edit form's
            preview has none**: its list reads its line's own
            (:mod:`app.services.coming_dates`), since a change of how often it repeats moves
            them.
    """

    opened: ByDay[date | None]
    loans_began: ByDay[date | None]
    envelopes: EnvelopePaychecks
    deleted: frozenset[int] = frozenset()


@dataclass(frozen=True)
class DefinitionFacts:
    """Everything a definition itself decides about what its line's occurrences mean.

    What :func:`resolved_with_books` lays on a resolved line, held as one hashable value
    because the pass memoises by it, and with no default, so no caller can leave one out.

    Attributes:
        books: The definition's :class:`DefinitionBooks`.
        due_dates: The due dates of the card it pays, by the day, for a repeat on each
            statement's due date
            (:func:`~._definition_due_dates.definition_due_dates`'s answer).
        card_days: The days its rows came onto the card they are on, ``None``
            for those off a card
            (:func:`~._definition_card_days.definition_card_days`'s answer
            over *books*).
        closed_days: What it says of a due day its bank is closed
            (:func:`~app.services.definition_closed_days.definition_closed_days`'s answer,
            step#1253).
    """

    books: DefinitionBooks
    due_dates: ByDay[DueDateSchedule | None]
    card_days: ByDay[CardDays | None]
    closed_days: ClosedDays


def resolved_with_books(
    line: AuthoredLine, calendar: PayCalendar, facts: DefinitionFacts,
) -> ResolvedRecurrence | None:
    """Return what *line* MEANS on *calendar*, with what its definition decides attached.

    **The ONE composition of a recurrence with what its DEFINITION decides**
    (plan step ``pay_calendar:C18-a``): the pure resolution
    (:func:`~app.services.recurrence.resolved_line`) with the books floor,
    the envelope paychecks and what was deleted laid on it, and since plan
    step ``credit_card:CC-6`` (task#2787) the card's due dates a repeat on each
    statement's due date
    walks (:func:`~._definition_due_dates.definition_due_dates`), and since
    its task#4849 the days its rows came onto their card, which the
    books compare (:func:`~._definition_card_days.definition_card_days`), and which way its
    money goes when its bank is closed
    (:func:`~app.services.definition_closed_days.definition_closed_days`).  Two
    callers, one body:
    :meth:`~app.services.balance_at.BalanceContext.resolved_for` memoises it
    for every reader of a definition's occurrences, keyed by exactly these
    inputs; and ``planned_rows_books`` asks it outside a pass -- the opening
    restatement (ruling **R-PC88**, ``first_row_an_opening_strands``) of the
    books the account WOULD have, a :class:`DefinitionBooks` read with the
    candidate day standing in for the account's own opening, which no pass
    memo holds because no account opens there yet, and the revert refusal
    (ruling **R-PC97**) of the books as they stand.  Each hands the due
    dates the same producer reads, so a due-date repeat is walked with its
    dates on every path; one composed with none is refused by the walk
    (``recurrence._occurrence``), never walked as no dates.  Each hands the
    card days the same way, read over the books it hands.

    Args:
        line: The authored line.
        calendar: The owner's pay calendar.
        facts: The definition's :class:`DefinitionFacts`.

    Returns:
        The resolved value with ``books_opened``, ``loans_began``, ``envelopes``,
        ``deleted``, ``due_dates``, ``card_days`` and ``closed_days`` set, or ``None``
        when the owner has no pay periods.

    Raises:
        RecurrenceResolutionError: See
            :func:`~app.services.recurrence.resolved_line`.
    """
    resolved = resolved_line(line, calendar)
    if resolved is None:
        return None
    return replace(
        resolved.as_envelopes_in(facts.books.envelopes, calendar),
        books_opened=facts.books.opened, loans_began=facts.books.loans_began,
        deleted=facts.books.deleted,
        due_dates=facts.due_dates, card_days=facts.card_days, closed_days=facts.closed_days,
    )


def definition_books(
    definition: object | None, memo: dict[int, BooksFloor],
) -> DefinitionBooks:
    """Return *definition*'s :class:`DefinitionBooks`, reading each opening once.

    Args:
        definition: What moves the money, as
            :func:`~app.services.definition_accounts.accounts_of` takes it.  A
            transfer's money leaves one account and reaches the other, so BOTH
            books bound it.  ``None`` for a rule whose owner is a payroll LINE,
            which creates no row of its own.
        memo: The pass's ``account_id -> BooksFloor`` memo.

    Returns:
        The floor, the envelope paychecks, whose setting is read by name as
        the accounts are
        (:func:`~app.utils.leftover.leftover_setting_of`), and what was deleted.
    """
    accounts = accounts_of(definition)
    return DefinitionBooks(
        opened=accounts.map(lambda moved: books_floor_of(moved.ids, memo).opened_on),
        loans_began=accounts.map(
            lambda moved: books_floor_of(moved.ids, memo).loan_began,
        ),
        envelopes=leftover_setting_of(definition).envelope_paychecks(),
        deleted=places_deleted(definition),
    )


def row_books_floor(row: object, memo: dict[int, BooksFloor]) -> BooksFloor:
    """Return where the books of the accounts *row* sits on start, the latest of them.

    Ruling **R-PC99** (developer 2026-09-23, the C18-a round-6 review's H1):
    a planned row is judged against the books of the account it SITS ON as
    well as by its definition's walk, because the balance counts it there --
    and after a definition's account move the rows of paychecks that had
    already ended stay on the account it left.  The same reading
    :func:`definition_books` takes of a definition, taken of one of its rows,
    so a transfer's row is held by the later of its two openings exactly as
    its definition is.

    Args:
        row: The :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.
        memo: An ``account_id -> BooksFloor`` memo, filled here.  A
            restatement seeds it with the candidate day for the account it
            restates (:func:`books_floor_from`), which then stands in for that
            account's own opening.

    Returns:
        :func:`books_floor_of` them.
    """
    return books_floor_of(accounts_on(row).ids, memo)


def books_floor_of(
    account_ids: tuple[int, ...], memo: dict[int, BooksFloor],
) -> BooksFloor:
    """Return the LATEST day the books start among *account_ids*, and among its loans.

    The floor the occurrences a definition has on them start above: a transfer
    moves money in both of its accounts, so neither's books may be written below,
    and the later start is the binding one.  Each account's day is where its books
    start (:func:`~app.services.cash_ledger.books_starts`,
    **ruling#3954**): a configured loan's origination, every other account's
    governing opening record -- the day every movement into it is judged by,
    in Python and in the database alike.  It is read once per pass through
    *memo* -- the caller's -- so a render resolving many definitions over one
    account pays one read (:func:`read_books_floors`).

    **An account whose books start nowhere contributes no floor** -- one that
    is no configured loan and carries no opening record -- the disposition
    ``budget.assert_side_after_books_open`` takes for the same state:
    every account gets a record at creation and a migration backfilled the
    rest, so it is a broken invariant, and the READ side already refuses it
    loudly (``cash_ledger.account_opening_fact`` raises), so it is not
    re-raised here on an unrelated path.

    Args:
        account_ids: The accounts the definition moves money in
            (:class:`~app.services.definition_accounts.MoneyAccounts`).
            Assumed the pass owner's --
            a stored template's by its own ownership, an unsaved definition's
            by the route's ownership gate.
        memo: The pass's ``account_id -> BooksFloor`` memo, filled here.

    Returns:
        The :class:`~app.utils.books_boundary.BooksFloor`, each day ``None`` when no
        named account's books start anywhere (or none is named).
    """
    read_books_floors(account_ids, memo)
    floors = [memo[account_id] for account_id in account_ids]
    return BooksFloor(
        opened_on=_latest(floor.opened_on for floor in floors),
        loan_began=_latest(floor.loan_began for floor in floors),
    )


def _latest(days: Iterable[date | None]) -> date | None:
    """Return the latest of *days*, the absent ones left out, or ``None`` for none."""
    return max((day for day in days if day is not None), default=None)


def books_floor_from(account_id: int, day: date) -> BooksFloor:
    """Return where *account_id*'s books would start were a door to start them on *day*.

    **On an account whose kind amortizes that is the day the loan began**: the one door
    that starts a loan's books is its setup, and the restatement refuses every such account
    (:class:`~app.services.cash_ledger.BooksStartKind`).  So the setup asks its payments
    what the loan will ask of them once its terms are saved.

    Args:
        account_id: The account, assumed the owner's.
        day: The candidate day.

    Returns:
        The one account's :class:`~app.utils.books_boundary.BooksFloor`.
    """
    is_a_loan = classify_account(
        db.session.get(Account, account_id),
    ) is AccountProjectionKind.AMORTIZING
    return BooksFloor(opened_on=day, loan_began=day if is_a_loan else None)


def read_books_floors(
    account_ids: Iterable[int], memo: dict[int, BooksFloor],
) -> None:
    """Fill *memo* with the day each of *account_ids*' books start, in one batch.

    The one READ behind the memo, so one body states what a day read into it
    means: the day :func:`~app.services.cash_ledger.books_starts` answers, in
    at most three statements however many accounts are unread, with whether a
    loan began on it, or no day for an account whose books start nowhere.
    **A loan whose terms were never entered has not begun**: its books start at an
    opening record, as any account's do.  An account the memo
    already holds is not read again and keeps its day, which is how the
    candidate day a restatement seeds stands in for the account's own opening.

    Asked for one definition's accounts (:func:`books_floor_of`),
    and for every account a batch of definitions moves money in before any of
    them is resolved
    (:meth:`~app.services.balance_at.BalanceContext.read_books_of`, card
    step#4524, **ruling#4626**), so a pass that resolves many pays for
    their books once rather than once per account.

    Args:
        account_ids: The accounts, assumed the pass owner's as
            :func:`books_floor_of` assumes them.
        memo: The ``account_id -> BooksFloor`` memo to fill.
    """
    unread = tuple(dict.fromkeys(
        account_id for account_id in account_ids if account_id not in memo
    ))
    if not unread:
        return
    starts = books_starts(unread)
    for account_id in unread:
        start = starts.get(account_id)
        memo[account_id] = BooksFloor(None) if start is None else BooksFloor(
            opened_on=start.opened_on,
            loan_began=(
                start.opened_on if start.kind is BooksStartKind.LOAN_TERMS else None
            ),
        )
