"""The bank lines that have an answer, as the Reconcile page's Done lists them.

step#7759.  One list, newest answer first, whatever the answer was: a match, a purchase or a
transfer the answer made, or a line put aside.  Each says what the bank called it and where it
went, and each has an Undo.  Those are two kinds of record, a match and a skip, so each is read
once and the two are put in one order here.

**The page lists what was answered since the last import** (:class:`Listed`), which is what he
may still want to take back, and the rest on asking.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.enums import CardItemKindEnum
from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.statement_line_skip import StatementLineSkip
from app.models.statement_match import StatementMatch
from app.services import transfer_legs
from app.services.card_item import held_item

from ._acts import acts_where, shares_named
from ._last_import import newest_import_at
from ._offers import as_bank_line
from ._words import named, text_of

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection, Sequence
    from datetime import datetime

    from app.models.transaction_template import TransactionTemplate
    from app.services.money_moved import Share

    from ._offers import BankLine

#: Where money coming in went, when it was recorded under no category.
_MONEY_IN = "money in"


class Unpressed(enum.StrEnum):
    """Why an import recorded a line with no press of his, in the words the line says it in."""

    #: It was an item of his already (step#7760, ruling#7756).
    MATCHED = "matched at import"
    #: The rule is his to change.
    BY_A_RULE = "by your rule"
    #: A card's cash back, which every import adds and no rule can be about (ruling#5726), and a
    #: charge that was exactly the rest of a bill already paid (step#8039, ruling#8048).
    ADDED = "added at import"


class Listed(enum.Enum):
    """Which of an account's answered lines a page lists."""

    SINCE_THE_IMPORT = "since_the_import"
    EVERYTHING = "everything"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class DoneLine:
    """One bank line that has an answer.

    Attributes:
        line: The bank line.
        act_id: The record its Undo names: the match's, or the skip's where :attr:`is_skip`.
        where: What the line is in his records: the envelope of a purchase, the name of a bill
            or a transfer, or the category of money that came in.  ``None`` for one he put
            aside.
        unpressed: Why an import recorded it with no press of his, or ``None`` for one he
            answered.
        answered_at: When it was answered.
    """

    line: "BankLine"
    act_id: int
    where: "str | None"
    unpressed: "Unpressed | None"
    answered_at: "datetime"

    @property
    def matched_itself(self) -> bool:
        """Return whether an import matched the line to an item of his, with no press."""
        return self.unpressed is Unpressed.MATCHED

    @property
    def is_skip(self) -> bool:
        """Return whether the answer was that nothing of his is this line."""
        return self.where is None


@dataclass(frozen=True)
class DoneList:
    """The answered lines one page lists.

    Attributes:
        lines: The lines, newest answer first.
        listed: Which of the account's answered lines these are.
        left_out_count: How many more he has answered on this account.
    """

    lines: "tuple[DoneLine, ...]"
    listed: Listed
    left_out_count: int

    @property
    def themselves_count(self) -> int:
        """Return how many of the lines an import matched by itself."""
        return sum(one.matched_itself for one in self.lines)

    @property
    def is_the_skipped(self) -> bool:
        """Return whether only the lines he put aside are listed."""
        return self.listed is Listed.SKIPPED

    @property
    def is_everything(self) -> bool:
        """Return whether every answered line is listed because the page was asked for them."""
        return self.listed is Listed.EVERYTHING


def done_lines(
    owner_id: int, account_id: int, listed: Listed = Listed.SINCE_THE_IMPORT,
) -> DoneList:
    """Return what was answered on one account: since its last import, ever, or put aside.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account.
        listed: Which answers to list.

    Returns:
        The :class:`DoneList`.  An account with no import lists everything.
    """
    since = (
        newest_import_at(account_id) if listed is Listed.SINCE_THE_IMPORT else None
    )
    matched = () if listed is Listed.SKIPPED else _matched(
        owner_id, account_id,
        *(() if since is None else (StatementMatch.created_at >= since,)),
    )
    lines = _newest_first(matched + _put_aside(
        owner_id, account_id,
        *(() if since is None else (StatementLineSkip.created_at >= since,)),
    ))
    held = sum(
        db.session.query(db.func.count(record.id)).filter(
            record.account_id == account_id, record.user_id == owner_id,
        ).scalar()
        for record in (StatementMatch, StatementLineSkip)
    )
    return DoneList(lines=lines, listed=listed, left_out_count=held - len(lines))


def done_on(
    owner_id: int, account_id: int, line_ids: "Collection[int]",
) -> "tuple[DoneLine, ...]":
    """Return which of these bank lines have an answer now, and what it is.

    Args:
        owner_id: The user the route proved owns the account.
        account_id: The account.
        line_ids: The bank lines.

    Returns:
        A :class:`DoneLine` for each that has one, newest answer first.
    """
    return _newest_first(
        _matched(owner_id, account_id, StatementMatch.bank_line_id.in_(line_ids))
        + _put_aside(
            owner_id, account_id, StatementLineSkip.bank_statement_line_id.in_(line_ids),
        )
    )


