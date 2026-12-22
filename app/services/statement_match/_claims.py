"""What the accepted matches have already claimed, read as of NOW.

The CLAIMS half of the matcher, split out of :mod:`._candidates` at step#5197
when that module crossed the 1,000-line bound (ruling **balance:R-IR**: the
session that breaks a module splits it, by SUBJECT).  The seam is the one that
module's header had always drawn: it answers what an account COULD offer, which
does not change while a review pass runs, and this answers what a match has
already claimed, which is exactly what the pass changes.  So the pass derives
the offer once, and every act inside it asks here again and narrows the offer
through :func:`unmatched_rows`.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass

from app.extensions import db
from app.models.statement_match import StatementMatchMember
from app.models.transaction_entry import TransactionEntry
from app.services import status_seam, transfer_legs

from ._subjects import CandidateRow, Candidates, RowKind


@dataclass(frozen=True)
class MatchedRows:
    """The rows that are no transfer's side which accepted matches have claimed.

    The half of :class:`MatchedSubjects` that means the same thing over one
    account or several (step#5197): a movement is on one account and an act
    naming it is on that account too
    (``fk_statement_match_members_entry_account``), so no id here says less for
    naming no account.  A claimed LEG does, since its id is its transfer's and
    a transfer has a side on each of two accounts.

    Attributes:
        transactions: The ``transactions`` ids whose covering movement a
            match on that movement's account already names.
        entries: The ``transaction_entries`` ids a match already names, a
            purchase's or a covering movement's.
    """

    transactions: "frozenset[int]"
    entries: "frozenset[int]"

    def claim(self, row: CandidateRow) -> bool:
        """Return whether an accepted act names *row*, or its row's payment.

        Args:
            row: A row that is no still-planned transfer side.

        Returns:
            Whether the row is spoken for.
        """
        if row.kind.names_an_entry and row.row_id in self.entries:
            return True
        return (
            row.transaction_id is not None
            and row.transaction_id in self.transactions
        )


@dataclass(frozen=True)
class MatchedSubjects(MatchedRows):
    """What an account's accepted matches have already claimed.

    **The fact a review pass CHANGES, held apart from the facts it does not**
    (plan step ``bank_import:X-f6a-3c-2``).  The offer sets beside it are
    derived once for a whole pass because nothing in the pass can add a row to
    them; this one is re-read by every act, because every act adds to it.

    It is also ONE query where there were two: :func:`~._candidates.candidates_for` read the
    account's members to exclude what it had claimed, and the accept door read
    them again to see an envelope whose purchase another match names.  Those
    are the same three sets, so a caller reads them once and threads them.

    **A row is CLAIMED through its PAYMENT** (plan steps
    ``credit_card:CC-5-4a-1`` / ``CC-5-4a-2``, rulings **R-CC43**,
    **R-CC45**): every act names the row's covering movement rather than the
    row, so a Projected row whose kept movement an act still names is not
    offered again (the act shows on the register as no longer holding, with
    its Undo).  :attr:`transactions` holds the parents of the covering
    movements among :attr:`entries` -- the ACCOUNT's own acts, every set here
    the account's.  **It read the OWNER's acts until plan step
    ``credit_card:CC-5-4a-5``** (leaf 5c-2b, finding **CC-385**): a payment
    may sit on another account than its row since ``credit_card:CC-5-3``, and
    a reverted card-paid bill was once offered on checking while the card's
    act named its payment.  Since leaf 5c-2a (ruling **R-CC137**) such a bill
    is withheld on Checking whether or not an act names its payment
    (:func:`~._candidates._transaction_candidates`), so every row a screen offers has its
    payment, if any, on that screen's account, where the account's own acts
    claim it; and the two purchase readers the owner-wide reach still decided
    refused an envelope whose lump an act names after the envelope was set
    back to Projected -- falsely, because the revert keeps that lump UN-DATED
    and it counts nothing (ruling **R-CC141**, and the developer's
    2026-10-05 answer allowing the match).  :attr:`lines` and :attr:`entries`
    are the account's: a line belongs to one account, and a movement is
    offered only where it is.

    **A transfer's LEG is claimed through its movement too** (leaf
    ``balance:X-bi-6-4c-1``): :attr:`legs` holds the transfers whose side on
    THIS account an act names through that side's covering movement -- a
    reverted transfer's kept, un-dated one -- so its still-planned leg is not
    offered again while the act stands.  The account's own acts suffice, as
    they do for a row's claims since finding **CC-385**: a transfer's
    movement is always on its own side's account (``transfer_service`` names
    no tender), and the member key holds a member to the act's account.
    Keyed by the transfer alone because the account is this set's (ruling
    **R-BAL159**).

    Attributes:
        lines: The ``bank_statement_lines`` ids a match already explains.
        transactions: The ``transactions`` ids whose covering movement a
            match on this account already names.
        entries: The ``transaction_entries`` ids a match already names, a
            purchase's or a covering movement's.
        legs: The ``transfers`` ids whose side on this account a match
            already names through that side's covering movement.
    """

    lines: "frozenset[int]"
    legs: "frozenset[int]"

    def claim(self, row: CandidateRow) -> bool:
        """Return whether an accepted act names *row*, or its row's or leg's payment."""
        if row.kind is RowKind.LEG:
            return row.row_id in self.legs
        return super().claim(row)


def matched_subjects(account_id: int) -> MatchedSubjects:
    """Return every subject *account_id* has already matched, by kind.

    One statement over ``statement_match_members`` rather than three: the
    table's rows are an exclusive arc, so a single scan of the account's
    members partitions itself.

    **Every membership is a claim, with no filter** (plan step
    ``credit_card:CC-5-4a-4``, ruling **R-CC54**: "The screens'
    leftover-match check is deleted").  An act that had lost its last
    movement kept its bank line alone, and this scan filtered such an act's
    members out (``act_still_names_a_row``) so the line would not read as
    explained forever.  That act is unrepresentable now rather than
    filtered: the member's movement key is NO ACTION
    (``fk_statement_match_members_entry_account``), so no statement can
    destroy a movement an act names, and the ONE act that takes a movement
    off the books (:mod:`app.services.movement_removal`) takes it out of its
    matches first, withdrawing an act it leaves naming no movement.  The
    migration that flipped the key (``c4a4e7d1b9f2``) refused to run over
    any act already in that state.

    Args:
        account_id: The account whose matches to read.

    Returns:
        Its :class:`MatchedSubjects`.
    """
    rows = (
        db.session.query(
            StatementMatchMember.bank_statement_line_id,
            StatementMatchMember.transaction_entry_id,
        )
        .filter(StatementMatchMember.account_id == account_id)
        .all()
    )
    entries = frozenset(row[1] for row in rows if row[1] is not None)
    return MatchedSubjects(
        lines=frozenset(row[0] for row in rows if row[0] is not None),
        transactions=_claimed_rows(entries),
        entries=entries,
        legs=_claimed_legs(entries),
    )


def matched_rows(account_ids: "Collection[int]") -> MatchedRows:
    """Return the rows the accepted matches of *account_ids* have claimed.

    :func:`matched_subjects` over several accounts, for a reader that holds no
    transfer's side and no bank line (step#5197).

    Args:
        account_ids: The accounts whose matches to read.

    Returns:
        Their :class:`MatchedRows`.
    """
    entries = frozenset(
        entry_id for (entry_id,) in
        db.session.query(StatementMatchMember.transaction_entry_id).filter(
            StatementMatchMember.account_id.in_(account_ids),
            StatementMatchMember.transaction_entry_id.isnot(None),
        )
    )
    return MatchedRows(transactions=_claimed_rows(entries), entries=entries)


def _claimed_rows(entries: "frozenset[int]") -> "frozenset[int]":
    """Return the rows one of *entries* is the covering movement of.

    :attr:`MatchedSubjects.transactions`, read off the account's matched
    entries as :func:`_claimed_legs` reads the legs: a parent is a claim only
    where its entry is a payment record (ruling **R-CC43**; every member since
    migration ``2eabfa596ee0``, ruling **R-CC45**) -- a purchase member's
    parent is NOT a claim on the envelope, whose figure is its purchases.

    **A transfer side's payment names no row** -- it is filed under its
    transfer's side (plan step ``balance:X-bi-6-4d-2``, ruling **R-BAL88**),
    so its ``transaction_id`` is ``NULL`` and the query asks for a row
    parent -- and it is claimed through :attr:`MatchedSubjects.legs` and its
    movement's id instead (leaf ``balance:X-bi-6-4c-1``).  Until that step it
    hung off a shadow row and added the shadow's id here, which no
    candidate's :attr:`~._subjects.CandidateRow.transaction_id` could equal.

    Args:
        entries: The ``transaction_entries`` ids this account's acts name.

    Returns:
        The claimed ``transactions`` ids; empty without a query when
        *entries* is.
    """
    if not entries:
        return frozenset()
    rows = (
        db.session.query(TransactionEntry.transaction_id)
        .filter(
            TransactionEntry.id.in_(entries),
            TransactionEntry.transaction_id.isnot(None),
            status_seam.covering_clause(),
        )
        .all()
    )
    return frozenset(row[0] for row in rows)


def _claimed_legs(entries: "frozenset[int]") -> "frozenset[int]":
    """Return the transfers whose side one of *entries* is the recorded movement of.

    :attr:`MatchedSubjects.legs`, read through ``transfer_legs`` (leaf
    ``balance:X-bi-6-4c-1``): which of the account's matched entries is a
    transfer leg's record, and of which transfer.  The account needs no
    clause of its own -- every entry an act on this account names is on this
    account (the member key), and a transfer's movement is on its own side's.

    Args:
        entries: The ``transaction_entries`` ids this account's acts name.

    Returns:
        The ``transfers`` ids; empty without a query when *entries* is.
    """
    if not entries:
        return frozenset()
    return frozenset(
        leg.transfer.id
        for leg in transfer_legs.recorded_transfer_legs(
            TransactionEntry.id.in_(entries),
        )
    )


def unmatched_rows(
    candidates: Candidates, matched: MatchedSubjects,
) -> "list[CandidateRow]":
    """Return the candidate rows no accepted match has claimed.

    **The ONE statement of "an already-matched row is not offerable"**, applied
    by the screen against the claims it read and by each write door against the
    claims IT read.  ``uq_statement_match_members_*`` would refuse a second act
    on one anyway; narrowing here is what stops the screen offering a row whose
    acceptance is guaranteed to fail, and what stops a shared offer set handing
    a second act a row the first act in the same pass has just claimed.

    It is a filter over an already-derived set rather than a clause inside the
    query for exactly that reason: the query is run once per pass and the claims
    move within it.

    **A row is claimed through its PAYMENT** (plan step
    ``credit_card:CC-5-4a-1``, ruling **R-CC43**): a TRANSACTION candidate --
    a Projected row, perhaps a reverted one whose kept movement an act still
    names -- is claimed when its row is in
    :attr:`MatchedSubjects.transactions`, and a SETTLEMENT by its movement's
    own id.
    A PURCHASE is claimed by its own id alone: its envelope is a container,
    never named by it.  A LEG is claimed when an act names its side's
    covering movement (:attr:`MatchedSubjects.legs`), and a leg's payment by
    its movement's own id, as any SETTLEMENT is.

    Args:
        candidates: The pass's derived offer set.
        matched: The claims as of NOW.

    Returns:
        The rows still offerable, in *candidates*' own order.
    """
    return unclaimed(candidates.rows, matched)


def unclaimed(
    rows: "Iterable[CandidateRow]", matched: MatchedSubjects,
) -> "list[CandidateRow]":
    """Return the rows of *rows* no accepted match has claimed.

    :func:`unmatched_rows` over any run of an account's candidates rather than
    the whole set: the transfer sides a payment line is offered alone
    (task#5273), which the grid's badge reads without the rest
    (:func:`~._undisposed.awaiting_review_count`).

    Args:
        rows: Candidates of one account.
        matched: The claims as of NOW.

    Returns:
        The rows still offerable, in *rows*' own order.
    """
    return [row for row in rows if not matched.claim(row)]
