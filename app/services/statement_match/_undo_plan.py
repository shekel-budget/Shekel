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
   change of the thing: the Transfer button asks it as it makes a transfer.  **A charge the
   match added to a bill already Paid is that payment alone**: the bill was Paid before it, and
   stays as it was (step#8039);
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
(``status_seam.undo_refusal``), a match another account's line rests on
(:func:`_another_line_rests_on`), and the match of a bill's payment while another line's charge
stands on that bill (:func:`_a_charge_was_added`).  One refusal refuses the whole set.

Services-boundary discipline: reads only, no Flask import.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import or_

from app.extensions import db
from app.models.account import Account
from app.models.financial_event import EventShare, EventSide
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatch, StatementMatchCreation
from app.models.transaction import Transaction
from app.services.money_moved import Share, only_a_line_says_so, recorded_for
from app.services.status_seam import undo_refusal
from app.services.transfer_legs import TransferLeg, parent_of, preload_side_records
from app.utils.balance_predicates import settled_status_ids
from app.utils.dates import day_with_year_if_not_this
from app.utils.money import money_text

from ._acts import named_rows
from ._undone import (
    Afterwards,
    FreedLine,
    KeptBy,
    Matched,
    Reading,
    UndoneItem,
    UndoneKind,
    UndoPlan,
)
from ._words import listed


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
        for match_id, envelope, transfer in (
            db.session.query(
                EventSide.match_id, EventShare.transaction_id, EventSide.transfer_id,
            )
            .join(EventShare, EventShare.event_id == EventSide.event_id)
            .filter(EventSide.match_id.isnot(None), or_(
                EventShare.transaction_id.in_(envelopes),
                EventSide.transfer_id.in_(transfers),
            ))
        ):
            if envelope is not None:
                shown.envelopes.setdefault(envelope, set()).add(match_id)
            else:
                shown.transfers.setdefault(transfer, set()).add(match_id)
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
    ordered = sorted(matches, key=lambda match: (match.line.posted_on, match.id))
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
        already = {id(item.plan) for item, _ in envelopes}
        handed_on = {
            creation.id: min(standing) for _, creation in (*records, *envelopes)
            if creation is not None and (standing := self._still_showing(creation))
        }
        return UndoPlan(
            items=(*items, *(
                _envelope_kept(envelope, KeptBy.ANOTHER_LINE)
                for envelope in closing if id(envelope) not in already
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
            for side, share in zip(match.sides, self.named[match.id], strict=True):
                creation = _maker_of(made, side, share)
                yield _item(
                    match, share, _kind_of(share, creation),
                    *self._afterwards(share, side, creation),
                ), creation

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
        self, share: Share, side: EventSide, creation: StatementMatchCreation | None,
    ) -> tuple[Afterwards, KeptBy | None]:
        """Return what becomes of one record they name (the module docstring's four).

        Args:
            share: The record.
            side: The same, as it is stored.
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
        if only_a_line_says_so(side) and not share.is_purchase:
            return Afterwards.UNPAID, None
        return Afterwards.BACK, None

    def _refusal(self, items: Sequence[UndoneItem]) -> str | None:
        """Return why they may not end, the first there is, or ``None``.

        Args:
            items: What ending them would do.
        """
        for match in self.matches:
            rested_on = _another_line_rests_on(match, self.named[match.id])
            if rested_on is not None:
                return rested_on
        added_to = _a_charge_was_added(items, self.matches)
        if added_to is not None:
            return added_to
        for item in items:
            if item.afterwards is not Afterwards.UNPAID:
                continue
            paid = parent_of(item.plan)
            if paid.status_id not in settled_status_ids():
                # A bill paid in part is open already, so taking a payment back unpays nothing.
                continue
            refusal = undo_refusal(paid)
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
            if item.afterwards is Afterwards.REMOVED and item.kind is UndoneKind.PLAN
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
    """Return the records of what *match* made, by the row, the event and the transfer of each."""
    return {
        (made.transaction_id, made.event_id, made.transfer_id): made
        for made in match.creations
    }


def _maker_of(
    made: Mapping[tuple, StatementMatchCreation], side: EventSide, share: Share,
) -> StatementMatchCreation | None:
    """Return the record of making one thing a match names, or ``None`` where it did not make it.

    **A payment is made alone or with its plan**: a charge added to a bill already Paid is
    recorded by its event, as a purchase is, and a deposit filed from a line by its row.  A
    bank's second charge of a bill, filed as a purchase with an envelope of its own before one
    name had one item (step#6532), is recorded by both, and was made with its plan.

    Args:
        made: What the match made (:func:`_made_by`).
        side: What it names, as it is stored.
        share: The same, as it is read.
    """
    alone = made.get((None, side.event_id, None))
    if share.is_purchase:
        return alone
    if isinstance(share.plan, TransferLeg):
        return made.get((None, None, share.plan.transfer.id))
    return made.get((share.plan.id, None, None), alone)


def _kind_of(share: Share, creation: StatementMatchCreation | None) -> UndoneKind:
    """Return what one record a match names is.

    Args:
        share: The record.
        creation: The record of its making, where its match made it.
    """
    if share.is_purchase:
        return UndoneKind.PURCHASE
    if creation is not None and creation.event_id is not None:
        return UndoneKind.ADDED_CHARGE
    return UndoneKind.PLAN


def _transfer_id(share: Share) -> int | None:
    """Return the transfer *share* is one side of, or ``None``."""
    return share.plan.transfer.id if isinstance(share.plan, TransferLeg) else None


def _item(
    match: StatementMatch, share: Share, kind: UndoneKind, afterwards: Afterwards,
    kept_by: KeptBy | None,
) -> UndoneItem:
    """Return one record *match* names, and what becomes of it.

    Args:
        match: The match.
        share: The record.
        kind: What it is.
        afterwards: What becomes of it.
        kept_by: What keeps it, where it stays.
    """
    name = share.plan.name
    if share.is_purchase and share.name != name:
        name = f"{name}: {share.name}"
    return UndoneItem(
        afterwards=afterwards, name=name, amount=share.amount, plan=share.plan, kind=kind,
        matched=Matched(
            side_id=share.side.id, reading=Reading.of(share), shares_it=len(match.sides) > 1,
        ),
        kept_by=kept_by,
    )


def _lines_of(matches: Iterable[StatementMatch]) -> tuple[FreedLine, ...]:
    """Return the bank lines *matches* name, by the day each posted."""
    return tuple(sorted(
        (
            FreedLine(match.line.posted_on, match.line.amount, match.line.description)
            for match in matches
        ),
        key=lambda freed: (freed.posted_on, freed.description, freed.amount),
    ))


def _envelopes_made(
    match: StatementMatch, named: Sequence[Share],
) -> list[StatementMatchCreation]:
    """Return the records of the envelopes *match* made for its purchases.

    A plan row it made and names is no envelope but the thing itself: a deposit filed from a
    line, or the difference a group left.

    Args:
        match: The match.
        named: The records it names.
    """
    items, _ = named_rows(match, named)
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
    if any(share.side.id not in going for share in recorded_for(envelope)):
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
    event = transfer.event
    (moved,) = event.shares
    # With no amount of its own it takes what every line of it leaves.
    if moved.amount is None or moved.amount == moved.moved:
        return None
    account = (
        db.session.query(Account.name)
        .join(StatementMatch, StatementMatch.account_id == Account.id)
        .join(EventSide, EventSide.match_id == StatementMatch.id)
        .filter(
            EventSide.event_id == event.id,
            StatementMatch.id != match.id,
            StatementMatch.rest_event_id != event.id,
        )
        .scalar()
    )
    if account is None:
        return None
    return (
        f"{transfer.name} shares a line on {account}'s bank statement with another item, and "
        f"that line adds up only at the ${moved.moved:,.2f} this match says it "
        f"moved.  Undo the match on {account}'s statement first.  Nothing was changed."
    )


def _a_charge_was_added(
    items: Sequence[UndoneItem], ending: Sequence[StatementMatch],
) -> str | None:
    """Return the refusal of ending a bill's match while another line's charge stands on it.

    **The charge was added because the bank's lines had paid the bill** (step#8039).  Electric,
    typed at $200.00, was taken as $110.00, and a second charge of $90.00 was added to it.  Undo
    the first match alone and the first payment is the $200.00 he typed again, so the bill
    reads $290.00.

    The charges do not rest on one another, so one of several may go, and all of them may go
    with the match, as an import that holds every line does.

    Args:
        items: What ending the matches would do.
        ending: The matches.

    Returns:
        The sentence, naming each charge to undo first, or ``None``.
    """
    bills = {
        item.plan.id: item.plan for item in items
        if item.kind is UndoneKind.PLAN and item.matched is not None
        and isinstance(item.plan, Transaction)
    }
    added = _charges_added(bills, ending)
    if not added:
        return None
    bill_id, charges = next(iter(added.items()))
    return (
        f"{bills[bill_id].name} also holds what the bank took on "
        f"{'another line' if len(charges) == 1 else 'other lines'}: {listed(charges)}.  Undo "
        f"{'that match' if len(charges) == 1 else 'those matches'} first.  Nothing was changed."
    )


def _charges_added(
    bill_ids: Collection[int], ending: Sequence[StatementMatch],
) -> dict[int, list[str]]:
    """Return the charges other lines added to these bills, in words, by the day each posted.

    One query for them all, and none where there are no bills.

    Args:
        bill_ids: The bills.
        ending: The matches that end, whose own charges are left out.

    Returns:
        ``{bill id: its charges}``, each ``$90.00 on Jan 19 in Checking``.  A bill with none is
        left out.
    """
    if not bill_ids:
        return {}
    added: dict[int, list[str]] = {}
    for bill_id, amount, posted_on, account in (
        db.session.query(
            EventShare.transaction_id, BankStatementLine.amount, BankStatementLine.posted_on,
            Account.name,
        )
        .join(StatementMatchCreation, StatementMatchCreation.event_id == EventShare.event_id)
        .join(StatementMatch, StatementMatch.id == StatementMatchCreation.match_id)
        .join(StatementMatch.line)
        .join(Account, Account.id == StatementMatch.account_id)
        .filter(
            EventShare.transaction_id.in_(bill_ids),
            EventShare.is_purchase.is_(False),
            StatementMatch.id.notin_([match.id for match in ending]),
        )
        .order_by(BankStatementLine.posted_on, BankStatementLine.id)
    ):
        added.setdefault(bill_id, []).append(
            f"{money_text(abs(amount))} on {day_with_year_if_not_this(posted_on)} in {account}"
        )
    return added
