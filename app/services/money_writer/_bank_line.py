"""A record and the bank lines that show it: joining them, and letting them go.

**One function joins and one frees** (step#6235's Decision).  A match goes whole: undoing it
takes every record it names, and a removal or a move of one frees the line only where it is
the line's one record (**ruling#563**).  The database holds both to the same end: a match naming
no record is unrepresentable (ruling **R-CC54**).

**Neither checks what a page showed.**  Undo is asked of the bank line itself, so its page
names no line to compare; removing a record and moving one do, and each checks before it
writes.

**What a match brought into existence is recorded with it**, because undoing the match takes the
thing back, unless a person has changed it since (:mod:`._by_hand`).
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from app.extensions import db
from app.models.statement_match import (
    StatementMatch,
    StatementMatchCreation,
    StatementMatchMember,
)
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services.match_withdrawal import matches_split

from ._line_goes import AsShown, end_the_banks_day
from ._matched import reject_leaving_others
from ._records import records, transfer_of


@dataclass(frozen=True)
class Made:
    """One thing a match brought into existence, which undoing the match takes back.

    Exactly one of the three, as ``ck_statement_match_creations_one_subject`` holds.

    Attributes:
        side_id: A purchase recorded from the bank line.
        transaction_id: A plan row: a group's difference, a paycheck, or the envelope a
            purchase was recorded in.
        transfer_id: A transfer, made with its one-time definition.
    """

    side_id: int | None = None
    transaction_id: int | None = None
    transfer_id: int | None = None

    def __post_init__(self) -> None:
        """Refuse a value naming no thing, or two.

        Raises:
            ValueError: When not exactly one id is given: a programming error.
        """
        named = [self.side_id, self.transaction_id, self.transfer_id]
        if sum(one is not None for one in named) != 1:
            raise ValueError(f"A match made one thing by each record of it, not {self!r}.")


@dataclass(frozen=True)
class Joined:
    """These records are these bank lines: what one match says.

    Attributes:
        account_id: The account whose bank lines they are.
        owner_id: Its owner.
        line_ids: The bank lines, in the order they are to be named.
        side_ids: The records (``money_moved.Side.id``), likewise.
        filed_at_import: Whether an import did this with no press, rather than a person
            (ruling **R-GT**).  No default, so no door claims consent by leaving it out.
        made: What was brought into existence for this match.
    """

    account_id: int
    owner_id: int
    line_ids: tuple[int, ...]
    side_ids: tuple[int, ...]
    filed_at_import: bool
    made: tuple[Made, ...] = ()


def attach(joined: Joined, *, rest_side_id: int) -> int:
    """Record that these records are these bank lines.

    It raises no record's version: which line shows a record lives in a table of its own
    until step#6237 stores it on the side.

    Flushes; does not commit.

    Args:
        joined: What the match says.
        rest_side_id: Which of its records takes what the others leave of the lines: the only
            one, the one the caller landed the difference on, or, where the records already
            come to what the lines do, any of them.

    Returns:
        The match's id.

    Raises:
        ValueError: *rest_side_id* is not a record the match names.  The key would refuse it
            at the commit, where nothing says which match was being made.
    """
    if rest_side_id not in joined.side_ids:
        raise ValueError(
            f"Record {rest_side_id} takes the rest of a match naming only {joined.side_ids}."
        )
    match = StatementMatch(
        account_id=joined.account_id, user_id=joined.owner_id,
        filed_at_import=joined.filed_at_import,
        rest_entry_id=rest_side_id,
    )
    db.session.add(match)
    # Every row below carries the match's id in a composite key.
    db.session.flush()
    db.session.add_all([
        *(
            StatementMatchMember(
                match_id=match.id, account_id=joined.account_id,
                bank_statement_line_id=line_id,
            )
            for line_id in joined.line_ids
        ),
        *(
            StatementMatchMember(
                match_id=match.id, account_id=joined.account_id,
                transaction_entry_id=side_id,
            )
            for side_id in joined.side_ids
        ),
        *(
            StatementMatchCreation(
                match_id=match.id, account_id=joined.account_id, user_id=joined.owner_id,
                transaction_entry_id=made.side_id,
                transaction_id=made.transaction_id,
                transfer_id=made.transfer_id,
            )
            for made in joined.made
        ),
    ])
    db.session.flush()
    _forget_what_lines_said(records(joined.side_ids))
    return match.id


def release(
    side_ids: Collection[int], *, hand_on: Mapping[int, int] | None = None,
    his: Collection[int] = (),
) -> None:
    """Let go of whatever matches hold these records: each goes, and its lines are free.

    A match goes whole.  Where it names another record too, taking these out would leave
    that one explaining more than it moved, so it is refused (**ruling#563**).

    What would come free is asked first, by the caller that must check it or say it
    (:mod:`app.services.match_withdrawal`, which splits the matches by the same rule).

    Flushes only when a match named one of them, so the status code inside a caller's
    ``no_autoflush`` block writes no earlier for an unmatched record; and before it
    returns, because the keys refuse a record's removal or move while a match names it.

    Args:
        side_ids: The records leaving (``money_moved.Side.id``), the whole set one press
            takes, so a match naming two of them goes once.
        hand_on: ``{a record of what a match made: the match that takes it over}``, for a
            thing another match still shows: a transfer by its other side (ruling#5259), an
            envelope by another purchase in it (step#7253).
        his: Those of the records a match made that the owner has made his own, which stay
            and are written as his (:mod:`._line_goes`).

    Raises:
        ValidationError: When a match names one of them and another record.  Nothing is
            written.
    """
    going = set(side_ids)
    emptied, surviving = matches_split(going)
    reject_leaving_others(surviving, going)
    if hand_on:
        _pass_on(emptied, hand_on)
    if not emptied:
        return
    freed = records([
        member.transaction_entry_id for match in emptied for member in match.members
        if member.transaction_entry_id is not None
    ])
    kept = [AsShown.of(record) for record in freed if record.id in his]
    for match in emptied:
        db.session.delete(match)
    db.session.flush()
    _forget_what_lines_said(freed)
    for shown in kept:
        shown.write_as_his()
    end_the_banks_day(record for record in freed if record.id not in his)
    db.session.flush()


def _forget_what_lines_said(matched: Collection[TransactionEntry]) -> None:
    """Have each of these records, and its transfer, read again what its bank line says.

    A record in memory keeps the day and amount its line gave it when it was loaded
    (:mod:`app.models._line_word`), and joining or freeing a line changes both.

    Args:
        matched: The records a match just made or undone names.
    """
    for record in matched:
        db.session.expire(record, TransactionEntry.READS_OFF_ITS_LINE)
        transfer = transfer_of(record)
        if transfer is not None:
            db.session.expire(transfer, Transfer.READS_OFF_ITS_LINE)


def _pass_on(emptied: list[StatementMatch], hand_on: Mapping[int, int]) -> None:
    """Give each record of what a match made to the match that takes it over.

    Before its own match goes, since a match's records go with it.  It joins the other
    match's list first, which sets both columns of its key, and only then leaves this
    one's: left first it is an orphan when joining loads the other list, and that load's
    autoflush deletes it (measured 2026-12-21).

    Args:
        emptied: The matches about to go, their records loaded.
        hand_on: As :func:`release` takes it.
    """
    for match in emptied:
        for record in [one for one in match.creations if one.id in hand_on]:
            # Named, so that it is held while the record joins it: the session's own hold on
            # a match nothing has changed is weak, and the loading of its list can lose it.
            taking_over = db.session.get_one(StatementMatch, hand_on[record.id])
            taking_over.creations.append(record)
            match.creations.remove(record)
    db.session.flush()
