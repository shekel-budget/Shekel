"""The balances an owner typed for an account, as facts, in the order they close.

A cash account's balance is a fold over two kinds of fact.  One is **money that
moved**, which :mod:`app.services.money_moved` reads for every reader alike.
The other is here: an **ASSERTION**, the owner declaring "my real balance is now
$X", one :class:`~app.models.account.AccountAnchorHistory` row.  Whether one sets the
account's balance or only checks it is the walk's to say
(:attr:`~app.services.cash_ledger.CashLedgerWalk.typed_balance_sets_it`), and the facts
here are the same either way.

**Still-projected plans are not facts of either kind** (ruling **R-G**): a plan
cannot have already happened, so the day it lands depends on the READER's day,
and nothing in this package reads a clock.  A walk that took an ``as_of`` once
made the persisted ledger a function of the moment a sync happened to run (plan
step A3, ``4e46a0a8``).

**One civil day per fact, and an assertion is the CLOSING balance for its day**
(ruling **R-DH**, ``docs/audits/balance_architecture/archive/anchor_settle_partition.md``).
It takes in every movement the bank dated that day, whatever order the two were
recorded in, the opening included (finding N-133 / F1).  The rule before it
compared two recording INSTANTS, so click order decided it: on production
2026-07-31 an ordinary bookkeeping session (read the bank, type the balance,
tick off what cleared) subtracted ``$4,001.42`` of payments already inside the
typed balance a second time.

**The day is ``America/New_York``, never UTC** (ruling **R-DH** (b)), and it is
READ, never derived: ``account_anchor_history.observed_on`` is the owner's own
day, as a movement's bank day and every plan date are.  Every instant is still
stored in UTC.

Services-boundary discipline (``CLAUDE.md`` Architecture / B6-01).  Plain data
in, frozen dataclasses out; no Flask symbol, no writes.  All money is
:class:`~decimal.Decimal`.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from decimal import Decimal

from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.utils.balance_predicates import owner_declared_clause
from app.utils.dates import utc_instant
from app.utils.kinds_of_day import ObservedOn
from app.utils.money import ZERO

from ._holding import StatementCoverage
from ._openings import from_the_opening_on_clause

#: The id of a balance nobody has saved.  Every stored one is a serial from 1.
_NOT_SAVED = 0


@dataclass(frozen=True)
class CashAnchorFact:
    """One assertion of an account's real balance, as a plain fact.

    Wraps one :class:`~app.models.account.AccountAnchorHistory` row for the walk
    to replay.  Rows are ordered by ``(observed_on, created_at, id)`` --
    BUSINESS date first, with the recording instant and then ``id`` breaking a
    same-day tie -- the same key :func:`app.services.cash_ledger.resolve_anchor`
    takes descending.  Where the account's opening names a balance, that one is
    the FIRST.

    **That order is a CONTRACT the one replay depends on, not a convenience.**
    :class:`~._holding.StatementCoverage` bisects it for a side no statement
    was recorded as showing, and
    :func:`app.services.balance_at.assertion_corrections` measures each
    assertion against the one before -- the read fold's replay, and the
    ledger's too (:func:`app.services.ledger_lines._account_walk.account_corrections`
    frames it, as the stored ledger's writer did from task#2525),
    where there were two replays.  So a fact list not
    non-decreasing in :attr:`observed_on` mis-states a ``ledger_before`` the
    worked-out ledger BOOKS as well as a balance the fold shows.  The read side used to
    re-sort and so self-healed it; since the one-partition step nothing does,
    because one ordering stated where the rows are read is what finding N-133 /
    R1 ruled.
    The key was ``(created_at, id)`` until plan step 2 made ``observed_on``
    user-supplied and the two orders could differ -- which is how a
    ``$1,307.66`` true-up once posted to the ledger tagged as the OPENING.

    **It carried the row's stored ``pay_period_id`` until plan step X-f1c3b**
    (ruling R-EO), which deleted the COLUMN.  Finding N-169 had already
    measured the field to have ZERO consumers in ``app/``; what the ruling
    added is that the column behind it was a cache of a derivation both
    posting reconciles make from ``observed_on``, was wrong on 2 of 78
    production rows, and carried an ``ON DELETE CASCADE`` that let a
    pay-period reset destroy the user's balance record.  A reader wanting
    "which period does this assertion book in" derives it from the day
    (:meth:`app.services.pay_calendar.PayCalendar.filing_period`).

    Attributes:
        anchor_id: The ``budget.account_anchor_history`` row's own id -- the
            value a cleared line NAMES (``in_balance_id``, ruling **R-FL**),
            so :class:`~._holding.StatementCoverage` can say WHICH assertion
            cleared a movement rather than only that one did.  It is the row's
            identity and nothing more: no rule reads it as an ordering, which is
            :attr:`observed_on`'s job with :attr:`asserted_at` breaking a tie.
        account_id: The ``budget.accounts`` id the assertion belongs to.
        anchor_balance: The asserted balance, LEDGER-NATIVE sign: an
            owed-as-negative liability anchor stays negative.  Classifying asset
            vs liability belongs to the net-worth consumers; the one thing the
            walk asks of its account's kind is whether this figure SETS the
            balance or checks it
            (:attr:`~app.services.cash_ledger.CashLedgerWalk.typed_balance_sets_it`, step#1226).
        observed_on: The civil day this balance was TRUE (ruling R-DH) -- the
            business date the whole partition turns on.  Money the bank took on
            or before it (:attr:`app.services.money_moved.Side.bank_day`) is
            already INSIDE the asserted balance, because an assertion is the
            CLOSING balance for its day.  **Read from the stored
            ``account_anchor_history.observed_on``, not derived** (plan step 2,
            the opening half): the user supplies it when creating an account,
            and a true-up defaults it to today in the display timezone.  It was
            ``created_at``'s display-timezone day until the column shipped, and
            the column was backfilled from exactly that derivation, so nothing
            moved.  ``LoanAnchorEvent.anchor_date`` has been the loan side's
            version since Commit 16; this is the cash half that never had one
            (finding X5), and its absence is why the partition compared two
            data-entry timestamps and cost production ``$4,001.42``.
        asserted_at: The RECORDING instant, aware-UTC.  It dates nothing and
            partitions nothing; its one job is to order two assertions that
            share an :attr:`observed_on`, so the LAST one recorded is the day's
            closing balance.  Keeping it is not a second clock: one is a
            business date and one is a tie-break over assertions about the same
            business date.  It was the partition key until ruling R-DH, which is
            what cost production ``$4,001.42`` (see the module docstring).
        recorded_on: The civil day the assertion was ENTERED, in the user's
            timezone.  **Read from the stored
            ``account_anchor_history.recorded_on``, not derived from
            :attr:`asserted_at`** (finding **N-299**, developer ruling
            2026-08-25).  It partitions nothing and orders nothing; its one
            reader is the balance-history card, which captions a row as
            back-dated when it differs from :attr:`observed_on`.  Deriving it
            put that comparison across two clocks -- this column is the
            APPLICATION's ``display_today()`` and :attr:`asserted_at` is
            PostgreSQL's ``now()`` -- so an ordinary same-day true-up read as
            back-dated wherever the two could disagree.  Nothing else in the
            walk may read it: an assertion's effect on a balance is a function
            of :attr:`observed_on` alone.
    """

    anchor_id: int
    account_id: int
    anchor_balance: Decimal
    observed_on: ObservedOn
    asserted_at: datetime
    recorded_on: date

    @classmethod
    def unsaved(cls, account_id: int, day: date) -> "CashAnchorFact":
        """Return a balance typed for *day* that nobody has saved, its figure left out.

        For the question the balance form asks before its save: what the account's
        records come to that day.  The figure is not read
        (:attr:`~app.services.cash_ledger.CashLedgerWalk.unread`), and the id is one no
        stored row has.

        Args:
            account_id: The account.
            day: The day the balance is for.
        """
        return cls(
            anchor_id=_NOT_SAVED, account_id=account_id, anchor_balance=ZERO,
            observed_on=ObservedOn(day),
            asserted_at=datetime.combine(day, time.min, tzinfo=timezone.utc),
            recorded_on=day,
        )


def cash_anchor_facts(account_id: int) -> list[CashAnchorFact]:
    """Return an account's balance assertions as facts, in assertion order.

    Loads the account's :class:`~app.models.account.AccountAnchorHistory` rows
    (:func:`anchor_facts_by_account` says which) ordered by
    ``(observed_on, created_at, id)`` -- BUSINESS date first,
    the recording instant breaking a same-day tie so the last one recorded is
    that day's closing balance, and ``id`` breaking a same-instant tie
    deterministically.

    **The order is BUSINESS-DATE, because every consumer reads business-date
    order.**  The rows were loaded
    ``(created_at, id)`` while ``observed_on`` was DERIVED from ``created_at``
    and therefore monotone in it; plan step 2 made the column user-supplied and
    broke that, so the loader now states the order the partition actually uses.
    Getting this wrong is not cosmetic, though what it costs CHANGED at plan
    step X-f3c-2a.  It used to choose which correction books
    ``account_opening`` versus ``account_trueup`` and which one the fold's seed
    swallowed -- three consumers, one keyed on the flag and two on the
    position, which is why "the FIRST is the opening" had to be a single true
    statement rather than three that happen to agree.  All three read
    ``budget.account_openings`` now.  What still rests on this order is the
    REPLAY: :func:`app.services.balance_at._assertions.assertion_corrections`
    walks the assertions in it, and each correction is measured against the one
    before, so a mis-ordered pair still moves two corrections.

    Measured: a fixture that pinned a true-up's instant to an
    exact second while the origination carried the same second plus microseconds
    inverted the two and posted a ``$1,307.66`` true-up to the ledger as the
    account's OPENING.

    **Every assertion, not just the latest.**  Reading only the newest row is
    what makes today's projection fabricate the past: measured on production
    2026-07-25, Checking carries 52 assertions over 119 days and the shipping
    scalar answers ALL 8 pre-anchor periods with today's balance while the
    period map omits them entirely (finding B-18 / cash D3).  A fold over every
    assertion has no such state to invent.

    Args:
        account_id: The account whose assertion history to load.

    Returns:
        The account's :class:`CashAnchorFact` list, chronological.  Empty only
        for an account with no history rows -- unreachable in production
        (migration ``cfb15e782f86`` plus the ``account_service.create_account``
        factory guarantee one), and the state
        :func:`app.services.cash_ledger.resolve_anchor` raises on.
    """
    return anchor_facts_by_account((account_id,)).get(account_id, [])


def anchor_facts_by_account(
    account_ids: Collection[int],
) -> dict[int, list[CashAnchorFact]]:
    """Return each of *account_ids*' balance assertions, in assertion order.

    The ONE load of the assertion table, over one account's ids or every
    account one owner holds (**ruling#2623**, as
    :func:`~._openings.governing_openings` is for the openings): one statement whatever
    the number of accounts, its order :func:`cash_anchor_facts`' and its
    reasons.  The rows are grouped by account in the order they arrive, so
    each account's list keeps that order.  A list starts at the balance the
    account's opening names, where it names one
    (:func:`~._openings.from_the_opening_on_clause`).

    Args:
        account_ids: The accounts whose assertion history to load.

    Returns:
        ``{account id: its CashAnchorFact list, chronological}``; an account
        carrying no row is absent.
    """
    rows = (
        db.session.query(AccountAnchorHistory)
        .filter(
            AccountAnchorHistory.account_id.in_(account_ids),
            # The owner's typed balances and nothing else (plan step
            # ``balance:X-bj-1``, ruling **R-JN**): a bank statement's
            # placement sits in the same relation and is no balance he
            # typed (ruling **R-IS**).  What it says of a card's day is
            # read beside these, never as one of them (step#7917,
            # ``balance_at._closed_days``).
            owner_declared_clause(),
            from_the_opening_on_clause(),
        )
        .order_by(
            AccountAnchorHistory.observed_on,
            AccountAnchorHistory.created_at,
            AccountAnchorHistory.id,
        )
        .all()
    )
    by_account: dict[int, list[CashAnchorFact]] = {}
    for row in rows:
        facts = by_account.setdefault(row.account_id, [])
        facts.append(CashAnchorFact(
            anchor_id=row.id,
            account_id=row.account_id,
            anchor_balance=Decimal(str(row.anchor_balance)),
            # The business date the partition turns on, READ rather than
            # derived (ruling R-DH, plan step 2), beside the recording instant
            # that only breaks a same-day tie.  ``observed_on`` was
            # ``to_display_date(created_at)`` until the column existed, and the
            # backfill is that derivation verbatim -- so the switch moved no
            # figure and every row keeps the day the engine already gave it.
            observed_on=ObservedOn(row.observed_on),
            asserted_at=utc_instant(row.created_at),
            # The day it was TYPED, stored rather than converted out of
            # ``created_at`` -- finding N-299.  See the attribute's docstring:
            # the caption that reads it compares against ``observed_on``, and
            # the two must come off one clock.
            recorded_on=row.recorded_on,
        ))
    return by_account


def statement_coverage(anchors: Iterable[CashAnchorFact]) -> StatementCoverage:
    """Return the clearing rule for an account, from its assertion facts.

    Takes the facts rather than an account id, so a caller already holding them
    -- a :class:`~app.services.cash_ledger.CashLedgerWalk`, whose ``coverage`` this is --
    pays no second query, and a caller that does not (:func:`coverage_for`) has exactly
    one place that turns an id into them.

    Args:
        anchors: The account's assertions in walk order
            (:func:`cash_anchor_facts`, ``(observed_on, created_at, id)``
            ascending).  **The day order is this function's precondition
            and its only one**: :meth:`.StatementCoverage.anchor_holding`
            bisects ``observed_days``, so a list not ascending in
            ``observed_on`` would answer the UNKNOWN arm wrongly.  It is stated
            once at the loader (finding N-133 / R1) rather than re-sorted here.
            An empty list is legal and yields a coverage that clears nothing,
            which is the honest answer for an account whose owner has never
            declared a balance -- production-unreachable (migration
            ``cfb15e782f86`` plus ``account_service.create_account`` guarantee
            an opening row) and answered rather than raised, exactly as the walk
            answers it.

    Returns:
        The account's :class:`~._holding.StatementCoverage`.
    """
    ordered = list(anchors)
    return StatementCoverage(
        anchor_ids=tuple(anchor.anchor_id for anchor in ordered),
        observed_days=tuple(anchor.observed_on for anchor in ordered),
    )


def coverage_for(account_id: int) -> StatementCoverage:
    """Return *account_id*'s clearing rule, loading its assertions.

    The DATABASE twin of :func:`statement_coverage`, for a caller that
    holds no walk: the card's list of payments already marked paid
    (``reconcile_service._marked``).  A caller holding the walk reads
    :attr:`~app.services.cash_ledger.CashLedgerWalk.coverage` and pays no query.  Both
    build from one loader's order, so the two cannot come to disagree.

    It loads ROWS and not one ``MAX``: which statement cleared a line is a question
    about a PARTICULAR assertion.  One indexed read per account
    (``idx_anchor_history_account`` leads on ``account_id``).

    Args:
        account_id: The account whose clearing rule to build.

    Returns:
        Its :class:`~._holding.StatementCoverage`.  An account with no
        assertion history yields one that clears nothing -- the same honest
        emptiness :func:`~app.services.cash_ledger.reconciled_through` answers with a ``None``
        day.
    """
    return statement_coverage(cash_anchor_facts(account_id))


def coverage_by_account(
    account_ids: Collection[int],
) -> dict[int, StatementCoverage]:
    """Return each of *account_ids*' clearing rule: :func:`coverage_for` over many.

    One statement whatever the number of accounts, for the reader that works out the day
    of many cards' payments at once (``money_moved._worked_out``).

    Args:
        account_ids: The accounts whose clearing rules to build.

    Returns:
        ``{account id: its StatementCoverage}``, one per account; one with no assertion
        history clears nothing.
    """
    facts = anchor_facts_by_account(account_ids)
    return {
        account_id: statement_coverage(facts.get(account_id, []))
        for account_id in account_ids
    }
