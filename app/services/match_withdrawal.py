"""What would come free: the bank lines a removal or a move would leave unexplained.

**A match ASSERTS an identity** -- *these bank lines and these records are one movement*
(:mod:`app.models.statement_match`) -- so taking the record away makes it false.  This
module answers what that comes to before it happens, for the screens that must say it and
for the writer that must check it (:mod:`app.services.money_writer`).  **It writes nothing**
since step#6235: the writer frees the lines, by the split below.

**A match goes whole, or the act is refused** (**ruling#563**).  It goes where the act takes
its every record (:func:`_loses_every_row`).  Where it names another too, the writer refuses
(``money_writer.release``) and says to undo the match first: the bank's line would be left
explained by less than it is, and un-matching the others with it would move their amounts and
days on a press that named none of them.

**Which acts free a line:** a purchase, a row or a transfer deleted (ruling **R-CC75**); a
payment undone, or corrected to ``$0.00`` (step#6229, finding **CC-358**); and a payment
moved to another account (ruling **R-CC46**), since a match asserts that THIS account's bank
line is the movement.  Each does where the record is its line's one record; the amount or
the day of a matched one is not changed at all while the match stands (step#7250).  Nothing
that marks an item
Paid frees one: an unpaid item holds no payment.  And no statement can empty a match behind
this module's back: a row holding money that moved is history the bulk doors keep, and
neither key between a match and a record cascades (rulings **R-CC54**,
**R-CC63**..**R-CC65**).

**What these acts do NOT do is remove the rows the match CREATED**, and the asymmetry with
the match page's Undo is deliberate.  Undo withdraws the match and takes back what it made;
here the owner asked to delete ONE thing.  What survives is COUNTED
(:attr:`MatchWithdrawal.kept_rows`), over what the owner still has: a subject leaving in the
same press is not one, and reporting it as kept is the *"Nothing moved."* shape this arc has
shipped once already (finding **N-336**).

**What a page named is compared with this, once a save** (:class:`~app.services.match_press.Press`,
rulings **R-CC81**, **R-CC127** and **R-CC135**): *"Every button that can undo a match checks
once per save: undoing one the page did not name stops it at once, and before saving, what
it undid must equal what the page named for what you ticked, or nothing saves and the page
redraws"*.  One derivation answers both, so what a dialog promises and what the press does
cannot differ.

**It is handed records by their ids** (step#6233), which is what a match names them by, so
it asks nothing of the table they are stored in: what each was for, which only the event
says, is the reader's answer.  Of ``app.services`` it imports only
:mod:`app.services.money_moved`, and it never imports the records' own model.

Services-boundary discipline (``CLAUDE.md`` Architecture): ids and plan rows in, frozen
dataclasses out, no Flask import, no write.
"""

from __future__ import annotations

from collections.abc import Collection, Hashable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatch, StatementMatchMember
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.money_moved import recorded_for


@dataclass(frozen=True)
class NamedLine:
    """One bank line a match names, in the facts a page says it by.

    Attributes:
        line_id: The line's primary key.
        posted_on: The day the bank posted it.
        amount: Its signed figure, as the bank states it -- negative for money
            leaving the account.
        description: What the bank called it.

    Carried as FACTS rather than as a count because the control that triggers
    the withdrawal is a destructive one, and *"1 bank line"* over a `$793.23`
    ACH payment is the *"Nothing moved."* sentence this arc has already shipped
    once (finding **N-336**).  A dialog that names the day and the figure lets
    the owner recognise the line without leaving the screen.
    """

    line_id: int
    posted_on: date
    amount: Decimal
    description: str


@dataclass(frozen=True)
class NamedMatch:
    """One accepted match of a record a page draws: its lines, and where it is undone.

    A matched record's amount and the day its money moved are the bank line's, and no save
    changes either until the match is undone (**ruling#563**, step#7250), so a page names the
    line beside what it locks and leads to the match (**ruling#7314**).

    Attributes:
        match_id: The match, which its own Undo names.
        account_id: The account whose statement its lines are on: for a transfer's match,
            the side it says something of.
        filed_at_import: Whether an import made it with no press, which is the tab of the
            Reconcile page that lists it.
        lines: The bank lines it names, by the day the bank posted them.
        others: How many items it names besides the ones asked about.  ``0`` where the
            match goes with them; one or more, and taking them out is refused.
    """

    match_id: int
    account_id: int
    filed_at_import: bool
    lines: "tuple[NamedLine, ...]"
    others: int


