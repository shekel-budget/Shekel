"""One day of the bank comparison, opened: every line and every row behind it.

The DRILL-DOWN half of :mod:`app.services.bank_agreement`, split from the
agreement fold by plan step ``balance:X-bk-2`` (step#1192, task#2363)
because the module stood at 988 lines and that step adds to the fold.  The two
halves share no code: the fold prices every drawn day from the cash walk and
the imported runs, and this lists what makes up ONE day -- the bank's lines
posted on it and the app's settled movements on it, each with its match state
-- for the agreement page's day view and for
:func:`~app.services.outstanding_difference.disagreement_list`.  On a card the
rows include its unmarked rows counted from their date (ruling#2926) and the
cash back it redeems by itself (task#6167), since the day's ``recorded`` holds
them, and its lines waiting to post, each
marked (ruling#5371), since the day's ``waiting`` holds those.  Callers reach
both through the package, never this module (``shekel-private-module-import``).

Services-boundary discipline: no Flask import, no clock read -- the reader's
NOW arrives on the :class:`~app.services.balance_at.BalanceContext`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatchMember
from app.models.transaction_entry import TransactionEntry
from app.services import balance_at
from app.services.statement_match import matched_subjects

#: What a row the owner gave no name reads as in the drill-down.
_UNNAMED = "(unnamed)"


@dataclass(frozen=True)
class DayLine:
    """One bank line on a day, as the drill-down shows it.

    Attributes:
        line_id: The ``budget.bank_statement_lines`` row.  Two same-day lines
            of one amount are told apart by nothing else here.  No screen
            reads it: the tests alone do, since the one-time reconcile that
            did is deleted (step#6573).
        amount: The signed figure the bank posted.
        description: The bank's own prose.
        merchant: The merchant the adapter read, or ``None``.
        matched: Whether a statement match already claims this line.
    """

    line_id: int
    amount: Decimal
    description: str
    merchant: "str | None"
    matched: bool


@dataclass(frozen=True)
class DayRow:
    """One of the app's own movements on a day: settled, a card's row on its date, or waiting.

    Attributes:
        entry_id: The MOVEMENT (``budget.transaction_entries``) the books
            counted, a card's purchase in flight among them.  No screen reads
            it either, for the reason :attr:`DayLine.line_id` gives
            (step#6573).  ``None`` for a card's unmarked row counted from its date
            (ruling#2926), which no movement records yet: the day's ``recorded``
            counts it from the plan.  ``None`` too for a redemption the card made
            by itself, worked out until its statement's line records it.
        amount: The signed cash the row moved -- the same figure the fold
            counted, so the rows shown here neither :attr:`waiting` nor
            :attr:`taken_later_on` sum to the day's ``recorded``.
        description: What the row is called.
        matched: Whether a statement match already claims it.
        waiting: Whether it is a card's line waiting to post (ruling#5371): a
            purchase or refund the bank has not been seen to take, or a row
            Credit put on the card and not ticked.  Listed, because it moved
            the books' balance that day, and marked, because no line of the
            bank's can explain it yet.
        taken_later_on: The later day the bank posted it, on the day a typed balance
            already held it (step#6768): $200.00 off the $800.00 typed for Jan 17 and
            posted Jan 18, listed on Jan 17.  In the day's ``early``, not its
            ``recorded``.  ``None`` for every other row.
        counted_since: On the day the bank posted such a row, the earlier day the books
            have counted it from; ``None`` for every other.
    """

    entry_id: "int | None"
    amount: Decimal
    description: str
    matched: bool
    waiting: bool
    taken_later_on: "date | None"
    counted_since: "date | None"


@dataclass(frozen=True)
class DayDetail:
    """What makes up one day's difference, on both sides.

    Attributes:
        day: The day explained.
        lines: The bank's lines posted that day.
        rows: The app's own movements that day (:class:`DayRow`).

    **Every line and every row is listed, not only the unmatched ones**, and
    that is the correction of the obvious shortcut.  A row matched to a line
    the bank posted on a DIFFERENT day contributes to both days' residues
    while being unmatched on neither, so a list filtered to "unexplained"
    would omit exactly the timing case a reader is trying to understand.  The
    match flag is shown per item instead, which says the same thing without
    dropping anything.
    """

    day: date
    lines: "list[DayLine]"
    rows: "list[DayRow]"


def day_detail(
    account: Account, ctx: balance_at.BalanceContext, day: date,
) -> DayDetail:
    """Return what makes up one day's difference, on both sides.

    Args:
        account: The account to explain.  Must be session-attached; the caller
            owns the ownership check.
        ctx: The read pass's
            :class:`~app.services.balance_at.BalanceContext`.
        day: The civil day to explain.

    Returns:
        The :class:`DayDetail`.  A day with nothing on either side gets empty
        lists rather than ``None``: "the bank showed nothing and so did you" is
        an answer, and one a reader following a link has asked for.

    Raises:
        BaselineMissingError: When *ctx* carries no scenario.

    **The app's rows come from the same walk the day's ``recorded`` total was
    taken from**, so the items shown sum to the figure they explain.  Listing
    the account's transactions by ``settled_on`` instead would be a second
    statement of which rows count as settled cash and on what day -- the shape
    this codebase has repeatedly paid for.
    """
    return DayDetail(
        day=day,
        lines=[
            DayLine(
                line_id=line.id,
                amount=line.amount,
                description=line.description,
                merchant=line.merchant_name,
                matched=matched,
            )
            for line, matched in _lines_on(account.id, day)
        ],
        rows=_rows_on(account, ctx, day),
    )


def _lines_on(
    account_id: int, day: date,
) -> "list[tuple[BankStatementLine, bool]]":
    """Return the bank's lines posted on one day, each with its match state.

    Args:
        account_id: The account whose lines to read.
        day: The posted day.

    Returns:
        ``[(line, matched), ...]`` ordered by recording order (``id``).

    **NOT the bank's own within-day order, and nothing recorded preserves it.**
    An earlier docstring claimed it did.  ``sequence_in_group`` is keyed per
    ``(account, posted_on, amount)`` for line IDENTITY, not statement position,
    and ``id`` is the order lines were first recorded across imports -- so a
    re-import inserting a line the bank had placed ahead of a recorded one puts
    it last here.  Recording order is a defensible, stable choice; the claim
    was the defect.  Found by adversarial review 2026-08-24.
    """
    claimed = {
        row[0]
        for row in db.session.query(
            StatementMatchMember.bank_statement_line_id,
        ).filter(
            StatementMatchMember.account_id == account_id,
            StatementMatchMember.bank_statement_line_id.isnot(None),
        )
    }
    lines = (
        db.session.query(BankStatementLine)
        .filter(
            BankStatementLine.account_id == account_id,
            BankStatementLine.posted_on == day,
        )
        .order_by(BankStatementLine.id)
        .all()
    )
    return [(line, line.id in claimed) for line in lines]


def _rows_on(
    account: Account, ctx: balance_at.BalanceContext, day: date,
) -> "list[DayRow]":
    """Return the app's own movements on one day, with match state.

    Args:
        account: The account whose books to read.
        ctx: The read pass's context.
        day: The day.

    Returns:
        The :class:`DayRow` values, largest movement first, so the item that
        explains most of a day's difference reads first.

    **Sourced from the books' one classification of their lines**
    (:func:`~app.services.balance_at.books_lines_on`), the one a day's
    ``recorded``, ``waiting`` and ``early`` are split by, so the rows sum to those
    figures and each says which it is in (ruling#5371, step#6768).  Every line that is a
    movement is named by it (:attr:`app.services.money_moved.Side.id`; the
    fold reads movements and no row, ruling **R-BAL80**), and every app-side
    match member names a movement (rulings **R-CC43**, **R-CC45**), so the
    match state is the line's own movement, asked of the
    ONE claims producer (:func:`~app.services.statement_match
    .matched_subjects`, its ``entries``) rather than a second query over the
    members that could drift from the review screen's.

    **A card's unmarked row counted from this day is listed too**, since the day's
    ``recorded`` holds it (ruling#2926).  It names no movement and reads
    unmatched: accepting a match settles a row and dates a movement, so nothing
    in the plan is ever claimed.  So is a redemption the card made by itself that no
    record shows (task#6167), under its name.  A line moving ``$0.00`` is not listed: an
    envelope whose whole amount is already booked by its posted purchases carries
    a ``0.00`` parent leg, and listing it under "no bank line is tied to this row"
    invites the owner to chase something that cannot be matched and moved no
    money -- three of them on the developer's real 2026-07-02, found by
    adversarial review 2026-08-24.
    """
    lines = balance_at.books_lines_on(account, ctx, day)
    movement_ids = {
        line.movement_id for line in lines if line.movement_id is not None
    }
    names = _movement_names(movement_ids)
    claimed = matched_subjects(account.id).entries if movement_ids else set()
    rows = [
        DayRow(
            entry_id=line.movement_id,
            amount=line.amount,
            description=_name_of(line, names),
            matched=line.movement_id in claimed,
            waiting=line.waiting,
            taken_later_on=line.taken_later_on,
            counted_since=line.counted_since,
        )
        for line in lines
    ]
    return sorted(rows, key=lambda row: abs(row.amount), reverse=True)


def _name_of(line: "balance_at.BooksLine", names: "dict[int, str]") -> str:
    """Return what the drill-down calls one line.

    Args:
        line: The line.
        names: Each movement's own description (:func:`_movement_names`).

    Returns:
        The line's own name where the books carry one (a card's item on its
        date), else its movement's description, else :data:`_UNNAMED`: a
        transfer's side, which has no name of its own and no movement.
    """
    if line.name is not None:
        return line.name
    if line.movement_id is None:
        return _UNNAMED
    return names[line.movement_id]


def _movement_names(movement_ids: "set[int]") -> "dict[int, str]":
    """Return each movement's own description.

    Args:
        movement_ids: ``budget.transaction_entries`` ids.

    Returns:
        ``{entry_id: description}``, in one query -- none when nothing is on the
        day.
    """
    if not movement_ids:
        return {}
    return dict(
        db.session.query(TransactionEntry.id, TransactionEntry.description)
        .filter(TransactionEntry.id.in_(movement_ids))
    )
