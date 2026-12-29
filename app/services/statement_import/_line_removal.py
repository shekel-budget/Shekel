"""The door that removes ONE recorded bank line, and the page of one day's lines.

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
  exactly where the import delete does.  A release that is refused blocks the
  whole act before anything is written.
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

**What the question says and what the door does are ONE value**
(:class:`LineRemoval`): the question asked before the press is this act, done
and taken back by the route (step#7253), so it cannot name a removal different
from the one the press performs.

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

from sqlalchemy import ColumnElement

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine, StatementImport
from app.models.statement_line_skip import StatementLineSkip
from app.models.statement_match import StatementMatchMember
from app.services.bank_file_coverage import withdraw_coverage
from app.services.statement_match import UndoPlan, release_matches

from ._anchor import LineChange, release_anchors_from
from ._merchants import forget_merchants
from ._reads import orphan_merchants_by_line


@dataclass(frozen=True)
class RecordedLine:
    """One recorded bank line on the page of its day.

    Attributes:
        line: The line.  Its amount, and what the latest import to show it
            calls it (:attr:`~app.models.statement_import.BankStatementLine
            .description`), are read off it.
        imports: The imports that show it, newest first by
            :attr:`~app.models.statement_import.StatementImport.act_key`, the
            order of the imports table.  Every one STANDS when the line is
            removed, one line fewer.
    """

    line: BankStatementLine
    imports: "tuple[StatementImport, ...]"


@dataclass(frozen=True)
class LineRemoval:  # pylint: disable=too-many-instance-attributes
    """What removing one recorded bank line actually did.

    Pylint: ``too-many-instance-attributes`` (11/7) -- eleven because the
    receipt names the line that went (four facts, read before it went) and
    the seven things its removal undid.  ``ImportRemoval`` carries the same
    disable for the same reason.

    Every count is the act's own, taken as it ran, because afterwards the rows
    are gone.  The question asked before the press and the receipt after it
    are both written from this one value (step#7253).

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
        undone: What became of everything that match named or made
            (:class:`~app.services.statement_match.UndoPlan`), empty where no
            match named the line.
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
    undone: UndoPlan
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


def _match_naming(account_id: int, line_id: int) -> "tuple[int | None, int]":
    """Return the match naming a line, and how many OTHER lines it names.

    Args:
        account_id: The account.
        line_id: The line.

    Returns:
        ``(match_id, other_lines)``, a line being in at most one match
        (``uq_statement_match_members_line``); ``(None, 0)`` where none names
        it.
    """
    names_a_line = db.session.query(StatementMatchMember.match_id).filter(
        StatementMatchMember.account_id == account_id,
        StatementMatchMember.bank_statement_line_id.isnot(None),
    )
    match_id = names_a_line.filter(
        StatementMatchMember.bank_statement_line_id == line_id,
    ).scalar()
    if match_id is None:
        return None, 0
    return match_id, names_a_line.filter(
        StatementMatchMember.match_id == match_id,
    ).count() - 1


def _is_skipped(account_id: int, line_id: int) -> bool:
    """Return whether the owner has answered that nothing explains a line."""
    return db.session.query(
        db.session.query(StatementLineSkip.id).filter(
            StatementLineSkip.account_id == account_id,
            StatementLineSkip.bank_statement_line_id == line_id,
        ).exists()
    ).scalar()


def _owned_line(
    owner_id: int, account_id: int, line_id: int,
) -> BankStatementLine:
    """Return one line of this owner's account, with what showed it.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account it must be on.
        line_id: The line.

    Raises:
        ValidationError: When it names no line there: the project's one answer
            for "not there" and "not yours".
    """
    lines = _owned_lines(
        owner_id, account_id, BankStatementLine.id == line_id,
    )
    if not lines:
        raise ValidationError(
            "That bank line is no longer there.  Reload the page; nothing "
            "was changed."
        )
    return lines[0]


def lines_posted_on(
    owner_id: int, account_id: int, day: date,
) -> "tuple[RecordedLine, ...]":
    """Return every line recorded as posted on *day*, with the imports showing each.

    **The read of the page offering Remove** (step#1241): the page the import
    refusals lead to, so the owner sees the recorded line in the way and the
    imports that show it.  What removing it would take is asked when Remove is
    pressed (:func:`remove_line`).

    One statement however many lines the day holds.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account the lines must be on.
        day: The day the bank posted them.

    Returns:
        The day's :class:`RecordedLine` values, in the order they were first
        recorded (ascending id).  Empty when nothing is recorded on that day,
        and when the account is not this owner's.
    """
    return tuple(
        RecordedLine(
            line=line,
            imports=tuple(sorted(
                (sighting.statement_import for sighting in line.sightings),
                key=lambda statement_import: statement_import.act_key,
                reverse=True,
            )),
        )
        for line in _owned_lines(
            owner_id, account_id, BankStatementLine.posted_on == day,
        )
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
            when that match may not be undone -- the release refuses before
            anything is written, and the refusal takes the whole removal with
            it.
    """
    line = _owned_line(owner_id, account_id, line_id)
    # Read BEFORE anything goes: afterwards the row is gone and an attribute
    # read off it is the session's memory rather than the database's.
    posted_on = line.posted_on
    amount = line.amount
    description = line.description
    showed_it = [sighting.import_id for sighting in line.sightings]
    match_id, freed_lines = _match_naming(account_id, line_id)
    skipped = _is_skipped(account_id, line_id)
    merchant_ids = orphan_merchants_by_line(account_id).get(line_id, [])

    undone = release_matches(
        () if match_id is None else (match_id,), owner_id, account_id,
    )
    # Every balance worked out over the line's day goes BEFORE the line does,
    # the import delete's order.  No import is named, because none goes: the
    # import's own balance resting on the day was worked out with the line.
    anchors_released = release_anchors_from(account_id, LineChange(
        days=(posted_on,), import_id=None,
    ))
    db.session.flush()
    withdraw_coverage(account_id, showed_it, posted_on)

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

    merchants_forgotten = forget_merchants(account_id, merchant_ids)
    db.session.flush()

    return LineRemoval(
        line_id=line_id,
        posted_on=posted_on,
        amount=amount,
        description=description,
        imports=len(showed_it),
        match_released=match_id is not None,
        freed_lines=freed_lines,
        undone=undone,
        skip_forgotten=skipped,
        anchors_released=anchors_released,
        merchants_forgotten=merchants_forgotten,
    )