@dataclass(frozen=True)
class MatchWithdrawal:
    """What withdrawing a subject's matches would take back, or did.

    **ONE dataclass for the read and the write**, which is the shape
    :func:`~app.services.statement_match.planned_removals` already has one door
    over: the confirm dialog prints what the press will do, the press does
    exactly that, and two derivations would let the two disagree.

    Attributes:
        freed: The matches withdrawn, whose lines become unexplained again.
        kept_rows: How many rows those acts had CREATED that the owner still
            has after the press (the plans the press deletes are not
            among them, ruling **R-CC84**) -- reported rather than silent, because a row the owner
            did not ask for and was not told about is exactly what a receipt is
            for.  **A creation whose subject is in the going set is NOT counted
            here**, and a first build counted it: both 2026-08-25 reviews
            measured the dialog promising a `-$21.68` residual would stay while
            the press destroyed it, and a minted envelope reported as two rows
            kept while both it and its purchase went.  ``0`` for every act on
            the developer's database, which carry no creation records at all
            (the relation postdates them).
        standing: The matches that name another item too, for which the press
            is refused (:attr:`NamedMatch.others`): one bank line that paid two bills.
            They free no line, so no page posts one back for them and
            :class:`~app.services.match_press.Press` compares none.
    """

    freed: "tuple[NamedMatch, ...]"
    kept_rows: int
    standing: "tuple[NamedMatch, ...]"

    @property
    def matches(self) -> int:
        """Return how many accepted matches are withdrawn."""
        return len(self.freed)

    @property
    def lines(self) -> "tuple[NamedLine, ...]":
        """Return the bank lines that become unexplained again, a day's as imported."""
        return _in_order(line for match in self.freed for line in match.lines)

    @property
    def named(self) -> "tuple[NamedMatch, ...]":
        """Return every match the records are in, freed or left standing."""
        return self.freed + self.standing

    def on_account(self, account_id: int) -> "NamedMatch | None":
        """Return the match that says when the money moved on one account, or ``None``.

        For a transfer, whose two sides are each matched on their own account's statement
        or not at all.

        Args:
            account_id: The side's account.

        Returns:
            Its match: one at most, since a record is in one match and a side is one record.
        """
        return next(
            (match for match in self.named if match.account_id == account_id), None,
        )

    @property
    def frees_a_line(self) -> bool:
        """Return whether this withdrawal changes what the review screen shows.

        The one question a template asks, answered here rather than as a
        ``length`` test in a Jinja condition.
        """
        return bool(self.lines)

    @property
    def names_a_line(self) -> bool:
        """Return whether any bank line is matched here, freed or left standing."""
        return bool(self.named)

    @property
    def line_ids(self) -> "frozenset[int]":
        """Return the ids of the lines this frees -- what a caption naming them posts back.

        The one spelling the page's posted field and the press's comparison
        (:class:`Press`) share, so what a caption sends and what the save is
        graded against cannot be two readings of one withdrawal (plan step
        ``credit_card:CC-5-4a-5``, ruling **R-CC127**).
        """
        return frozenset(line.line_id for line in self.lines)


def _in_order(lines: "Iterable[NamedLine]") -> "tuple[NamedLine, ...]":
    """Return *lines* by the day the bank posted them, a day's in the order imported."""
    return tuple(sorted(lines, key=lambda line: (line.posted_on, line.line_id)))


def _partition(
    acts: "list[StatementMatch]", entry_ids: "set[int]",
) -> "tuple[list[StatementMatch], list[StatementMatch]]":
    """Split *acts* into those these movements EMPTY and those that survive.

    An act is emptied when every app-side member it holds is in the going set
    (:func:`_loses_every_row`); one that keeps a row is what the writer
    refuses the press for.  ONE spelling of the split
    for the reads (:func:`pending_for_removal`, :func:`pending_for_each`) and
    the writer (:func:`matches_split`), so what a dialog promises and what
    the press frees are one derivation.

    Args:
        acts: The acts naming any of the movements, ``members`` loaded, or a
            superset of them: one removal of the many
            :func:`pending_for_each` reads together.
        entry_ids: The movements leaving their matches.

    Returns:
        ``(emptied, surviving)``, each in *acts*' order.  An act naming none
        of the movements is in neither.
    """
    touched = [
        act for act in acts
        if any(member.transaction_entry_id in entry_ids for member in act.members)
    ]
    emptied = [act for act in touched if _loses_every_row(act, entry_ids)]
    surviving = [act for act in touched if not _loses_every_row(act, entry_ids)]
    return emptied, surviving


