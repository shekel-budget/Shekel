"""What ending matches does to the things they name and the things they made.

**One rule, for every press that ends one** (step#7253): Undo, Remove on a bank line, and Delete
on an import, which can end forty at once.  The whole set is worked out together: two lines that
filled one envelope empty it together, and either alone leaves it standing.

**Only the act asks it** (:mod:`._release`).  The question a page asks before an undo is the act
itself, done and taken back, so no page works out a second answer.

**An undo takes back what the match said and what it made, and nothing else.**  A match writes
no amount and no day over what was put down for a record (step#7252), so of each record it names
one of these is true, asked in this order:

1. another match still shows the transfer, by its other account's line: **it stays**;
2. the match made it: it is **removed**, unless the owner has changed it, and then **it stays**
   as his (ruling#5423).  What he answered about a balance that already had the money is no
   change of the thing: the Transfer button asks it as it makes a transfer;
3. the match recorded the payment and nobody else has said it moved: it is **unpaid** again;
4. it was recorded before the match: it goes **back** to what he entered.

**Two things a match writes on a transfer stay written**, and neither is an amount or a day it
moved: the last balance typed for a card that its payment came after, which is what the books
said until the card's line was matched (``transfer_service._card_dates``), and the due date and
paycheck its paying account's line gave one the Transfer button made (ruling#5260).

**An envelope a match made for its purchases goes with the last bank line that shows something
in it**, as a transfer the Transfer button made goes with the last line that shows it
(ruling#5259).  Until then the record of its making passes to a match that stands.  It stays
where the owner has changed it, or something is left in it that no line shows.

**Everything that refuses an undo is asked here, before anything is written**: a payment that
may not be waiting to be paid again, in the words of its own Undo button
(``status_seam.undo_refusal``), and a match another account's line rests on
(:func:`_another_line_rests_on`).  One refusal refuses the whole set.

Services-boundary discipline: reads only, no Flask import.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import or_

from app.extensions import db
from app.models.account import Account
from app.models.statement_match import (
    StatementMatch,
    StatementMatchCreation,
    StatementMatchMember,
)
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services.money_moved import Share, only_a_line_says_so, purchases_of
from app.services.status_seam import undo_refusal
from app.services.transfer_legs import TransferLeg, parent_of, preload_side_records

from ._acts import named_rows
from ._undone import Afterwards, FreedLine, KeptBy, Matched, Reading, UndoneItem, UndoPlan


@dataclass(frozen=True)
class _Shown:
    """Which matches show the things a set of matches made or names, standing or ending.

    Attributes:
        transfers: Each transfer's id, with the matches naming either of its sides.
        envelopes: Each envelope's id, with the matches naming a purchase in it.
        app_closed: The envelopes a match made and nobody has changed.
    """

    transfers: Mapping[int, set[int]]
    envelopes: Mapping[int, set[int]]
    app_closed: set[int]

    @classmethod
    def around(
        cls, matches: Sequence[StatementMatch], named: Mapping[int, Sequence[Share]],
    ) -> "_Shown":
        """Return what every match shows of what *matches* name and made.

        Two queries for them all, and none where they name no transfer or purchase.

        Args:
            matches: The matches, whole (:func:`~._acts.acts_of`).
            named: The records each names (:func:`~._acts.shares_named`).
        """
        plans = [share.plan for match in matches for share in named[match.id]]
        transfers = {plan.transfer.id for plan in plans if isinstance(plan, TransferLeg)}
        envelopes = {
            share.plan.id for match in matches for share in named[match.id]
            if share.is_purchase
        } | {
            made.transaction_id for match in matches for made in match.creations
            if made.transaction_id is not None
        }
        shown = cls(transfers={}, envelopes={}, app_closed=set())
        if not transfers and not envelopes:
            return shown
        for match_id, envelope, sent, arrived in (
            db.session.query(
                StatementMatchMember.match_id, TransactionEntry.transaction_id,
                TransactionEntry.expense_transfer_id, TransactionEntry.income_transfer_id,
            )
            .join(
                TransactionEntry,
                TransactionEntry.id == StatementMatchMember.transaction_entry_id,
            )
            .filter(or_(
                TransactionEntry.transaction_id.in_(envelopes),
                TransactionEntry.expense_transfer_id.in_(transfers),
                TransactionEntry.income_transfer_id.in_(transfers),
            ))
        ):
            if envelope is not None:
                shown.envelopes.setdefault(envelope, set()).add(match_id)
            else:
                shown.transfers.setdefault(sent or arrived, set()).add(match_id)
        shown.app_closed.update(
            made for (made,) in db.session.query(StatementMatchCreation.transaction_id).filter(
                StatementMatchCreation.transaction_id.in_(envelopes),
                StatementMatchCreation.changed_by_hand_at.is_(None),
            )
        )
        return shown


def undo_plan(
    matches: Sequence[StatementMatch], named: Mapping[int, list[Share]],
) -> UndoPlan:
    """Return what ending *matches* together does, or why it is refused.

    A fixed number of queries however many they are, but for one asked of each transfer that
    another line may rest on (:func:`_another_line_rests_on`).

    Args:
        matches: The matches, whole (:func:`~._acts.acts_of`).
        named: The records each names (:func:`~._acts.shares_named`).

    Returns:
        The plan, its items in the order the bank posted their lines.
    """
    preload_side_records({
        share.plan.transfer for match in matches for share in named[match.id]
        if isinstance(share.plan, TransferLeg)
    })
    ordered = sorted(matches, key=lambda match: (
        min(member.line.posted_on for member in match.members if member.line is not None),
        match.id,
    ))
    return _Undoing(ordered, named, _Shown.around(ordered, named)).plan()


@dataclass(frozen=True)
class _Undoing:
    """One set of matches ending together.

    Attributes:
        matches: The matches.
        named: The records each names.
        shown: What every match shows of what these name and made.
    """

    matches: Sequence[StatementMatch]
    named: Mapping[int, list[Share]]
    shown: _Shown

    def plan(self) -> UndoPlan:
        """Return what ending them does, or why it is refused."""
        records = list(self._records())
        envelopes = list(self._envelopes({
            item.purchase_id for item, _ in records if item.afterwards is Afterwards.REMOVED
        }))
        items = [item for item, _ in (*records, *envelopes)]
        refusal = self._refusal(items)
        if refusal is not None:
            return UndoPlan(refusal=refusal)
        closing = self._closed_with(items)
        listed = {id(item.plan) for item, _ in envelopes}
        handed_on = {
            creation.id: min(standing) for _, creation in (*records, *envelopes)
            if creation is not None and (standing := self._still_showing(creation))
        }
        return UndoPlan(
            items=(*items, *(
                _envelope_kept(envelope, KeptBy.ANOTHER_LINE)
                for envelope in closing if id(envelope) not in listed
            )),
            lines=_lines_of(self.matches),
            handed_on=handed_on, closing=closing,
            his=frozenset(
                item.matched.side_id for item, creation in records
                if item.afterwards is Afterwards.STAYS
                and creation is not None and creation.id not in handed_on
            ),
        )

    def _records(self) -> Iterator[tuple[UndoneItem, StatementMatchCreation | None]]:
        """Yield each record they name, with the record of its making where its match made it."""
        for match in self.matches:
            made = _made_by(match)
            entries = [member.entry for member in match.members if member.entry is not None]
            for share, entry in zip(self.named[match.id], entries, strict=True):
                creation = made.get(_subject(share))
                yield _item(match, share, *self._afterwards(share, entry, creation)), creation

    def _envelopes(
        self, going: Collection[int | None],
    ) -> Iterator[tuple[UndoneItem, StatementMatchCreation]]:
        """Yield each envelope they made for their purchases, with the record of its making.

        Args:
            going: The purchases the undo removes.
        """
        for match in self.matches:
            for creation in _envelopes_made(match, self.named[match.id]):
                yield _envelope_item(
                    creation, going, still_shown=bool(self._still_showing(creation)),
                ), creation

    def _still_showing(self, creation: StatementMatchCreation) -> set[int]:
        """Return the matches that stand and show the transfer or the envelope one here made."""
        if creation.transfer_id is not None:
            return self._standing(self.shown.transfers, creation.transfer_id)
        return self._standing(self.shown.envelopes, creation.transaction_id)

    def _standing(self, shown: Mapping[int, set[int]], thing: int | None) -> set[int]:
        """Return the matches showing *thing* that do not end here.

        Args:
            shown: Which matches show each thing of its kind.
            thing: Its id, or ``None`` for a thing of another kind.
        """
        return shown.get(thing, set()) - {match.id for match in self.matches}

    def _afterwards(
        self, share: Share, entry: TransactionEntry, creation: StatementMatchCreation | None,
    ) -> tuple[Afterwards, KeptBy | None]:
        """Return what becomes of one record they name (the module docstring's four).

        Args:
            share: The record.
            entry: The same, as it is stored.
            creation: The record of its making, where its match made it.

        Returns:
            Which of the four, and what keeps it where it stays.
        """
        if self._standing(self.shown.transfers, _transfer_id(share)):
            return Afterwards.STAYS, KeptBy.ANOTHER_LINE
        if creation is not None:
            if creation.changed_by_hand_at is not None:
                return Afterwards.STAYS, KeptBy.HIS_CHANGE
            return Afterwards.REMOVED, None
        if only_a_line_says_so(entry) and not share.is_purchase:
            return Afterwards.UNPAID, None
        return Afterwards.BACK, None

    def _refusal(self, items: Iterable[UndoneItem]) -> str | None:
        """Return why they may not end, the first there is, or ``None``.

        Args:
            items: What ending them would do.
        """
        for match in self.matches:
            rested_on = _another_line_rests_on(match, self.named[match.id])
            if rested_on is not None:
                return rested_on
        for item in items:
            if item.afterwards is not Afterwards.UNPAID:
                continue
            refusal = undo_refusal(parent_of(item.plan))
            if refusal is not None:
                return (
                    f'Undoing the match of "{item.name}" would leave it unpaid, and that '
                    f"is refused.  {refusal}"
                )
        return None

    def _closed_with(self, items: Iterable[UndoneItem]) -> tuple[Transaction, ...]:
        """Return the envelopes a match made that were closed on one of their lines' days.

        Whoever gave an envelope its closing day is not stored, so the day says it: one closed
        on any other day keeps it.

        Args:
            items: What ending them does, which leaves out an envelope that goes.
        """
        gone = {
            item.plan.id for item in items
            if item.afterwards is Afterwards.REMOVED and item.purchase_id is None
            and isinstance(item.plan, Transaction)
        }
        closed = {
            share.plan.id: share.plan
            for match in self.matches for share in self.named[match.id]
            if share.is_purchase and share.plan.id in self.shown.app_closed - gone
            and share.plan.closed_on == share.side.bank_day.civil
        }
        return tuple(closed.values())


def _made_by(match: StatementMatch) -> dict[tuple, StatementMatchCreation]:
    """Return the records of what *match* made, by :func:`_subject`'s keys."""
    return {
        (made.transaction_id, made.transaction_entry_id, made.transfer_id): made
        for made in match.creations
    }


def _subject(share: Share) -> tuple[int | None, int | None, int | None]:
    """Return the row, purchase or transfer a record of its making would name, the others None."""
    if share.is_purchase:
        return None, share.side.id, None
    if isinstance(share.plan, TransferLeg):
        return None, None, share.plan.transfer.id
    return share.plan.id, None, None


def _transfer_id(share: Share) -> int | None:
    """Return the transfer *share* is one side of, or ``None``."""
    return share.plan.transfer.id if isinstance(share.plan, TransferLeg) else None


def _item(
    match: StatementMatch, share: Share, afterwards: Afterwards, kept_by: KeptBy | None,
) -> UndoneItem:
    """Return one record *match* names, and what becomes of it.

    Args:
        match: The match.
        share: The record.
        afterwards: What becomes of it.
        kept_by: What keeps it, where it stays.
    """
    name = share.plan.name
    if share.is_purchase and share.name != name:
        name = f"{name}: {share.name}"
    lines = sum(member.entry is None for member in match.members)
    return UndoneItem(
        afterwards=afterwards, name=name, amount=share.amount, plan=share.plan,
        purchase_id=share.side.id if share.is_purchase else None,
        matched=Matched(
            side_id=share.side.id, reading=Reading.of(share), lines=lines,
            shares_them=len(match.members) - lines > 1,
        ),
        kept_by=kept_by,
    )


def _lines_of(matches: Iterable[StatementMatch]) -> tuple[FreedLine, ...]:
    """Return the bank lines *matches* name, by the day each posted."""
    return tuple(sorted(
        (
            FreedLine(line.posted_on, line.amount, line.description)
            for match in matches for member in match.members
            if (line := member.line) is not None
        ),
        key=lambda freed: (freed.posted_on, freed.description, freed.amount),
    ))


def _envelopes_made(
    match: StatementMatch, named: Iterable[Share],
) -> list[StatementMatchCreation]:
    """Return the records of the envelopes *match* made for its purchases.

    A plan row it made and names is no envelope but the thing itself: a deposit filed from a
    line, or the difference a group left.

    Args:
        match: The match.
        named: The records it names.
    """
    items, _ = named_rows(named)
    return [
        made for made in sorted(match.creations, key=lambda one: one.id)
        if made.transaction is not None and made.transaction_id not in items
    ]


def _envelope_item(
    creation: StatementMatchCreation, going: Collection[int | None], *, still_shown: bool,
) -> UndoneItem:
    """Return an envelope a match made, and what becomes of it.

    Args:
        creation: The record of its making.
        going: The purchases the undo removes.
        still_shown: Whether a match that stands names a purchase in it.
    """
    envelope = creation.transaction
    if still_shown:
        return _envelope_kept(envelope, KeptBy.ANOTHER_LINE)
    if creation.changed_by_hand_at is not None:
        return _envelope_kept(envelope, KeptBy.HIS_CHANGE)
    if any(purchase.side.id not in going for purchase in purchases_of(envelope)):
        return _envelope_kept(envelope, KeptBy.WHAT_IT_HOLDS)
    return UndoneItem(Afterwards.REMOVED, envelope.name, Decimal("0.00"), envelope)


def _envelope_kept(envelope: Transaction, kept_by: KeptBy) -> UndoneItem:
    """Return an envelope a match made that stays, and what keeps it."""
    return UndoneItem(
        Afterwards.STAYS, envelope.name, Decimal("0.00"), envelope, kept_by=kept_by,
    )


def _another_line_rests_on(match: StatementMatch, named: Sequence[Share]) -> str | None:
    """Return the refusal of an undo that would change an item on another bank line.

    **A transfer sharing a line on one account can be read off its line on the other**
    (:mod:`app.models._line_word`).  Sent as $500.00 and alone on savings' line of $505.00,
    it leaves a bill $40.00 of the -$545.00 that checking's bank took for the two.  Undo the
    match on savings and it is $500.00 again, which would make the bill $45.00 with nothing
    said.

    Only where the two amounts differ, and only while the other line gives what is left to
    another item: a transfer that takes it itself is still read at the bank's amount.  The other
    line is on the transfer's other account, so no press ends both matches.

    Args:
        match: The match.
        named: The records it names.

    Returns:
        The sentence, naming the match to undo first, or ``None``.
    """
    if len(named) != 1 or isinstance(named[0].plan, Transaction):
        return None
    transfer = named[0].plan.transfer
    if transfer.settled_figure == transfer.settled_figure_pair.figure:
        return None
    sides = [side.id for side in (*transfer.expense_movements, *transfer.income_movements)]
    account = (
        db.session.query(Account.name)
        .join(StatementMatch, StatementMatch.account_id == Account.id)
        .join(StatementMatchMember, StatementMatchMember.match_id == StatementMatch.id)
        .filter(
            StatementMatchMember.transaction_entry_id.in_(sides),
            StatementMatch.id != match.id,
            StatementMatch.rest_entry_id.notin_(sides),
        )
        .scalar()
    )
    if account is None:
        return None
    return (
        f"{transfer.name} shares a line on {account}'s bank statement with another item, and "
        f"that line adds up only at the ${transfer.settled_figure:,.2f} this match says it "
        f"moved.  Undo the match on {account}'s statement first.  Nothing was changed."
    )
