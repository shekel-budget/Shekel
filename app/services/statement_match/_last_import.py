"""What the account's MOST RECENT import did, beside the hero.

Plan step ``bank_import:X-gj-1b``.  The locked direction
(``docs/design/bank_import_audit.md``, "The page") puts one line right of the
hero's four figures -- *Last import <day> - N lines recorded - N filed at
import - receipt* (*filed by rules* until step#1038, ruling#5726, when a
card's cash back, which no rule files, joined the count) -- so that a routine
session reads *import, read the receipt, work the inbox, see the difference
reach zero*.  This module is the whole of what that line states.

**It is PROVENANCE and not a figure that answers "am I done"**, which is why
it is its own value rather than three more fields on
:class:`~._hero.Hero`.  That class carries one comparison on one day and
documents its three money figures as all-or-nothing; what an import wrote is a
fact about an act the owner performed, and it is present or absent on its own.

**One row read and, when it finds one, two COUNTS** -- and neither is
asked at all of an account nobody has imported into.  How many lines an
import WROTE is DERIVED from the sightings since plan step
``bank_import:X-f6b-1`` (ruling **R-IY**): the lines it was the FIRST to
sight, read off the one aggregate the statements page's *New* column reads
(:meth:`~app.models.statement_import.StatementLineSighting.counts_by_import`),
so the two surfaces cannot report one import two ways.  How many of those
lines the import filed with no press is a fact about the acts that name them.
Counting the lines rather than the acts is what makes the sentence's halves
comparable: an import files one line per act today
(:func:`~._filing.file_new_swipes` submits one creation per line), so the two
agree on every input that exists, and counting lines stays true of a multi-line
act that does not exist yet.

**The filed count is EXACT rather than an approximation of one.**
``filed_at_import`` is written ``TRUE`` only by a
:attr:`~._batch.Consent.STANDING` pass, the only door that assembles one is
:func:`~._filing.file_new_swipes`, and it reaches
``_fresh_line_ids(account_id, import_id)`` alone (ruling
**bank_import:R-GI**) -- so an act filed at import naming a line import X first
sighted was performed by import X's own filing run, and no second column has
to record that.

Measured on a restored production clone 2026-08-30 (``shekel_xgj1b_m``, the
developer's own account 1): three imports, the newest of them
``2026-08-24 20:45 UTC`` recording **2** of the **42** lines its file held --
which is what a re-import of an overlapping span looks like, and why the line
states what was RECORDED rather than what the file contained.

**The two reads narrow by DIFFERENT columns, and that is deliberate rather
than an oversight.**  The ACTS are narrowed by owner and account, which is
what :func:`~._accepted_view.accepted_counts` and
:func:`~._filing.import_filed_acts` both do and for the reason recorded there.
The IMPORT is narrowed by account ALONE, exactly as
:func:`~app.services.statement_import.import_history` narrows it: an import
belongs to one account, the route has already proved that account is the
caller's, and ``statement_imports.user_id`` records WHO PERFORMED the import
rather than who owns the row.  Adding it here would read as a second
ownership check while actually being a filter that could one day hide a real
import from the account's owner.  Censused on a restored production clone
2026-08-30: 0 imports carry a ``user_id`` differing from their account's.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.statement_import import (
    BankStatementLine,
    StatementImport,
    StatementLineSighting,
)
from app.models.statement_match import StatementMatch

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from datetime import datetime


@dataclass(frozen=True)
class LastImport:
    """What the newest import on this account did.

    Attributes:
        at: WHEN the import ran, as the stored UTC instant.  **Not a date**,
            because truncating it here would truncate it in UTC: an import
            performed at 21:00 Eastern is stored on the NEXT UTC day, and the
            owner would read their own evening's work under tomorrow's date.
            The display timezone is the presentation layer's
            (``local_datetime``), which is the project's standing rule for
            every ``timestamptz`` it renders.
        recorded_count: How many lines that import was the FIRST to sight
            -- derived from the sightings by the one aggregate the statements
            page's *New* column reads, so this line and that column are one
            fact.  It is not the size of the file: a re-import of an
            overlapping span records 0, which is what makes idempotency
            visible rather than merely true.
        filed_at_import: How many of those lines the import filed with no
            press (**R-GH**, **R-GT**): under a standing rule, or as a card's
            cash back, which no rule files (step#1038, ruling#5675).  A
            SUBSET of *recorded_count* by
            construction -- every line it counts was first sighted by that
            import -- so the sentence's two halves can be read against each
            other.
    """

    at: "datetime"
    recorded_count: int
    filed_at_import: int


def _filed_at_import(owner_id: int, account_id: int, import_id: int) -> int:
    """Return how many of *import_id*'s lines the import filed with no press.

    **Joined on the COMPOSITE key the model states**, so the account equality
    travels IN the join as well as in this reader's own ``WHERE`` -- the
    reason :attr:`~app.models.statement_match.StatementMatch.line` is
    composite (finding **bank_import:N-358**, closed at plan
    step ``bank_import:X-gf-2``).  The filter below bounds the LINES to one
    account; the join carries that same equality to the
    act, so none reached here can belong to another account whatever a
    future caller passes.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account, which bounds both the lines and the acts.
        import_id: The import whose first-sighted lines to count over
            (:meth:`~app.models.statement_import.StatementLineSighting
            .first_import_of_each_line`, the one spelling of *first*).

    Returns:
        The number of lines of that import which an act filed with no press
        names.
        ``0`` for an account no import has filed anything on.

        **One row per line, with no ``DISTINCT`` to make it so.**
        ``uq_statement_matches_bank_line`` holds a line to at most one
        match, so this join can emit it at most once.  A de-duplication here
        would be a fence over a guarantee the database already holds.
    """
    first = StatementLineSighting.first_import_of_each_line(account_id)
    return (
        db.session.query(db.func.count(BankStatementLine.id))
        .join(first, first.c.line_id == BankStatementLine.id)
        .join(
            StatementMatch,
            db.and_(
                StatementMatch.bank_line_id == BankStatementLine.id,
                StatementMatch.account_id == BankStatementLine.account_id,
            ),
        )
        .filter(
            BankStatementLine.account_id == account_id,
            first.c.import_id == import_id,
            StatementMatch.user_id == owner_id,
            StatementMatch.filed_at_import.is_(True),
        )
        .scalar()
    )


def _newest(account_id: int) -> "tuple[int, datetime] | None":
    """Return the id of an account's newest import and when it ran, or ``None``.

    **Newest by the act order the MODEL states** (plan step ``bank_import:X-f6b-1``): this
    read and ``import_history`` spelled ``created_at DESC, id DESC`` separately until the
    sighting relation made a third and fourth reader of the same key, at which point one home
    stopped being the speculative abstraction rule 13 forbids and became rule 14.  It lives on
    the model because ``statement_import`` imports THIS package (``_undo`` takes
    ``release_matches``), so an edge back would close a cycle.

    Args:
        account_id: The account.
    """
    return (
        db.session.query(StatementImport.id, StatementImport.created_at)
        .filter(StatementImport.account_id == account_id)
        .order_by(*(column.desc() for column in StatementImport.act_order()))
        .first()
    )


def newest_import_at(account_id: int) -> "datetime | None":
    """Return when an account's newest import ran, or ``None`` where it has none.

    What an import records by itself carries this same instant, since both are written in one
    transaction, so what was answered since the import begins AT it.

    Args:
        account_id: The account, which the route proved is the caller's.
    """
    found = _newest(account_id)
    return None if found is None else found[1]


def last_import(owner_id: int, account_id: int) -> "LastImport | None":
    """Return what the newest import on *account_id* did, or ``None``.

    Args:
        owner_id: The user the route proved owns the account.  It narrows the
            ACTS, which is the narrowing :func:`~._accepted_view
            .accepted_counts` and :func:`~._filing.import_filed_acts` both apply
            for the reason recorded there: a reader feeding a screen narrows
            by the same columns the write door does.
        account_id: The account whose imports to read.  It alone narrows the
            IMPORT, exactly as :func:`~app.services.statement_import
            .import_history` does -- an import belongs to one account, and the
            route has already proved that account is the caller's.

    Returns:
        The :class:`LastImport`, or ``None`` for an account nobody has
        imported into -- which is a real and ordinary state, and the state the
        hero already has its own arm for.
    """
    found = _newest(account_id)
    if found is None:
        return None
    import_id, created_at = found
    # The newest import's own row of the ONE aggregate, or ``(0, 0)`` for an
    # import that wrote no sighting at all.
    counted = db.session.execute(
        StatementLineSighting.counts_by_import(account_id)
        .where(StatementLineSighting.import_id == import_id),
    ).one_or_none()
    return LastImport(
        at=created_at,
        recorded_count=0 if counted is None else counted.first,
        filed_at_import=_filed_at_import(owner_id, account_id, import_id),
    )