def matches_split(
    side_ids: "set[int]",
) -> "tuple[list[StatementMatch], list[StatementMatch]]":
    """Return the matches these records leave with nothing, and those that keep another.

    What the writer frees lines by, and refuses by (``money_writer.release``), and what
    every read here says first.

    Args:
        side_ids: The records leaving their matches (``money_moved.Side.id``).

    Returns:
        ``(emptied, surviving)``, each with ``members`` and ``creations`` loaded.
    """
    return _partition(_acts_naming(side_ids), side_ids)


def _acts_naming(entry_ids: "set[int]") -> "list[StatementMatch]":
    """Return every act naming any of these movements, loaded WHOLE.

    Two statements.  The first finds every act naming any of the going
    movements; the second loads those acts with both relations, which is what
    both the emptied acts (withdrawn whole) and the surviving ones (what else
    each names) are read off.

    **A member names a MOVEMENT, so the going MOVEMENTS are the whole
    question** (plan step ``credit_card:CC-5-4a-2``, ruling **R-CC45**): a
    row leaving the table takes its purchases and its payment with it, and
    those are what an act names.  The going ROW ids still matter to
    :func:`_summarise`, whose creations may name a row.

    **Scoped by the SUBJECTS, and by nothing else** (plan step
    ``credit_card:CC-5-4a-1``).  A member is held to its movement's account
    by a composite key (``fk_statement_match_members_entry_account``) and to
    its act's by another, so an act naming one of these ids is on that
    movement's account and its owner's by construction;
    a second clause on ONE account -- this took the going rows' account
    through ``CC-5-3`` -- is then either redundant or wrong, and since the
    tender (``CC-5-3``) it is wrong: a bill's payment can sit on ANOTHER
    account than the bill (a checking bill paid from the card), and the act
    that names that payment (ruling **R-CC43**) is on the CARD's account.
    Deleting the bill takes the payment with it, and an act lookup scoped to
    checking would have left that act standing while its member cascaded
    away -- an act naming a line and no movement, and the freed card line
    undisclosed by the dialog.  (Since plan step ``credit_card:CC-5-4a-4``
    the member key refuses rather than cascades, so a wrong scope here would
    fail loud at the flush instead.)

    Args:
        entry_ids: Entry ids about to leave -- a purchase's, or a row's
            payment record, which goes with its row.

    Returns:
        Every act naming one of them, each with ``members`` and ``creations``
        loaded.  Empty for an ordinary delete, which is nearly every delete.
    """
    if not entry_ids:
        return []
    match_ids = {
        row[0]
        for row in db.session.query(StatementMatchMember.match_id)
        .filter(StatementMatchMember.transaction_entry_id.in_(entry_ids))
        .all()
    }
    if not match_ids:
        return []
    return (
        db.session.query(StatementMatch)
        .filter(StatementMatch.id.in_(match_ids))
        .options(
            selectinload(StatementMatch.members),
            selectinload(StatementMatch.creations),
        )
        .all()
    )


def _loses_every_row(act: StatementMatch, entry_ids: "set[int]") -> bool:
    """Return whether *act* would name no app row once these movements go.

    Args:
        act: The act, with ``members`` loaded.
        entry_ids: Movement ids about to leave the table.

    Returns:
        ``True`` when every app-side member is in the going set.  Every act
        reaching here names at least one of them (:func:`_acts_naming`), and
        since plan step ``credit_card:CC-5-4a-4`` no act can name no movement
        at all (ruling **R-CC54**), so the empty case this once answered
        ``True`` for has no subject.
    """
    return all(
        member.transaction_entry_id in entry_ids
        for member in act.members
        if member.bank_statement_line_id is None
    )


