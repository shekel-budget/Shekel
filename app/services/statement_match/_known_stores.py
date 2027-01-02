"""Which store an item of the owner's is known to be of.

step#7760.  An import matches a line to an item at the same amount with nobody looking
(:mod:`._certain`), and an amount alone can be another store's.  Food Lion is written down at
$20.00 and has not reached the bank, and Shell takes $20.00 first.  Matched to it, the purchase is
gone when Food Lion's own line comes, its rule files that line as a second purchase, and
Groceries reads $40.00 for one shop of $20.00 with nothing left waiting to show it.

**Two things say whose an item is**, and neither is guessed:

* **its own name**, where it holds the word a store's name begins with, of the stores this
  account's bank has named.  He writes *Walmart*, and his card's bank *WALMART.COM*;
* **who was paid before** (:func:`_likeness`): the stores whose lines the earlier payments of the
  same bill were matched to, or the earlier purchases of the same name.  A water bill is called
  *Water* and never the company's name, and last month's was matched to that company's line.  A
  bill added by itself is known by its own payments alone: the car's insurance and the house's
  are both called *Insurance*, in one row, and go to two companies.

**Both count, so what is learned is learned for good.**  *Walmart* waits once at *WM SUPERCENTER*,
and after his Yes that is one of its stores.

Where neither says anything nothing is known, and the amount stands alone: a bill never matched
before waits for nobody, as every exact match does (ruling#7756).

**One store has several spellings**, *Amazon.com* and *AMAZON MKTPL*.  A bank's name for a store
begins with the store and ends with its branch, its town or what was bought, so two names are one
store where their first words are.  A word further on says nothing: *Amazon.com* and *Walmart.com*
share one, and so do two warehouse clubs.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.financial_event import EventSide
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatch

from ._rules import account_merchants

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Collection, Mapping

    from ._offers import BankLine
    from ._scope import ReviewScope
    from ._subjects import CandidateRow

#: What an item and the earlier ones like it have in common (:func:`_likeness`).
_Likeness = tuple[bool, int] | int | str


@dataclass(frozen=True)
class KnownStores:
    """What is known of whose some items are.

    Every store here is the first word of its name (:func:`_first_word`).

    Attributes:
        named: The stores this account's bank has named.
        paid_before: The stores the earlier payments of a bill, or the earlier purchases of one
            name, went to, by what they have in common (:func:`_likeness`).
    """

    named: "frozenset[str]"
    paid_before: "Mapping[_Likeness, set[str]]"

    @classmethod
    def of(cls, scope: "ReviewScope", items: "Collection[CandidateRow]") -> "KnownStores":
        """Return what is known of *items*.

        Args:
            scope: The pass.
            items: The items asked about, each one of the pass's own.

        Returns:
            It.
        """
        asked = {_likeness(item) for item in items}
        earlier = {
            row.row_id: _likeness(row) for row in scope.candidates.rows
            if row.records_money_moved and _likeness(row) in asked
        }
        stores = {
            merchant_id: _first_word(name)
            for merchant_id, name in account_merchants(scope.account_id).items()
        }
        paid_before = defaultdict(set)
        for side_id, merchant_id in _stores_paid(earlier):
            paid_before[earlier[side_id]] |= stores[merchant_id]
        return cls(named=frozenset().union(*stores.values()), paid_before=paid_before)

    def rule_out(self, line: "BankLine", item: "CandidateRow") -> bool:
        """Return whether an item is known to be of a store that is not the line's.

        Args:
            line: The bank line.
            item: The item it would be matched to, one of those :meth:`of` was asked about.

        Returns:
            Whether its store is known and none it is known by is the line's.  ``False`` for a
            line whose source names no store: there is then nothing to tell apart.
        """
        if line.merchant is None:
            return False
        known = self.named.intersection(_words(item.name)).union(
            self.paid_before.get(_likeness(item), ()),
        )
        return bool(known) and known.isdisjoint(_first_word(line.merchant))


def _likeness(row: "CandidateRow") -> _Likeness:
    """Return what *row* and the earlier ones like it have in common.

    Returns:
        The bill or the transfer it is one occurrence of
        (:attr:`~._subjects.CandidateRow.definition`).  Where there is none, its own id for a
        bill added by itself, which only its own payments in part are like, and else its name: a
        purchase's envelope and what was bought, *Groceries: Walmart*.
    """
    if row.definition is not None:
        return row.definition
    return row.name if row.transaction_id is None else row.transaction_id


def _stores_paid(side_ids: "Collection[int]") -> "list[tuple[int, int]]":
    """Return the store of the bank line each of these records is matched to.

    Args:
        side_ids: The payments and purchases, each by the side it is offered as
            (``financial_event_sides.id``).

    Returns:
        ``(side, merchant)`` ids, one for each that a line naming a store explains.
    """
    return [
        tuple(row) for row in
        db.session.query(EventSide.id, BankStatementLine.merchant_id)
        .join(StatementMatch, StatementMatch.id == EventSide.match_id)
        .join(BankStatementLine, BankStatementLine.id == StatementMatch.bank_line_id)
        .filter(EventSide.id.in_(side_ids), BankStatementLine.merchant_id.isnot(None))
    ]


def _first_word(store: str) -> "set[str]":
    """Return the word a store's name begins with, by which it is told: none for a name of none."""
    return set(_words(store)[:1])


def _words(name: str) -> "list[str]":
    """Return the words of a name as names are compared: small letters, no apostrophes.

    One bank writes *BJ's* and another *BJS*.
    """
    return re.findall(r"\w+", name.replace("'", "").casefold())
