"""Which of its suggestions an import makes with nobody looking.

step#7760.  Josh picked that every exact match makes itself when a statement is imported
(ruling#7756), and in his records a Yes to one never chose anything else: of the 212 new lines
whose match would have changed nothing of his, all 212 went to the item suggested (measured
2027-01-01 over 29 imports).  On the page a person reads the line before the Yes.  Here nobody
does, so a suggestion is made only where nothing is left for him to say and nothing else fits:

* **it changes nothing he gave and asks him nothing**
  (:attr:`~._suggested.SuggestedMatch.shares_the_yes`);
* **it is one item, at the line's own amount.**  Several that only add up to a line can do so by
  chance: a $64.50 charge at a hardware store is a $52.00 phone bill and a $12.50 subscription;
* **the item could be the line by the page's own test** (:func:`~._already_held.row_could_be`),
  which leaves out an envelope still planned.  That is money set aside and no payment: $100.00
  from the cash machine would close an allowance planned at $100.00, and the next purchase from
  it would have no envelope to go in;
* **it is the only pair**: no other item at that amount could be the line, and no other line at
  that amount could be the item.  One $45.00 line fits a $45.00 water bill and a $45.00 phone bill
  alike, and the nearer is a guess.  Every waiting line and every item no match claims counts,
  whether or not a suggestion takes it already;
* **no store's name is left over** (:meth:`_Page.has_a_name_left_over`);
* **the item is not known to be another store's** (:mod:`._known_stores`);
* **the line is not exactly what was left of a paid bill** (step#8039).  Electric is planned at
  $120.00 and the bank took $70.00, and a phone bill is planned at $50.00: the next $50.00 line
  fits both.

**A charge that is exactly the rest of a paid bill is added to it as surely, or waits** (step#8039,
ruling#8048: "Add it by itself when you import, as your exact matches will work").  It is one the
page suggests as the rest of a bill (:func:`~._short_bills.suggested_rests`), and nothing else
fits (:meth:`_Page.only_rests`): no item of his at that amount, no other waiting line for that
bill, one with a suggestion of its own included, and no store known to be another.  Who the bill is
paid to is known from its first charge, where the bank named the store on that one.

**It is asked before anything is matched, so two charges that come in one file wait for him**,
which is what he was told when he picked it.  A bill's first charge has no line until it is
matched, and until then the bill takes no other (:meth:`~._bills.PaidBill.refusal`).

**Two kinds of second possibility are none:**

* **one that changes nothing.**  Three lines of $6.25 from one store on one day and three
  purchases of $6.25 in one envelope: whichever is paired with which, the same is stored
  (:func:`_are_the_same_purchase`, :func:`_are_the_same_charge`);
* **another paycheck's plan of a bill the line's own paycheck had a place for**
  (:func:`_give_way`).  $150.00 goes to savings every paycheck, and a line is near the next one's
  plan as well as its own.  It is never the next one's, whatever became of its own: a second
  $150.00 sent in one paycheck waits for him, where the first has paid that paycheck's plan.

**It is asked of the whole page and not of one search.**  The page searches three times, payments
first, then cash back, then the rest (:func:`~._cash_back_lines.propose_for_the_page`), and each
search sees its own lines alone: a card payment's line and an ordinary one, both $300.00, for one
$300.00 transfer would each look like the only pair to the search that found it.

**What the search could not finish holds nothing back.**  A store's rule files a line because
nothing was found for it, so an item with no amount matters to it
(:meth:`~._reads.ReviewSet.search_gap_for`), and to a charge added to a bill for the same reason:
either records money the books do not hold.  A match rests on an item that was found.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from ._already_held import row_could_be
from ._creations import BillCharge
from ._known_stores import KnownStores
from ._near import names_the_merchant
from ._paycheck_places import places_had
from ._short_bills import suggested_rests
from ._subjects import RowKind
from ._suggested import suggested_matches

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection, Iterable, Mapping
    from decimal import Decimal

    from ._already_held import HeldRows
    from ._bills import TakenBill
    from ._offers import BankLine, MatchProposal
    from ._paycheck_places import Place
    from ._reads import ReviewSet
    from ._scope import ReviewScope
    from ._subjects import CandidateRow

#: What names one item among an account's: its kind and its id.
_ItemKey = tuple[RowKind, int]


@dataclass(frozen=True)
class Certain:
    """What an import may do with its new lines with nobody looking.

    Attributes:
        matches: The suggested matches, in the page's own order.
        rests: The charges that are exactly the rest of a paid bill, each with the bill, in the
            page's own order.
    """

    matches: "tuple[MatchProposal, ...]"
    rests: "tuple[BillCharge, ...]"


def what_is_certain(
    scope: "ReviewScope", review: "ReviewSet", line_ids: "Collection[int]",
) -> Certain:
    """Return the suggestions for these lines that need nobody.

    Args:
        scope: The pass.
        review: Everything the page would show of it.
        line_ids: The lines that may be answered: the ones an import is the first to show.  Every
            waiting line counts as a second possibility, whether or not it is one of them.

    Returns:
        The :class:`Certain` suggestions.
    """
    page = _Page.of(scope, review)
    pairs = tuple(
        proposal for proposal in review.proposals
        if proposal.line.line_id in line_ids and page.is_the_only_pair(proposal)
    )
    rests = page.only_rests(review, line_ids)
    paid = {
        row.transaction_id: row for row in scope.candidates.rows
        if row.records_money_moved and row.transaction_id in rests.values()
    }
    said = suggested_matches(scope, pairs)
    stores = KnownStores.of(
        scope, [*(proposal.rows[0] for proposal in pairs), *paid.values()],
    )
    return Certain(
        matches=tuple(
            proposal for proposal in pairs
            if said[proposal.line.line_id].shares_the_yes
            and not stores.rule_out(proposal.line, proposal.rows[0])
        ),
        rests=tuple(
            BillCharge(line_id=line.line_id, transaction_id=rests[line.line_id])
            for line in review.unmatched
            if line.line_id in rests and not stores.rule_out(line, paid[rests[line.line_id]])
        ),
    )


@dataclass(frozen=True)
class _Page:
    """One page's waiting lines and items, as what each could be.

    Attributes:
        items_of: The items at a line's own amount that could be it, by the line's id.
        lines_of: The lines an item at their amount could be, by the item.
        held_rows: The items no match claims.
        named_elsewhere: The items suggested for one line that name the store of another, which
            has no suggestion (:meth:`~._already_held.HeldRows.suggested_away_from`).
        finishing: The lines with a suggestion that are exactly the rest of a paid bill too,
            each with the bills, by the line's id.
    """

    items_of: "Mapping[int, list[CandidateRow]]"
    lines_of: "Mapping[_ItemKey, list[BankLine]]"
    held_rows: "HeldRows"
    named_elsewhere: "frozenset[_ItemKey]"
    finishing: "Mapping[int, tuple[TakenBill, ...]]"

    @classmethod
    def of(cls, scope: "ReviewScope", review: "ReviewSet") -> "_Page":
        """Return *review* as what each waiting line and each item could be."""
        at_amount: "dict[Decimal, list[CandidateRow]]" = defaultdict(list)
        for held in review.held_rows.rows:
            at_amount[held.row.cash_amount].append(held.row)
        near = [
            (line, item)
            for line in (*review.unmatched, *(one.line for one in review.proposals))
            for item in at_amount.get(line.amount, ()) if row_could_be(item, line)
        ]
        gives_way = _give_way(scope, near)
        items_of: "dict[int, list[CandidateRow]]" = defaultdict(list)
        lines_of: "dict[_ItemKey, list[BankLine]]" = defaultdict(list)
        for line, item in near:
            if (line.line_id, _key(item)) not in gives_way:
                items_of[line.line_id].append(item)
                lines_of[_key(item)].append(line)
        return cls(
            items_of=items_of, lines_of=lines_of, held_rows=review.held_rows,
            named_elsewhere=frozenset(
                _key(held.row) for line in review.unmatched
                for held in review.held_rows.suggested_away_from(line)
            ),
            finishing={
                item.line.line_id: item.finishes
                for item in review.if_turned_down.creatable if item.finishes
            },
        )

    def only_rests(
        self, review: "ReviewSet", line_ids: "Collection[int]",
    ) -> "dict[int, int]":
        """Return the paid bill each of these lines is the rest of, where nothing else fits.

        Args:
            review: The review the page is of.
            line_ids: The lines that may be added.

        Returns:
            ``{line id: the bill's row id}``, for a line suggested as the rest of a bill that no
            item of his fits at that amount, and whose bill no line with a suggestion of its own
            is the rest of.
        """
        also_finished = {
            bill.transaction_id for bills in self.finishing.values() for bill in bills
        }
        return {
            line_id: bill.transaction_id for line_id, bill in suggested_rests(review).items()
            if line_id in line_ids and not self.items_of.get(line_id)
            and bill.transaction_id not in also_finished
        }

    def is_the_only_pair(self, proposal: "MatchProposal") -> bool:
        """Return whether a suggestion is one item that could be no other line, nor the line it.

        Args:
            proposal: One of the page's suggestions.

        Returns:
            Whether it is.
        """
        if len(proposal.rows) != 1 or proposal.line.line_id in self.finishing:
            return False
        (item,) = proposal.rows
        line = proposal.line
        fitting = self.items_of[line.line_id]
        return (
            _key(item) in {_key(one) for one in fitting}
            and all(_are_the_same_purchase(one, item) for one in fitting)
            and all(_are_the_same_charge(one, line) for one in self.lines_of[_key(item)])
            and not self.has_a_name_left_over(line, item)
        )

    def has_a_name_left_over(self, line: "BankLine", item: "CandidateRow") -> bool:
        """Return whether a store's name says a pair at one amount may be the wrong one.

        An amount he typed wrongly can equal another store's line.  Food Lion is written down at
        $50.00 and was $54.12, and the file brings Shell at $50.00.  Matched to Shell, the $50.00
        is gone from what Food Lion's own line is checked against, its rule files $54.12, and
        Groceries reads $104.12 for one shop of $54.12 with nothing left waiting to show it.

        **Only where something is left over**, because one store is often on several items of his:
        two subscriptions billed by one company, of which one holds its name and each has a line.

        Args:
            line: The bank line.
            item: The one item suggested for it.

        Returns:
            Whether the item names the store of a line that has no suggestion and not this
            line's, or an item no suggestion takes names this line's store and this one does not.
        """
        if _key(item) in self.named_elsewhere:
            return True
        return not names_the_merchant(line, item) and any(
            names_the_merchant(line, one) for one in self.held_rows.could_be(line)
        )


def _key(item: "CandidateRow") -> _ItemKey:
    """Return what names one item among an account's."""
    return item.kind, item.row_id


def _give_way(
    scope: "ReviewScope", near: "Iterable[tuple[BankLine, CandidateRow]]",
) -> "frozenset[tuple[int, _ItemKey]]":
    """Return the pairs whose item is another paycheck's plan of a bill the line's own one had.

    **Money already recorded never gives way.**  A payment sent late in one paycheck can reach the
    bank in the next, and is then as likely a line as that paycheck's own plan.

    Args:
        scope: The pass.
        near: Each line beside each item at its amount that could be it.

    Returns:
        ``(line id, item)`` for each (:func:`~._paycheck_places.places_had`).  Never a bill the
        line's own paycheck had no place for, which is how a monthly bill the bank takes the day
        before its paycheck starts is still found.
    """
    places: "dict[tuple[int, _ItemKey], Place]" = {}
    for line, item in near:
        paycheck = scope.calendar.period_containing(line.posted_on)
        if (
            paycheck is not None and item.definition is not None
            and not item.records_money_moved
            and item.is_outside_its_paycheck(line.posted_on)
        ):
            places[line.line_id, _key(item)] = (item.definition, paycheck.period_id)
    had = places_had(scope, set(places.values()))
    return frozenset(pair for pair, place in places.items() if place in had)


def _are_the_same_purchase(one: "CandidateRow", other: "CandidateRow") -> bool:
    """Return whether pairing a line with either item stores the same.

    Args:
        one: An item.
        other: Another, or the same one.

    Returns:
        Whether they are one item, or two purchases equal in everything the page knows of them:
        the name, the envelope, the amount and each day.  Never two bills, of which one would
        read paid and the other not.
    """
    if _key(one) == _key(other):
        return True
    return one.kind is RowKind.PURCHASE and other == replace(
        one, row_id=other.row_id, version_id=other.version_id,
    )


def _are_the_same_charge(one: "BankLine", other: "BankLine") -> bool:
    """Return whether pairing an item with either line stores the same.

    Args:
        one: A bank line.
        other: Another at the same amount, or the same one.

    Returns:
        Whether they are one line, or two of one store the bank posted on one day.  The day the
        bank says each was MADE may differ: a match reads it only to correct the day of a purchase
        (:func:`~._offers.corrected_purchase_day`), which is a change and has a Yes of its own.
    """
    return one.line_id == other.line_id or (
        one.merchant_id is not None
        and one.merchant_id == other.merchant_id
        and one.posted_on == other.posted_on
    )