def _line_ids_of(acts: "list[StatementMatch]") -> "set[int]":
    """Return the ids of the bank lines *acts* name.

    Args:
        acts: The acts, with ``members`` loaded.

    Returns:
        Every line id a member of one of them names.
    """
    return {
        member.bank_statement_line_id
        for act in acts
        for member in act.members
        if member.bank_statement_line_id is not None
    }


def _named_lines(acts: "list[StatementMatch]") -> "dict[int, NamedLine]":
    """Return the bank lines *acts* name, as facts, keyed by id -- ONE query.

    Read once for however many withdrawals *acts* make up between them
    (:func:`pending_for_each`), and for the one a press makes.  No query
    at all when no act names a line.

    Args:
        acts: The acts, with ``members`` loaded.

    Returns:
        ``{line id: NamedLine}``.
    """
    line_ids = _line_ids_of(acts)
    if not line_ids:
        return {}
    return {
        line.id: NamedLine(
            line_id=line.id,
            posted_on=line.posted_on,
            amount=line.amount,
            description=line.description,
        )
        for line in db.session.query(BankStatementLine)
        .filter(BankStatementLine.id.in_(line_ids))
        .all()
    }


def _named_match(
    act: "StatementMatch", entry_ids: "set[int]", lines: "dict[int, NamedLine]",
) -> NamedMatch:
    """Return *act* as a page names it.

    Args:
        act: The match, with ``members`` loaded.
        entry_ids: The records asked about, which are not among its others.
        lines: :func:`_named_lines` over *act* or over a superset of it.

    Returns:
        Its :class:`NamedMatch`.
    """
    return NamedMatch(
        match_id=act.id,
        account_id=act.account_id,
        filed_at_import=act.filed_at_import,
        lines=_in_order(lines[line_id] for line_id in _line_ids_of([act])),
        others=sum(
            1 for member in act.members
            if member.bank_statement_line_id is None
            and member.transaction_entry_id not in entry_ids
        ),
    )


def _summarise(
    split: "tuple[list[StatementMatch], list[StatementMatch]]",
    transaction_ids: "set[int]",
    entry_ids: "set[int]",
    lines: "dict[int, NamedLine]",
    transfer_ids: "set[int] | frozenset[int]" = frozenset(),
) -> MatchWithdrawal:
    """Return what a removal comes to for the acts it touches, WITHOUT making it.

    Args:
        split: :func:`_partition`'s ``(emptied, surviving)``: the acts to
            withdraw and the acts that name another record too, each with
            ``members`` and ``creations`` loaded.
        transaction_ids: Row ids the press takes from the owner -- deleted,
            or a recurring occurrence it empties and hides (ruling
            **R-CC84**) -- so a creation that names one is not reported as
            staying.
        entry_ids: Purchase ids about to leave the table, likewise.
        lines: :func:`_named_lines` over both halves of *split* or over a
            superset of them, so many withdrawals read their lines in one
            query.
        transfer_ids: Transfer ids the press deletes, likewise (task#5267):
            only a transfer's delete hands one over, and no page captions it.

    Returns:
        Their :class:`MatchWithdrawal`, the matches in the order they were made.
    """
    emptied, surviving = split
    return MatchWithdrawal(
        freed=tuple(
            _named_match(act, entry_ids, lines)
            for act in sorted(emptied, key=lambda act: act.id)
        ),
        standing=tuple(
            _named_match(act, entry_ids, lines)
            for act in sorted(surviving, key=lambda act: act.id)
        ),
        kept_rows=sum(
            1
            for act in emptied
            for creation in act.creations
            if creation.transaction_id not in transaction_ids
            and creation.transaction_entry_id not in entry_ids
            and creation.transfer_id not in transfer_ids
        ),
    )


def pending_for_removal(
    side_ids: "Iterable[int]", *,
    plans_leaving: "Collection[Transaction | Transfer]" = (),
) -> MatchWithdrawal:
    """Return what taking these records away in one press would free, WITHOUT freeing it.

    What the writer checks against the page before it writes (``money_writer``), and what
    the page said.

    Args:
        side_ids: The records leaving (``money_moved.Side.id``).
        plans_leaving: The bills or transfers the same press deletes, so a creation naming
            one is not reported as staying (ruling **R-CC84**).  Empty when only records go.

    Returns:
        Its :class:`MatchWithdrawal`.  All zeroes, for one query, when no match names one
        of them, which is nearly every removal.
    """
    going = set(side_ids)
    acts = _acts_naming(going)
    # Each plan table's ids apart: a row and a transfer may share one.
    return _summarise(
        _partition(acts, going),
        {plan.id for plan in plans_leaving if isinstance(plan, Transaction)},
        going, _named_lines(acts),
        {plan.id for plan in plans_leaving if isinstance(plan, Transfer)},
    )


