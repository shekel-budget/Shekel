"""The door that removes ONE recorded bank line, and what it would take.

step#1241 (finding#1458, ruling#5281).  **The import refusals are about one
LINE, and the only undo was a whole IMPORT.**  When a bank rewords a line the
app already holds, ``StatementLineConflict`` refuses the file, and the repair
it offered was to delete the import that recorded the line.  From plan step
``bank_import:X-f6b-1`` until this door a line went only with the LAST import
showing it (``budget.remove_line_left_unsighted``), so that repair meant
deleting every import that showed the line, with every line and accepted
match those imports alone held.  Measured read-only on production
2026-12-21, that was several imports and far more lines than the one being
repaired (the figures are in step#1241's root-cause check, not here: this
repository is public).  This door repairs that one line.

**It is the import delete's act, narrowed to one line, in that door's order**
(:func:`~._undo.delete_import`): every fact is read while the rows exist; the
match naming the line is RELEASED through the one door that releases a match;
the balances worked out over its day are withdrawn; the imports that showed it
stop covering its day; the line goes; and the merchants only it named, with no
rule, are forgotten.  Each step but the coverage calls the door the import
delete calls, so what a release, a withdrawal and a forgetting mean is decided
once; the delete needs no coverage step, because it takes the whole window.

* **The match.**  A line is in at most one (``uq_statement_match_members_line``),
  but a match may name several lines, and a match is released whole: the
  others go back to unexplained and stay recorded.  The release takes any row
  the review CREATED from the match (ruling **R-GG**), so this act MOVES MONEY
  exactly where the import delete does.  A refusing release (a created row the
  owner has edited since) blocks the whole act before anything is written.
* **The balances.**  ``LineChange(days=(day,), import_id=None)``: every
  placement worked out over the line's day is withdrawn, the imports' own
  among them.  None is exempt because every import STANDS: the record door
  spares the import whose own new lines it records, and the delete door the
  one it deletes, whose level goes with it; here no import goes, and a
  balance its file placed over the day was worked out with a line that is
  gone.  Whether a balance rests on the day decides, as at both doors
  (:func:`~._anchor.resting_on`), so an import's balance placed before the
  day stands.  The releases this writes name no import, which is what a
  removed line is: nothing that changed the lines still exists to be named.
* **The coverage.**  Each import that showed the line stops covering its day
  (:func:`~app.services.bank_file_coverage.withdraw_coverage`,
  **ruling#5438**) until a file whose
  window holds the day is imported, so no balance is walked across the day
  without the line.  A balance whose file states its own day is never
  withdrawn (**ruling#5117**), so withdrawing more balances could not have
  stopped that walk.  An import whose window holds the day without showing
  the line still covers it.
* **The line.**  Deleting its row takes every sighting, source id and skip it
  has by cascade, and ``fk_statement_match_members_line_account`` would refuse
  it while a match still named it: the release above is what makes the delete
  succeed, so that ordering is CHECKED rather than merely observed.
* **The imports stand.**  Each one that showed the line loses one sighting,
  so its line count on the imports table drops by one, and the line's day
  from what it covers; the pairing with the bank's account is untouched.

**What the page previews and what the door does are ONE value**
(:class:`LineRemovalPreview`): the page of one day's lines reads
:func:`lines_posted_on`, and :func:`remove_line` reads the same producer
(:func:`_previews`) for the line it removes and acts on what it returned --
the match it releases and the merchants it forgets -- so a confirmation
cannot name a removal different from the one the press performs.

**It does not LOG the act**, for the import delete's reason: a business event
asserting that a line was removed must not sit in the log when the transaction
that would have removed it failed, so the route offering Remove
(``routes.accounts.statement_lines``) emits ``EVT_STATEMENT_LINE_REMOVED``
after its commit.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no ``flask`` / ``request`` / ``session`` /
``current_app`` import.  It MUTATES and does NOT commit -- the route owns the
unit of work, which is what makes a refusal here leave nothing behind.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import ColumnElement, select

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine, StatementImport
from app.models.statement_line_skip import StatementLineSkip
from app.models.statement_match import StatementMatchMember
from app.services.bank_file_coverage import withdraw_coverage
from app.services.statement_match import release_match, removals_by_match

from ._anchor import LineChange, release_anchors_from, resting_on
from ._balance import placements_of, standing_bank_levels
from ._merchants import forget_merchants
from ._reads import orphan_merchants_by_line


@dataclass(frozen=True)
class LineRemovalPreview:  # pylint: disable=too-many-instance-attributes
    """What removing one recorded bank line would take back, and what stops it.

    Pylint: ``too-many-instance-attributes`` (11/7) -- eleven because the
    confirmation states eight facts and the door acts on three more (the line,
    its day and the match it releases), each read once for both.  It is
    :class:`~._reads.ImportRemovalPreview`'s reason: a destructive control
    that hides some of what it destroys is the defect these values exist to
    prevent.

    Attributes:
        line_id: The line.
        posted_on: The day the bank posted it, which is the one day a placed
            balance is asked about (:class:`~._anchor.LineChange`).
        imports: How many imports show it.  Every one STANDS: each one's
            line count drops by one (``ImportRecord.line_count``), and each
            stops covering :attr:`posted_on` (:mod:`app.services.bank_file_coverage`).
        match_id: The accepted match naming it, or ``None``.  At most one
            (``uq_statement_match_members_line``).
        freed_lines: How many OTHER lines that match names.  A match is
            released whole, so these go back to unexplained and stay
            recorded.
        rows: How many rows the review CREATED from that match and the release
            would destroy (ruling **R-GG**).
        cash: What those rows come to, signed, positive INTO the account: the
            money the account would stop recording.
        blocked: The release's refusal, or ``None``.  When set, the press
            changes nothing, and :attr:`rows` and :attr:`cash` are zero
            because a refused release removes nothing
            (``PlannedRemovals.rows``).
        skipped: Whether the owner had answered that nothing explains it.  The
            answer goes with the line, and re-importing it asks again.
        anchors: How many placed balances rest on :attr:`posted_on` and would
            be withdrawn -- the imports' own that showed the line among them.
        merchant_ids: The merchants only this line names, with no rule, which
            the removal forgets (:func:`~._reads.orphan_merchants_by_line`),
            ascending.
    """

    line_id: int
    posted_on: date
    imports: int
    match_id: "int | None"
    freed_lines: int
    rows: int
    cash: Decimal
    blocked: "str | None"
    skipped: bool
    anchors: int
    merchant_ids: "tuple[int, ...]"


@dataclass(frozen=True)
class RecordedLine:
    """One recorded bank line on the page of its day, and its Remove.

    Attributes:
        line: The line.  Its amount, and what the latest import to show it
            calls it (:attr:`~app.models.statement_import.BankStatementLine
            .description`), are read off it.
        imports: The imports that show it, newest first by
            :attr:`~app.models.statement_import.StatementImport.act_key`, the
            order of the imports table.  Every one STANDS when the line is
            removed, one line fewer.
        removal: What removing it would take back, or what stops it.
    """

    line: BankStatementLine
    imports: "tuple[StatementImport, ...]"
    removal: LineRemovalPreview


@dataclass(frozen=True)
class LineRemoval:  # pylint: disable=too-many-instance-attributes
    """What removing one recorded bank line actually did.

    Pylint: ``too-many-instance-attributes`` (12/7) -- twelve because the
    receipt names the line that went (four facts, read before it went) and
    the eight things its removal undid.  ``ImportRemoval`` carries the same
    disable for the same reason.

    Every count is the act's own, taken as it ran, because afterwards the rows
    are gone.

    Attributes:
        line_id: The line that went.
        posted_on: The day the bank posted it.
        amount: Its signed amount, positive INTO the account.
        description: What the latest import to show it called it, so the
            receipt names the line the owner pressed Remove on.
        imports: How many imports showed it.  Each stands, one line fewer,
            and no longer covers :attr:`posted_on` (:mod:`app.services.bank_file_coverage`).
        match_released: Whether a match naming it was released.
        freed_lines: How many other lines that match named, now unexplained.
        rows_removed: Rows the review had CREATED from that match, removed
            with it (ruling **R-GG**).
        cash_removed: The signed money the account has stopped recording,
            positive INTO the account.
        skip_forgotten: Whether the owner's skip of it went with it.
        anchors_released: Placed balances withdrawn because they rested on its
            day.
        merchants_forgotten: Merchants only it named, with no rule, deleted.
    """

    line_id: int
    posted_on: date
    amount: Decimal
    description: str
    imports: int
    match_released: bool
    freed_lines: int
    rows_removed: int
    cash_removed: Decimal
    skip_forgotten: bool
    anchors_released: int
    merchants_forgotten: int


def _owned_lines(
    owner_id: int, account_id: int, which: "ColumnElement[bool]",
) -> "list[BankStatementLine]":
    """Return the lines *which* selects on this owner's account.

    ONE read for the page and the door, narrowed by the account and by its
    OWNER whatever else selects the lines: a line carries no ``user_id``, so
    the owner is reached through its account.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account the lines must be on.
        which: What else selects them: one line's id for the door, one
            posted day for the page.

    Returns:
        The lines, ascending by id, each with its sightings and each
        sighting's import loaded (both relationships are eager, so this is
        one statement).  A line *which* selects on another account, or on
        another owner's, is absent.
    """
    return (
        db.session.query(BankStatementLine)
        .join(Account, Account.id == BankStatementLine.account_id)
        .filter(
            which,
            BankStatementLine.account_id == account_id,
            Account.user_id == owner_id,
        )
        .order_by(BankStatementLine.id)
        .all()
    )


def _matches_naming(
    account_id: int, line_ids: "set[int]",
) -> "dict[int, tuple[int, int]]":
    """Return, per line a match names, that match and how many OTHER lines it names.

    One statement: every line member of every match naming one of
    *line_ids*.  A line is in at most one match, so each asked line maps to
    one.

    Args:
        account_id: The account.
        line_ids: The lines asked about.

    Returns:
        ``{line_id: (match_id, other_lines)}``, covering only the lines a
        match names.
    """
    naming = (
        select(StatementMatchMember.match_id)
        .where(
            StatementMatchMember.account_id == account_id,
            StatementMatchMember.bank_statement_line_id.in_(line_ids),
        )
    )
    members = (
        db.session.query(
            StatementMatchMember.match_id,
            StatementMatchMember.bank_statement_line_id,
        )
        .filter(
            StatementMatchMember.account_id == account_id,
            StatementMatchMember.match_id.in_(naming),
            StatementMatchMember.bank_statement_line_id.isnot(None),
        )
        .all()
    )
    lines_of: "dict[int, list[int]]" = {}
    for match_id, line_id in members:
        lines_of.setdefault(match_id, []).append(line_id)
    return {
        line_id: (match_id, len(named) - 1)
        for match_id, named in lines_of.items()
        for line_id in named
        if line_id in line_ids
    }


def _skipped(account_id: int, line_ids: "set[int]") -> "set[int]":
    """Return which of *line_ids* the owner has skipped.

    Args:
        account_id: The account.
        line_ids: The lines asked about.

    Returns:
        The skipped ones.
    """
    return {
        line_id for (line_id,) in (
            db.session.query(StatementLineSkip.bank_statement_line_id)
            .filter(
                StatementLineSkip.account_id == account_id,
                StatementLineSkip.bank_statement_line_id.in_(line_ids),
            )
            .all()
        )
    }


def _previews(
    owner_id: int, account_id: int, lines: "list[BankStatementLine]",
) -> "dict[int, LineRemovalPreview]":
    """Return the :class:`LineRemovalPreview` of each of *lines*.

    A fixed number of statements however many lines are asked about, so a
    page listing one day's lines previews every Remove on it at once.  The
    rows and the refusal are the release door's own derivation
    (``statement_match.removals_by_match``), the balances are
    :func:`~._anchor.resting_on` over the placements standing now -- the
    predicate :func:`~._anchor.release_anchors_from` acts on -- and the
    merchants are :func:`~._reads.orphan_merchants_by_line`.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account.
        lines: The lines, from :func:`_owned_lines`.

    Returns:
        ``{line_id: LineRemovalPreview}`` over *lines*.
    """
    line_ids = {line.id for line in lines}
    matches = _matches_naming(account_id, line_ids)
    removals = removals_by_match(
        owner_id, account_id, {match_id for match_id, _ in matches.values()},
    )
    skipped = _skipped(account_id, line_ids)
    standing = placements_of(account_id, standing_bank_levels(account_id))
    orphans = orphan_merchants_by_line(account_id)
    previews: "dict[int, LineRemovalPreview]" = {}
    for line in lines:
        match_id, freed_lines = matches.get(line.id, (None, 0))
        # Absent when the release would neither remove nor refuse, which is
        # most matches: one between rows that already existed.
        planned = removals.get(match_id)
        previews[line.id] = LineRemovalPreview(
            line_id=line.id,
            posted_on=line.posted_on,
            imports=len(line.sightings),
            match_id=match_id,
            freed_lines=freed_lines,
            rows=0 if planned is None else len(planned.rows),
            cash=Decimal("0.00") if planned is None else planned.cash_amount,
            blocked=None if planned is None else planned.refusal,
            skipped=line.id in skipped,
            anchors=len(resting_on(standing, LineChange(
                days=(line.posted_on,), import_id=None,
            ))),
            merchant_ids=tuple(orphans.get(line.id, ())),
        )
    return previews


def lines_posted_on(
    owner_id: int, account_id: int, day: date,
) -> "tuple[RecordedLine, ...]":
    """Return every line recorded as posted on *day*, each with its Remove.

    **The read of the page offering Remove** (step#1241): the page the import
    refusals lead to, so the owner sees the recorded line in the way, the
    imports that show it, and what removing it would take.  Its previews are
    :func:`_previews`, the producer :func:`remove_line` acts on.

    A fixed number of statements however many lines the day holds: one for
    the lines with their sightings and their imports, and :func:`_previews`'
    fixed count.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account the lines must be on.
        day: The day the bank posted them.

    Returns:
        The day's :class:`RecordedLine` values, in the order they were first
        recorded (ascending id).  Empty when nothing is recorded on that day,
        and when the account is not this owner's.
    """
    lines = _owned_lines(
        owner_id, account_id, BankStatementLine.posted_on == day,
    )
    if not lines:
        return ()
    previews = _previews(owner_id, account_id, lines)
    return tuple(
        RecordedLine(
            line=line,
            imports=tuple(sorted(
                (sighting.statement_import for sighting in line.sightings),
                key=lambda statement_import: statement_import.act_key,
                reverse=True,
            )),
            removal=previews[line.id],
        )
        for line in lines
    )


def remove_line(line_id: int, owner_id: int, account_id: int) -> LineRemoval:
    """Remove one recorded bank line, and what rests on it.

    The order is the guarantee, and it is :func:`~._undo.delete_import`'s:
    every fact the receipt needs is read while the rows exist; the match
    naming the line is RELEASED through the one door that releases a match;
    the balances resting on its day are withdrawn; the imports that showed it
    stop covering its day; only then does the line go, taking its sightings,
    source ids and skip with it; and the merchants only it named are
    forgotten once no sighting names them.

    **The balances go BEFORE the coverage does**, because which balances
    rested on the day is read off the stretches the imports covered when each
    was worked out (:func:`~._balance.placements_of`): read after the day is
    uncovered, a balance worked out across it would read as starting the day
    after, and stand.

    Does NOT commit -- the route owns the session boundary.

    Args:
        line_id: The line to remove.
        owner_id: The user the route proved owns the account.
        account_id: The account it must be on.

    Returns:
        The :class:`LineRemoval`.

    Raises:
        ValidationError: When *line_id* names no line on this owner's
            account, when the match naming it has gone since it was read, or
            when that match created a row the owner has EDITED since -- that
            release refuses before anything is written, and the refusal takes
            the whole removal with it.
    """
    lines = _owned_lines(
        owner_id, account_id, BankStatementLine.id == line_id,
    )
    if not lines:
        raise ValidationError(
            "That bank line is no longer there.  Reload the page; nothing "
            "was changed."
        )
    line = lines[0]
    # Read BEFORE anything goes: afterwards the row is gone and an attribute
    # read off it is the session's memory rather than the database's.
    preview = _previews(owner_id, account_id, lines)[line_id]
    amount = line.amount
    description = line.description
    showed_it = [sighting.import_id for sighting in line.sightings]

    released = (
        None if preview.match_id is None
        else release_match(preview.match_id, owner_id, account_id)
    )
    # Every balance worked out over the line's day goes BEFORE the line does,
    # the import delete's order.  No import is named, because none goes: the
    # import's own balance resting on the day was worked out with the line.
    anchors_released = release_anchors_from(account_id, LineChange(
        days=(preview.posted_on,), import_id=None,
    ))
    db.session.flush()
    withdraw_coverage(account_id, showed_it, preview.posted_on)

    # ONE statement, and the database disposes of the rest: the sightings by
    # ``fk_statement_line_sightings_line_account``, the source ids by
    # ``fk_line_source_ids_line_account`` and a skip by
    # ``fk_statement_line_skips_line_account``, all CASCADE.  A bulk delete
    # and not ``session.delete``: the ORM deletes the loaded sightings first,
    # ``budget.remove_line_left_unsighted`` then takes the line with the
    # last, and the ORM's own DELETE of it matches no row -- measured
    # 2026-12-21, as SQLAlchemy's "expected to delete 1 row(s); 0 were
    # matched".
    db.session.query(BankStatementLine).filter(
        BankStatementLine.id == line_id,
        BankStatementLine.account_id == account_id,
    ).delete(synchronize_session=False)
    # The database just removed rows this session still holds -- the line
    # and its sightings.  Expire, so a reader in the same transaction sees
    # the rows as they are rather than as they were loaded.
    db.session.expire_all()

    merchants_forgotten = forget_merchants(
        account_id, list(preview.merchant_ids),
    )
    db.session.flush()

    return LineRemoval(
        line_id=line_id,
        posted_on=preview.posted_on,
        amount=amount,
        description=description,
        imports=preview.imports,
        match_released=released is not None,
        freed_lines=preview.freed_lines,
        rows_removed=0 if released is None else released.removed_rows,
        cash_removed=(
            Decimal("0.00") if released is None else released.removed_cash
        ),
        skip_forgotten=preview.skipped,
        anchors_released=anchors_released,
        merchants_forgotten=merchants_forgotten,
    )