def _newest_first(lines: "tuple[DoneLine, ...]") -> "tuple[DoneLine, ...]":
    """Return *lines* with the newest answer first, those of one instant by their records."""
    return tuple(sorted(
        lines, key=lambda one: (one.answered_at, one.act_id), reverse=True,
    ))


def _matched(owner_id: int, account_id: int, *narrowed) -> "tuple[DoneLine, ...]":
    """Return one account's matched lines, in no order.

    Args:
        owner_id: The owner.
        account_id: The account.
        *narrowed: The clauses that narrow its matches; none for every one.
    """
    acts = acts_where(owner_id, account_id, *narrowed)
    shares = shares_named(acts)
    cash_back = held_item(account_id, CardItemKindEnum.CASH_BACK)
    return tuple(
        DoneLine(
            line=as_bank_line(act.line), act_id=act.id, where=_where(act, shares[act.id]),
            unpressed=_unpressed(act, shares[act.id], cash_back), answered_at=act.created_at,
        )
        for act in acts
    )


def _put_aside(owner_id: int, account_id: int, *narrowed) -> "tuple[DoneLine, ...]":
    """Return the lines one account's owner skipped, in no order.

    Args:
        owner_id: The owner.
        account_id: The account.
        *narrowed: The clauses that narrow its skips; none for every one.
    """
    skips = (
        db.session.query(StatementLineSkip.id, StatementLineSkip.created_at, BankStatementLine)
        .join(BankStatementLine, db.and_(
            BankStatementLine.id == StatementLineSkip.bank_statement_line_id,
            BankStatementLine.account_id == StatementLineSkip.account_id,
        ))
        .filter(
            StatementLineSkip.account_id == account_id,
            StatementLineSkip.user_id == owner_id, *narrowed,
        )
    )
    return tuple(
        DoneLine(
            line=as_bank_line(line), act_id=skip_id, where=None, unpressed=None,
            answered_at=answered_at,
        )
        for skip_id, answered_at, line in skips
    )


def _unpressed(
    act: StatementMatch, shares: "Sequence[Share]", cash_back: "TransactionTemplate | None",
) -> "Unpressed | None":
    """Return why an import recorded one matched line with no press of his.

    Args:
        act: The match.
        shares: What it names (:func:`~._acts.shares_named`).
        cash_back: The Cash back item of the card the statement is for, or ``None`` where the
            account holds none.

    Returns:
        Why, or ``None`` for a match he pressed.
    """
    if not act.filed_at_import:
        return None
    if not _recorded_what_it_names(act, shares):
        return Unpressed.MATCHED
    needs_no_rule = any(
        cash_back is not None and share.plan.template_id == cash_back.id
        if share.is_purchase else transfer_legs.cell_key(share.plan) not in _rows_made(act)
        for share in shares
    )
    return Unpressed.ADDED if needs_no_rule else Unpressed.BY_A_RULE


def _recorded_what_it_names(act: StatementMatch, shares: "Sequence[Share]") -> bool:
    """Return whether an act recorded the purchase or deposit it names, or found it there.

    **Not whether the act created anything.**  What an act made passes to another when its own
    is undone: a transfer to the act on its other account (ruling#5259), and an envelope to one
    with a purchase in it (step#7253).  An import's match can be that other act.

    Args:
        act: The match, loaded whole.
        shares: What it names (:func:`~._acts.shares_named`).
    """
    made = _rows_made(act)
    return any(creation.event_id is not None for creation in act.creations) or any(
        not share.is_purchase and transfer_legs.cell_key(share.plan) in made
        for share in shares
    )


def _rows_made(act: StatementMatch) -> "set[int | None]":
    """Return the ids of the deposits, bills and envelopes one act holds as made by it."""
    return {
        creation.transaction_id for creation in act.creations if creation.transfer_id is None
    }


def _where(act: StatementMatch, shares: "Sequence[Share]") -> str:
    """Return what one matched line is in his records.

    Args:
        act: The match, loaded whole.
        shares: What it names (:func:`~._acts.shares_named`).

    Returns:
        The name of each envelope, bill or transfer it names, once each.  Money that came in
        and that this act recorded is named for the bank's own words for it, which the line
        says already, so its category is given instead.
    """
    made = _rows_made(act)
    names = []
    for share in shares:
        if share.is_purchase or transfer_legs.cell_key(share.plan) not in made:
            name = share.plan.name
        elif share.plan.category is None:
            name = _MONEY_IN
        else:
            name = share.plan.category.display_name
        if name not in names:
            names.append(name)
    return text_of(named(tuple(names)))