def pending_for_rows(rows: "Collection[Transaction]") -> MatchWithdrawal:
    """Return what deleting *rows* would free, WITHOUT freeing it.

    The read half, for the confirm dialog on a delete control.  **A row's purchases leave
    the books with it, and so does its PAYMENT**: a delete takes everything recorded for
    the row, on either arm (ruling **R-CC75**), before the row itself goes.  Runs on a
    popover render: one member query always, and the act and line queries only where an act
    actually names one of these subjects.

    Args:
        rows: The transactions a screen is offering to delete -- the row the
            owner pressed AND everything that goes down with it, because a dialog that
            named fewer would understate the press.

    Returns:
        Its :class:`MatchWithdrawal`.  All zeroes when no act names one of
        their movements, which is every row on a book nobody has matched.
    """
    return pending_for_removal(
        (share.side.id for row in rows for share in recorded_for(row)),
        plans_leaving=rows,
    )


def pending_for_movements(side_ids: "Iterable[int]") -> MatchWithdrawal:
    """Return what taking these records out of their matches would withdraw, without doing it.

    **ONE read for every door that takes a single movement out** (plan step
    ``credit_card:CC-5-4a-3``): a purchase the owner deletes, a payment that
    is undone or corrected to ``$0.00``, and a payment re-pointed onto another
    account (ruling **R-CC46**) all leave the same acts, because an act names
    the MOVEMENT and none of the three keeps it named.  It was two functions until then --
    ``pending_for_purchase`` and ``pending_for_moved_movement``, the second
    returning the first -- which is one read with two names.  The screens
    that offer those acts read it: the bill popover's captions (ruling
    **R-CC56**) through ``status_seam.pending_payment_withdrawal``, and the
    transfer popover's, which takes BOTH legs' payments off at once -- the
    reason it takes a set.

    Like the delete dialog it names the ACTS the removal empties and the
    lines those free, and apart from them each GROUP act that names another
    row too (:attr:`MatchWithdrawal.standing`), for which the press is refused
    (**ruling#563**), so each page gives that reason where its button would stand
    (**ruling#7314**).
    The purchase list reads the same derivation for many purchases at once
    (:func:`pending_for_each`, plan step ``credit_card:CC-5-4a-5``, ruling
    **R-CC80**).

    Args:
        side_ids: The records a screen is offering to remove or re-point, by
            the ids a match names them by (``money_moved.Side.id``).

    Returns:
        Their :class:`MatchWithdrawal`.
    """
    return pending_for_each({None: side_ids})[None]


def pending_for_each(
    removals: "dict[Hashable, Iterable[int]]",
) -> "dict[Hashable, MatchWithdrawal]":
    """Return what each of several removals would withdraw ALONE, in ONE read.

    :func:`pending_for_movements` for a screen offering MANY removals, each
    its own press -- the purchase list's X on each of an envelope's
    purchases, drawn for every envelope on the grid (plan step
    ``credit_card:CC-5-4a-5``, ruling **R-CC80**).  One member query, one act
    load and one line query however many it offers, and no query at all when
    no act names one of their movements.  Each removal is answered exactly as
    :func:`pending_for_removal` would answer it alone, by the same split
    (:func:`_partition`).

    Args:
        removals: ``{key: record ids}`` -- each value one press's records,
            under whatever key the caller reads its answer back by.  Each
            takes records alone and no row, so a creation naming a row is
            counted as kept.

    Returns:
        ``{key: MatchWithdrawal}``, one per key given.  All zeroes for a
        removal no act names, which is nearly every one.
    """
    groups = {key: set(side_ids) for key, side_ids in removals.items()}
    acts = _acts_naming(set().union(*groups.values()))
    lines = _named_lines(acts)
    return {
        key: _summarise(_partition(acts, ids), set(), ids, lines)
        for key, ids in groups.items()
    }
