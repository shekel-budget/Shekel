"""What an UNDO would take back, and what it did, as values.

Split out of :mod:`._release` by task#5270 (step#5047), when the undo of a
transfer the Transfer button made took that module to this project's
1,000-line bound.  The seam is a SUBJECT: these are the values the undo's
one derivation (:func:`~._release.planned_removals`) hands to the door and
to the screens, and what the door hands back (:class:`ReleasedMatch`), with
no query, no write and no rule in them.  Two modules build them, which is
why they needed a home of their own: :mod:`._release` for the rows an act
created, and :mod:`._made_transfers` for a transfer the button made, which
:mod:`._release` reads through it.

Services-boundary discipline (``CLAUDE.md`` Architecture): frozen
dataclasses, no Flask import, no query, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from ._subjects import RowKind

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.models.statement_match import (
        StatementMatch,
        StatementMatchCreation,
    )
    from app.models.transaction import Transaction
    from app.models.transaction_entry import TransactionEntry
    from app.models.transfer import Transfer


@dataclass(frozen=True)
class PlannedRemoval:
    """One row an undo would take back, as the screen and the door see it.

    Attributes:
        kind: Which table the row is in: a LEG's is the transfers table, for
            a transfer the Transfer button made (ruling#5259).
        row_id: Its primary key.
        label: What to call it on screen -- the purchase's own wording, or the
            budget line's or the transfer's name.
        cash_amount: The signed cash the account would stop recording if this
            row went, positive INTO the account.  ``0.00`` for a row that
            books nothing: a card purchase (its money leaves through the CC
            Payback), one whose parent no longer contributes to the balance,
            or an emptied container.  Carried because the Undo button destroys
            money records and a control that names no figure is the bare
            consent box ruling **R-GD(a)** refused one tier up.
        is_container: Whether this row is the CONTAINER a created purchase
            went into rather than a subject the act names.  The two are
            removed on different terms; see :mod:`._release`.
        subject: The row itself, as :func:`~._release.planned_removals` loaded it --
            threaded to :func:`~._release._remove` rather than re-fetched by id (finding
            **N-371**, plan step ``bank_import:X-gf-3a``).

            **It is what the ownership of a DESTRUCTION rests on.**  The delete
            path's transaction arm did ``db.session.get(Transaction, row_id)``
            and handed the result to ``transaction_service.delete_transaction``,
            whose signature says *the user the caller proved owns it* and which
            re-checks ``user_id`` nowhere -- so a row this function destroys
            was owned only by derivation from where its id came from.  That is
            the argument finding **N-358** was raised to stop accepting, one
            path over.  Reached from here the row arrives by an in-memory walk
            from a :class:`~app.models.statement_match.StatementMatch` already
            filtered on ``user_id`` AND ``account_id``, with no id re-entering
            a query in between.  **Its sibling arm never had the gap**:
            ``entry_service.delete_entry`` re-validates ownership through the
            parent transaction chain itself, and the asymmetry between the two
            doors is what made this one invisible.

            Excluded from equality and from ``repr``: what makes two planned
            removals the same is which row they name, not which instance is
            attached, and a mapper's ``repr`` in a log line is a lazy load
            nobody asked for.
        inherited: Whether this is a transfer a Transfer press on ANOTHER
            line made, whose record this act was handed (ruling#5259,
            ``StatementMatchCreation.inherited``): its undo removes the
            transfer as the last line matched to it, and the screens say so
            rather than that this match created it (task#5650).  ``False``
            for every row and purchase, which no act hands on, so only
            :func:`~._made_transfers.transfer_plan` passes it.
    """

    kind: RowKind
    row_id: int
    label: str
    cash_amount: Decimal
    is_container: bool
    subject: "Transaction | TransactionEntry | Transfer" = field(
        compare=False, repr=False,
    )
    inherited: bool = False


@dataclass(frozen=True)
class RemovalShare:
    """The rows one undo removes that came to its act the same way.

    task#5650.  An undo removes what its act CREATED, and a transfer it was
    handed (ruling#5259), and the two are said apart: *"this match created"*
    is true of the first and false of the second.  So the screens read each
    share's rows and figure from here rather than summing in a template.

    Attributes:
        rows: The share's rows, in the undo's own order.
    """

    rows: "tuple[PlannedRemoval, ...]"

    @property
    def cash_amount(self) -> Decimal:
        """Return the signed cash these rows record, positive INTO the account."""
        return sum((row.cash_amount for row in self.rows), Decimal("0.00"))

    @property
    def moves_money(self) -> bool:
        """Return whether removing these rows changes what the account records."""
        return self.cash_amount != Decimal("0.00")


@dataclass(frozen=True)
class HandOn:
    """A record of a transfer the act made, passing to the act naming its other side.

    Ruling#5259: the transfer goes with the LAST bank line matched to it, so
    an undo that frees one of two hands the record to the act holding the
    other, which then removes the transfer when it is undone.

    Attributes:
        record: The record of the transfer.
        to: The act taking it over, on the transfer's other account.
    """

    record: StatementMatchCreation
    to: StatementMatch


@dataclass(frozen=True)
class PlannedRemovals:
    """What releasing one act would take back, derived once for both readers.

    Attributes:
        rows: The rows the undo would remove, subjects before containers --
            which is the order they must go in, not a presentation choice: a
            purchase goes through its own door (``entry_service.delete_entry``),
            and a container's delete takes every movement it still holds off
            the books through the one removal act first, so a container
            removed first would leave that door a purchase that no longer
            exists (``NotFoundError``).  Before plan step
            ``credit_card:CC-5-4a-3`` a container's delete left its purchases
            to the key's CASCADE, stranding the ledger legs they booked.
            **EMPTY whenever :attr:`refusal` is set**, because a
            refused act removes nothing: the two fields are exclusive by
            construction, so a reader cannot print a destruction the press will
            not perform.
        refusal: The sentence explaining why this act cannot be released, or
            ``None``.  **THREE things produce one and all three are about a
            created SUBJECT** (:func:`~._release._subject_removal`): the owner has edited
            it since, so it is their record; the door that removes it would
            refuse anyway, which a container put beyond that door -- archived,
            or re-closed at a stored figure -- is what produces; or the amount
            model can no longer price it.  A CONTAINER never produces one; it
            simply stays.
        cash_amount: What :attr:`rows` come to -- the signed cash the account
            would stop recording.
        kept_containers: How many budget lines this act created would be LEFT
            standing -- something is still filed under them, or they have been
            edited since.  Counted HERE rather than by the door, because the
            door would have to re-derive which creations are containers and
            which of them survive, and a first version of it did: it asked
            whether a creation's ``transaction_id`` appears among the removed
            rows' ids, which is true of an unrelated PURCHASE that happens to
            share the number.  Its own test caught it at ids ``1`` and ``1``.
        handed_on: The records of transfers this act made that pass to the
            act naming each one's other side (ruling#5259), which the door
            moves before the act goes.
        kept_transfers: How many transfers this act holds the record of would
            be LEFT standing: those :attr:`handed_on`, and those the owner has
            made theirs (ruling#5423).  Counted here for
            :attr:`kept_containers`' reason.
        kept_inherited: How many of :attr:`kept_transfers` are transfers
            another line's Transfer press made, whose record this act was
            handed (task#5650): the receipt says who made what it kept.
    """

    rows: "tuple[PlannedRemoval, ...]"
    refusal: "str | None"
    cash_amount: Decimal
    kept_containers: int = 0
    handed_on: "tuple[HandOn, ...]" = ()
    kept_transfers: int = 0
    kept_inherited: int = 0

    @property
    def moves_money(self) -> bool:
        """Return whether this undo would change what the account records."""
        return bool(self.cash_amount)

    @property
    def made(self) -> RemovalShare:
        """Return the rows this undo removes that its act CREATED.

        Every row today but a transfer whose record the act was handed: the
        share the screens call *"this match created"* (task#5650).

        Returns:
            Its :class:`RemovalShare`, empty for an act that only holds
            transfers it was handed.
        """
        return RemovalShare(
            rows=tuple(row for row in self.rows if not row.inherited),
        )

    @property
    def inherited(self) -> RemovalShare:
        """Return the transfers this undo removes that another line's press made.

        Each is a transfer a Transfer press on another line made, whose
        record passed to this act when that line's act was undone
        (ruling#5259), so this undo removes it as the last line matched to
        it (task#5650).

        Returns:
            Its :class:`RemovalShare`, empty for every act that was handed
            no record.
        """
        return RemovalShare(
            rows=tuple(row for row in self.rows if row.inherited),
        )

    @property
    def says_anything(self) -> bool:
        """Return whether this act's undo has anything to disclose.

        Plan step ``bank_import:X-gj-1c``.  **ONE spelling of a predicate that
        had three.**  :func:`~._release.removals_by_match` dropped an act that would
        neither remove nor refuse, the Reconcile act card asked the same
        question to decide whether to render its band, and the undo macro
        branches on the two fields separately -- so a fourth arm added to
        :attr:`refusal` later would have reached two of the three and read as
        covered.  The MACRO keeps its own branch, because it chooses BETWEEN
        the two rather than asking whether either is set.

        Returns:
            Whether the undo would remove a row or refuse.  ``False`` is the
            ordinary act -- a match between rows that already existed, which
            is most of them: 0 of the developer's 221 said anything, measured
            2026-08-27.
        """
        return bool(self.rows) or self.refusal is not None


@dataclass(frozen=True)
class InheritedTransfers:
    """What one undo did with the transfers its act was handed (task#5650).

    A transfer a Transfer press on another line made, whose record passed to
    this act when that line's act was undone (ruling#5259).

    Attributes:
        removed: How many such transfers the undo removed, as the last line
            matched to each.
        removed_cash: The signed cash they recorded on the act's account,
            positive INTO it.
        kept: How many it left standing: another account's line is matched
            to it again, or the owner has made it theirs.
    """

    removed: int
    removed_cash: Decimal
    kept: int


@dataclass(frozen=True)
class ReleasedMatch:
    """What releasing one act actually did.

    Attributes:
        released_count: How many member rows were deleted -- the act's whole
            membership, lines and app rows alike.
        removed_rows: How many rows were removed with it: those the act had
            CREATED, and the transfers it was handed (:attr:`inherited`).
        removed_cash: The signed cash the account has stopped recording,
            positive INTO the account.  **A FIGURE rather than a count**, for
            the reason :attr:`~._accept.AcceptedMatch.residual` is one: what
            the owner needs told about a destructive act is HOW MUCH, and a
            receipt that says only "1 row" over a `$213.49` swipe is the
            *"Nothing moved."* sentence this arc has already shipped once.
        kept_containers: How many budget lines the act created were LEFT
            standing -- because something is still in them, or because they
            have been edited since.  Reported rather than silent: a row the
            owner expected to go and that did not is exactly what a receipt
            is for.
        kept_transfers: How many transfers the act held the record of were
            LEFT standing -- because another account's line is still matched
            to it, or the owner has made it theirs -- reported for the same
            reason.
        inherited: What of :attr:`removed_rows`, :attr:`removed_cash` and
            :attr:`kept_transfers` was a transfer another line's Transfer
            press made, whose record the act was handed (task#5650), so the
            receipt can say who made what it removed and kept.  Nothing, for
            every act that was handed no record.
    """

    released_count: int
    removed_rows: int
    removed_cash: Decimal
    kept_containers: int
    kept_transfers: int
    inherited: InheritedTransfers = InheritedTransfers(
        removed=0, removed_cash=Decimal("0.00"), kept=0,
    )

    @property
    def made_rows(self) -> int:
        """Return how many removed rows the act had CREATED itself."""
        return self.removed_rows - self.inherited.removed

    @property
    def made_cash(self) -> Decimal:
        """Return the signed cash those rows recorded, positive INTO the account."""
        return self.removed_cash - self.inherited.removed_cash

    @property
    def kept_made(self) -> int:
        """Return how many kept transfers the act's own Transfer press made."""
        return self.kept_transfers - self.inherited.kept
