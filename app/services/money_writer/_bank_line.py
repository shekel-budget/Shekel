"""A record and the bank line that shows it: joining them, and letting them go.

**One function joins and one frees** (step#6235's Decision), and undoing the match is the one
act that frees: no other changes or removes a record while a line is matched to it
(:mod:`._matched`).  **A match goes whole**, so it is matches that are let go and never
records: taking one item out of a line it shares would leave the others explaining more than
they moved (**ruling#563**), and nothing here can be asked to.  The database holds both to the
same end: a match naming no record is unrepresentable (ruling **R-CC54**).

**What a match brought into existence is recorded with it**, because undoing the match takes the
thing back, unless a person has changed it since (:mod:`._by_hand`).
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.financial_event import EventShare, EventSide
from app.models.statement_match import StatementMatch, StatementMatchCreation
from app.services.money_moved import only_a_line_says_so

from ._balance_link import keep_a_day
from ._line_goes import AsShown, say_how_much
from ._records import records, share_on


@dataclass(frozen=True)
class Made:
    """One thing a match brought into existence, which undoing the match takes back.

    Exactly one of the three, as ``ck_statement_match_creations_one_subject`` holds.

    Attributes:
        side_id: A purchase recorded from the bank line, or a payment it added to a bill
            already Paid.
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
    """These records are this bank line: what one match says.

    Attributes:
        account_id: The account whose bank line it is.
        owner_id: Its owner.
        line_id: The bank line.
        side_ids: The records (``money_moved.Side.id``).
        filed_at_import: Whether an import did this with no press, rather than a person
            (ruling **R-GT**).  No default, so no door claims consent by leaving it out.
        made: What was brought into existence for this match.
    """

    account_id: int
    owner_id: int
    line_id: int
    side_ids: tuple[int, ...]
    filed_at_import: bool
    made: tuple[Made, ...] = ()


def attach(joined: Joined, *, rest_side_id: int) -> int:
    """Record that these records are this bank line.

    **Where only the line says how much the record taking the rest moved, no amount is kept for
    it** (step#7254's Decision): it is read from the line, so a purchase made from a line and a
    bill a line paid hold none of their own.  One that shares the line beside it keeps or is
    given its own, since the rest is worked out from that.

    Flushes; does not commit.

    Args:
        joined: What the match says.
        rest_side_id: Which of its records takes what the others leave of the line: the only
            one, the one the caller landed the difference on, or, where the records already
            come to what the line does, any of them.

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
    sides = records(joined.side_ids)
    (rest_side,) = [side for side in sides if side.id == rest_side_id]
    rest = share_on(rest_side)
    match = StatementMatch(
        account_id=joined.account_id, user_id=joined.owner_id,
        filed_at_import=joined.filed_at_import, bank_line_id=joined.line_id,
        rest_share_id=rest.id, rest_event_id=rest.event_id,
    )
    db.session.add(match)
    # Each side below names the match by its id.
    db.session.flush()
    for side in sides:
        share = share_on(side)
        if share is not rest and share.amount is None:
            share.amount, share.amount_from_match_id = share.moved, None
        side.match_id = match.id
        side.event.bump_for_its_rows()
    if rest.amount is not None and only_a_line_says_so(rest_side) and _takes_every_rest(rest_side):
        rest.amount, rest.amount_from_match_id = None, match.id
    db.session.add_all([
        StatementMatchCreation(
            match_id=match.id, account_id=joined.account_id, user_id=joined.owner_id,
            event_id=None if made.side_id is None else records([made.side_id])[0].event_id,
            transaction_id=made.transaction_id,
            transfer_id=made.transfer_id,
        )
        for made in joined.made
    ])
    db.session.flush()
    _forget_what_lines_said(sides)
    return match.id


def _takes_every_rest(side: EventSide) -> bool:
    """Return whether every line matched to *side*'s event gives its rest to the event's share.

    Not a transfer's whose other line is shared and gives its rest to another item: that one is
    worked out from the amount the transfer keeps.

    Args:
        side: A side just matched to a line that gives it the rest.
    """
    share = share_on(side)
    others = [
        one.match_id for one in side.event.sides
        if one is not side and one.match_id is not None
    ]
    return all(
        db.session.get_one(StatementMatch, match_id).rest_share_id == share.id
        for match_id in others
    )


def release(
    match_ids: Collection[int], *, hand_on: Mapping[int, int], his: Collection[int],
) -> None:
    """Let these matches go: each ends, and its line is free.

    What that takes back is asked and said first, by the undo
    (:mod:`app.services.statement_match`), which then takes it back through the door of each.
    Until it does, what only its line said happened keeps the day the line gave, so that door
    reads a record like any other.

    Flushes before it returns, because a record is not removed or moved while a match names it.

    Args:
        match_ids: The matches, already proven the caller's.
        hand_on: ``{a record of what a match made: the match that takes it over}``, for a
            thing another match still shows: a transfer by its other side (ruling#5259), an
            envelope by another purchase in it (step#7253).
        his: Those of the records a match made that the owner has made his own, which stay
            and are written as his (:mod:`._line_goes`).
    """
    ending = db.session.scalars(
        select(StatementMatch).where(StatementMatch.id.in_(match_ids)).options(
            selectinload(StatementMatch.sides), selectinload(StatementMatch.creations),
        )
    ).all()
    if hand_on:
        _pass_on(ending, hand_on)
    freed = [side for match in ending for side in match.sides]
    kept = [AsShown.of(side) for side in freed if side.id in his]
    others = [
        (side, side.line_day if only_a_line_says_so(side) else None)
        for side in freed if side.id not in his
    ]
    for side in freed:
        say_how_much(side, match_ids)
        side.event.bump_for_its_rows()
    for side in freed:
        side.match_id = None
    # The sides let go before the matches do: nothing orders the two in one flush.
    db.session.flush()
    for match in ending:
        db.session.delete(match)
    db.session.flush()
    _forget_what_lines_said(freed)
    for shown in kept:
        shown.write_as_his()
    for side, line_day in others:
        keep_a_day(side, line_day)
    db.session.flush()


def _forget_what_lines_said(matched: Collection[EventSide]) -> None:
    """Have each of these records read again what its bank line says.

    A record in memory keeps the days and the amount its line gave it when it was loaded
    (:mod:`app.models._line_word`), and joining or freeing a line changes them.

    Args:
        matched: The records a match just made or undone names.
    """
    for side in matched:
        db.session.expire(side, EventSide.READS_OFF_ITS_LINE)
        db.session.expire(share_on(side), EventShare.READS_OFF_ITS_LINE)


def _pass_on(ending: Sequence[StatementMatch], hand_on: Mapping[int, int]) -> None:
    """Give each record of what a match made to the match that takes it over.

    Before its own match goes, since a match's records go with it.  It joins the other
    match's list first, which sets both columns of its key, and only then leaves this
    one's: left first it is an orphan when joining loads the other list, and that load's
    autoflush deletes it (measured 2026-12-21).

    Args:
        ending: The matches about to go, their records loaded.
        hand_on: As :func:`release` takes it.
    """
    for match in ending:
        for record in [one for one in match.creations if one.id in hand_on]:
            # Named, so that it is held while the record joins it: the session's own hold on
            # a match nothing has changed is weak, and the loading of its list can lose it.
            taking_over = db.session.get_one(StatementMatch, hand_on[record.id])
            taking_over.creations.append(record)
            match.creations.remove(record)
    db.session.flush()
