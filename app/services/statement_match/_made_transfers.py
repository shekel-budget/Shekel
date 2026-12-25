"""The record of a transfer the Transfer button made, as the acts after the press read it.

step#5047.  The button's act records the transfer it made
(``budget.statement_match_creations``, task#5267) at the revision the act
left it, and its one-time definition's revision beside it (task#5699), and
two later acts read that record.

**Matching the transfer's OTHER side** (the other account's line, item 3 of
the card) writes the transfer: it dates that side on the bank's day, and
where that line is the paying account's it moves the transfer to the
line's paycheck (ruling#5260, :mod:`._paying_day`).  Both are the code's
own writes, and the first moves the transfer's ``version_id`` whenever the
day differs from the one that side borrowed (``status_seam._side``: a
side's record moving forces the transfer into the flush).  So the match
RESTAMPS the transfer's revision the record holds
(:meth:`MadeTransfers.restamp`; no match writes the definition, whose
revision it holds too), or the undo would read the match as an edit of the
owner's.  **Only a record still current before the match wrote is
restamped**: one the owner had already edited, the transfer or its
definition, keeps its stale revision, so the match never launders an edit.

**Undoing the act that holds the record** (:mod:`._release`) asks two
questions of it, each answered here:

* is the transfer's other side still matched?  Then the transfer stays,
  this act's line comes free, and the act naming the other side takes over
  the record (ruling#5259, :func:`_other_side_act`), so the transfer goes
  with the LAST line matched to it;
* has the owner made it theirs?  Then the transfer stays and only the line
  comes free (ruling#5423, :func:`_is_theirs`): an undo refusing here would
  be a dead end, the Transfers page's delete refusing a transfer whose line
  is matched (measured 2026-12-21, soft and hard alike).

A record handed on says so (``StatementMatchCreation.inherited``,
task#5650): the act taking it over only matched the transfer, so what its
undo removes or keeps is said to be a transfer a Transfer press made, never
one this match created.

Where neither holds, the transfer goes with its one-time definition
(:func:`transfer_plan`), so the undo's one derivation
(:func:`~._release.planned_removals`) reads a made transfer's whole arm
here: what it removes, what it hands on, and how many it keeps.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import, no clock read.  Only
:meth:`MadeTransfers.restamp` writes, and it does not commit.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.extensions import db
from app.models.statement_match import StatementMatch, StatementMatchCreation
from app.services import transfer_legs
from app.services.money_moved import Share

from ._removals import HandOn, PlannedRemoval
from ._scope import ReviewScope
from ._subjects import CandidateRow, RowKind


@dataclass(frozen=True)
class MadeTransfers:
    """The records of the transfers among one match's rows that the button made, read once.

    Read by :func:`~._accept.record_match` before anything is written, for
    its two readers: :func:`~._paying_day.paying_days`, which says where each
    transfer moves, and :meth:`restamp`, which the match calls once its
    writes are done.  One read, so the two cannot be told of different
    records.

    Attributes:
        records: Each record naming a transfer one of the rows is a side of,
            its transfer loaded.  Empty for every match but one of a side of
            a transfer the button made.
        current: The ids of the records whose two revisions were their
            transfer's and its definition's own when read, before the match
            wrote anything (:func:`_unedited`).
    """

    records: "tuple[StatementMatchCreation, ...]"
    current: frozenset[int]

    @classmethod
    def among(
        cls, scope: ReviewScope, rows: "list[CandidateRow]",
    ) -> "MadeTransfers":
        """Return the records of the transfers among *rows* that an act of the button made.

        Args:
            scope: The pass, whose owner the records are held to.
            rows: The match's member rows, as submitted.

        Returns:
            The :class:`MadeTransfers`; no query where no row is a
            transfer's side.
        """
        transfer_ids = {
            row.transfer_id for row in rows if row.transfer_id is not None
        }
        if not transfer_ids:
            return cls(records=(), current=frozenset())
        records = tuple(
            db.session.query(StatementMatchCreation).filter(
                StatementMatchCreation.user_id == scope.owner_id,
                StatementMatchCreation.transfer_id.in_(transfer_ids),
            ).order_by(StatementMatchCreation.id)
        )
        return cls(
            records=records,
            current=frozenset(
                record.id for record in records if _unedited(record)
            ),
        )

    def restamp(self) -> None:
        """Record each still-current transfer at the revision the match left it.

        Called by :func:`~._accept.record_match` after its last write, so
        every write the match made to the transfer is inside the revision
        recorded.  **Flushed first**: the transfer's ``version_id`` moves at
        its flush, so a revision read before one would be the one the match
        found.

        **The definition's revision is not restamped, because no match
        writes the definition** (task#5699): it settles the transfer's side
        and moves the transfer's paycheck and day
        (:meth:`~._paying_day.PayingDay.fields`), each a write of the
        transfer alone, and the definition's revision standing across both
        is measured (``test_the_undo``).  A match that came to write it would
        leave the record reading the owner's edit, so the undo would keep the
        transfer: the side that loses no money.
        """
        if not self.current:
            return
        db.session.flush()
        for record in self.records:
            if record.id in self.current:
                record.created_version_id = record.transfer.version_id


def _unedited(creation: StatementMatchCreation) -> bool:
    """Whether the transfer *creation* records, and its definition, stand as the record has them.

    The one statement of "no write since the act" (or since the last match
    restamped it, :meth:`MadeTransfers.restamp`), read by both the match and
    the undo.  Two revisions, because the owner edits a one-time transfer in
    two places (task#5699): the grid's card writes the transfer, and the
    Transfers page writes its DEFINITION, which a settled transfer never
    follows (``routes/transfers/_instances.non_repeating_live_transfers``
    takes Projected ones).  The definition's moves on each edit there, a
    rename, a category, the accounts, and a price, the series bumping it
    (``template_amount_service._series_changed``).

    Args:
        creation: The record of a transfer the button made, its transfer
            standing.

    Returns:
        ``True`` when both revisions are the record's.
    """
    transfer = creation.transfer
    return (
        transfer.version_id == creation.created_version_id
        and transfer.template.version_id
        == creation.created_definition_version_id
    )


def _other_side_act(creation: StatementMatchCreation) -> StatementMatch | None:
    """Return the act naming the OTHER side of the transfer *creation* records, or ``None``.

    **WHICH act, so it is asked of the acts** and not of
    ``money_moved.other_sides_explained``, which answers whether a bank line
    explains that side and not whose act says so: the undo hands that act the
    record.

    The other side is the transfer's side on the account that is not the
    record's: the record is the act's, and its act names its own side.  An
    act names a side by its payment record, which a side holds while the
    act stands (the member's key is ``NO ACTION``).  Walked through loaded
    rows (:data:`~._acts._WHOLE_ACT` brings each side's record and the act
    naming it), so a fold over many acts asks nothing more.

    Args:
        creation: The record of a transfer the button made, its transfer
            standing.

    Returns:
        The act, or ``None`` where the other side holds no record or no act
        names it.
    """
    for leg in transfer_legs.side_legs(creation.transfer):
        if leg.account_id == creation.account_id:
            continue
        record = leg.record
        if record is None or record.match_member is None:
            return None
        return record.match_member.match
    return None


def _is_theirs(creation: StatementMatchCreation) -> bool:
    """Whether the owner has made the transfer *creation* records their own.

    Two edits make it theirs (ruling#5423).  A write since the act left it
    to the transfer or to its definition, read by their revisions
    (:func:`_unedited`): a rename, a category, a figure, a move to another
    paycheck or account, a revert to Projected, whether made on the grid's
    card or on the Transfers page.  Matching its other side is not one
    (:meth:`MadeTransfers.restamp`).  Or a cadence given to its definition,
    which makes the transfer a recurring definition's occurrence rather than
    the one-time transfer the act made (``Transfer.is_placed``).

    **The cadence is its own arm because it moves neither revision**
    (measured 2026-12-22, task#5699): the rule row holds the key to its
    definition, so ``recurrence.author_rule``, the one writer a cadence
    given on the Transfers page goes through, writes no column of the
    definition, and its ``version_id`` stands while ``recurs`` turns
    ``True``.  A save there that gives a cadence gives the button's
    definition a category too, the select having no empty option, but a
    crafted request need not.

    Args:
        creation: The record of a transfer the button made, its transfer
            standing.

    Returns:
        ``True`` when the undo keeps the transfer.
    """
    return not _unedited(creation) or not creation.transfer.is_placed


def _removal(
    creation: StatementMatchCreation, account_id: int, named: list[Share],
) -> PlannedRemoval:
    """Return the removal of a transfer the Transfer button made, its definition with it.

    Carries whether the act was HANDED the record rather than making the
    transfer (``StatementMatchCreation.inherited``, task#5650), which is
    what the screens say it by.

    Priced as every subject is, by what the act's account stops recording:
    the payment that moved on it, positive INTO the account.  The act names that
    payment, so it is one of the shares already read, and it stands while the act
    names it, the member's key being ``NO ACTION``.  Nothing here refuses: a
    transfer the owner has made theirs never reaches here (:func:`_is_theirs`),
    and the removal itself (``one_time_transfer.remove_one_time_transfer``) frees
    no line, the act being gone and no act naming the other side.

    Args:
        creation: The act's record of the transfer, which stands unedited
            and still one-time.
        account_id: The act's account, one of the transfer's two.
        named: The records the act names, each as its share.

    Returns:
        Its :class:`~._removals.PlannedRemoval`.
    """
    transfer = creation.transfer
    side = transfer_legs.cell_key(transfer_legs.leg_of(transfer, account_id))
    (payment,) = (
        share for share in named if transfer_legs.cell_key(share.plan) == side
    )
    return PlannedRemoval(
        kind=RowKind.LEG, row_id=transfer.id, label=transfer.name,
        cash_amount=payment.amount,
        is_container=False, subject=transfer, inherited=creation.inherited,
    )


@dataclass(frozen=True)
class TransferPlan:
    """What undoing one act does with the transfers it made.

    Attributes:
        removals: The transfers it removes, each with its definition.
        handed_on: The records passing to the act naming each transfer's
            other side.
        kept: How many transfers it leaves standing: those handed on, and
            those the owner has made theirs.
        kept_inherited: How many of :attr:`kept` the act was handed rather
            than made (task#5650).
    """

    removals: "tuple[PlannedRemoval, ...]"
    handed_on: "tuple[HandOn, ...]"
    kept: int
    kept_inherited: int


def transfer_plan(match: StatementMatch, named: list[Share]) -> TransferPlan:
    """Return what undoing *match* does with each transfer it made, WITHOUT doing it.

    The transfer arm of :func:`~._release.planned_removals`, so the screen
    and the door read it as one derivation: per record, in record order, the
    transfer passes on where another act names its other side, stays where
    the owner has made it theirs, and goes otherwise (the module
    docstring).  None refuses.  A record whose transfer is already gone went
    with it, as ``_release.planned_removals`` says of a row.

    Args:
        match: The act, its records and their transfers loaded.
        named: The records it names (:func:`~._acts.shares_named`).

    Returns:
        Its :class:`TransferPlan`, empty for an act that made no transfer.
    """
    removals: "list[PlannedRemoval]" = []
    handed_on: "list[HandOn]" = []
    kept: "list[StatementMatchCreation]" = []
    for creation in sorted(match.creations, key=lambda record: record.id):
        if creation.transfer_id is None or creation.transfer is None:
            continue
        other = _other_side_act(creation)
        if other is not None:
            handed_on.append(HandOn(record=creation, to=other))
            kept.append(creation)
        elif _is_theirs(creation):
            kept.append(creation)
        else:
            removals.append(_removal(creation, match.account_id, named))
    return TransferPlan(
        removals=tuple(removals), handed_on=tuple(handed_on),
        kept=len(kept),
        kept_inherited=sum(1 for record in kept if record.inherited),
    )
