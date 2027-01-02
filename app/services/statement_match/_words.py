"""What a line of the Reconcile page says, as plain words and bold ones.

step#7759.  A line says what the bank's money was, and what a Yes would do: *the one you put in
Groceries*, *your Van Payment, not marked paid yet*, *changes your amount from $50.00 to
$52.13*.  The service writes the whole sentence, so every place that draws the line says the
same, and the template draws the parts and decides nothing.

**A part holds its own spaces**, so the template joins them with nothing.  A name in bold is
followed by a comma as often as by a word.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, frozen values out, no
Flask import, no query, no clock read.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.utils.dates import day_pair_names
from app.utils.money import money_text

from ._dating import OUTSIDE_ITS_PAYCHECK
from ._near import names_the_merchant
from ._placement import InflowPlacement
from ._subjects import RowKind

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Mapping
    from datetime import date
    from decimal import Decimal

    from app.services.money_moved import Share

    from ._bills import TakenBill
    from ._offers import BankLine, MatchProposal
    from ._placement import Placement
    from ._subjects import CandidateRow

#: How many of several items a line names before it counts the rest.
NAMED_LIMIT = 3


@dataclass(frozen=True)
class Part:
    """Some words of a line, drawn plain or bold.

    Attributes:
        text: The words, with the spaces around them.
        strong: Whether they are drawn bold: the name of an item, an envelope or an account.
    """

    text: str
    strong: bool = False


#: A line's sentence: its parts, in order.
Words = tuple[Part, ...]


def plain(text: str) -> Part:
    """Return *text* as words drawn plain."""
    return Part(text)


def strong(text: str) -> Part:
    """Return *text* as words drawn bold."""
    return Part(text, strong=True)


def text_of(words: "Words") -> str:
    """Return a sentence's words alone, for a place that draws no bold."""
    return "".join(part.text for part in words)


def listed(words: "list[str]") -> str:
    """Return *words* as one phrase drawn plain: one, two joined by *and*, or a longer list.

    Args:
        words: At least one, in the order to print them.

    Returns:
        The phrase, every word in it.  :func:`named` draws names bold and counts past the
        first few.
    """
    if len(words) == 1:
        return words[0]
    return f"{', '.join(words[:-1])} and {words[-1]}"


def named(names: "tuple[str, ...]") -> "Words":
    """Return several names as one phrase, each bold, the rest counted.

    Args:
        names: At least one name.

    Returns:
        ``A``, ``A and B``, ``A, B and C``, or ``A, B, C and 2 more``.
    """
    shown = [strong(name) for name in names[:NAMED_LIMIT]]
    if len(names) > NAMED_LIMIT:
        shown.append(plain(f"{len(names) - NAMED_LIMIT} more"))
    parts: "list[Part]" = []
    for place, part in enumerate(shown):
        if place:
            parts.append(plain(" and " if place == len(shown) - 1 else ", "))
        parts.append(part)
    return tuple(parts)


def matched_to(
    line: "BankLine", rows: "tuple[CandidateRow, ...]", shares: "Mapping[int, Share]",
) -> "Words":
    """Return what a suggested match says the line is, and whether that is marked paid yet.

    Args:
        line: The bank line.
        rows: The items it is matched to, at least one.
        shares: What was recorded for each of *rows* that names money that moved, by the id
            of its side.

    Returns:
        For one item, *the one you put in Groceries* or *your Van Payment, not marked paid
        yet*.  For several, how many there are, their names, and how many are not marked paid.
    """
    if len(rows) > 1:
        return (
            plain(f"{len(rows)} of yours together: "),
            *named(tuple(row.name for row in rows)),
            *_not_paid_yet(rows),
        )
    (row,) = rows
    if row.kind is RowKind.PURCHASE:
        return _purchase(line, row, shares[row.row_id])
    planned_on = () if row.budgeted_on is None else (plain(f", planned on {row.budgeted_on}"),)
    return (plain("your "), strong(row.name), *planned_on, *_not_paid_yet(rows))


def _purchase(line: "BankLine", row: "CandidateRow", share: "Share") -> "Words":
    """Return what a line matched to a purchase says it is.

    By his own name for it too where that has not the store in it, which is what tells a right
    match from a wrong one of the same amount.

    Args:
        line: The bank line.
        row: The purchase.
        share: The purchase as recorded, which holds its name and its envelope's apart.
    """
    put_in = (strong(share.plan.name),)
    if names_the_merchant(line, row):
        return (plain("the one you put in "), *put_in)
    return (plain("the "), strong(share.name), plain(" you put in "), *put_in)


def _is_received(row: "CandidateRow") -> bool:
    """Return whether *row* is marked *received* and not *paid*.

    Money coming in is, and a transfer is paid whichever way it goes.
    """
    return row.kind is RowKind.TRANSACTION and row.cash_amount > 0


def _not_paid_yet(rows: "tuple[CandidateRow, ...]") -> "Words":
    """Return the words saying which of *rows* a Yes marks paid, or none.

    Args:
        rows: The items the line is matched to.
    """
    waiting = [row for row in rows if not row.records_money_moved]
    if not waiting:
        return ()
    paid = "received" if all(_is_received(row) for row in waiting) else "paid"
    if len(rows) == 1:
        return (plain(f", not marked {paid} yet"),)
    if len(waiting) == len(rows):
        return (plain(f", none marked {paid} yet"),)
    return (plain(f", {len(waiting)} not marked {paid} yet"),)


def marked_paid(rows: "tuple[CandidateRow, ...]") -> str:
    """Return the names of what an import's matches marked paid or received.

    Args:
        rows: The bills, deposits and transfers, each planned and not paid until then.

    Returns:
        *Van Payment and Electric paid, and Salary received*.  Every one is named, however
        many: nobody pressed for any of them.  A name several of them have is given once with
        how many, *Savings (2)*.  Empty for no rows.
    """
    said = []
    for paid, is_received in (("paid", False), ("received", True)):
        counts = Counter(row.name for row in rows if _is_received(row) is is_received)
        if counts:
            names = [
                name if count == 1 else f"{name} ({count})" for name, count in counts.items()
            ]
            said.append(f"{listed(names)} {paid}")
    return ", and ".join(said)


def would_change(
    proposal: "MatchProposal", typed: "Mapping[int, date]",
) -> "tuple[str, ...]":
    """Return what a Yes to this match would change of what he gave, a sentence each.

    Args:
        proposal: The suggested match.
        typed: The day he typed for each item he typed one for, by its side's id
            (:func:`~._typed_days.typed_days`).

    Returns:
        The amount, the date of a purchase, and a day he typed, for each that would come out
        differently.  Empty for a match that changes none of them, which is what lets it share
        one Yes with others.
    """
    said = []
    if proposal.reprices:
        said.append(
            f"changes your amount from {money_text(abs(proposal.app_amount))} to "
            f"{money_text(abs(proposal.bank_amount))}"
        )
    redated = proposal.redated_purchases
    if redated:
        said.append(_moves(
            "the day you bought it", tuple(row.purchased_on for row in redated),
            proposal.made_on,
        ) + _outside(redated, proposal.made_on))
    moved = tuple(
        typed[row.row_id] for row in proposal.rows
        if row.kind.names_an_entry
        and typed.get(row.row_id, proposal.posts_on) != proposal.posts_on
    )
    if moved:
        said.append(_moves("the day you typed", moved, proposal.posts_on))
    return tuple(said)


def _moves(what: str, days: "tuple[date, ...]", to_day: "date") -> str:
    """Return the sentence saying which day moves, and where to.

    Args:
        what: The day, as a sentence calls it.
        days: What each item says now, at least one.
        to_day: What they would say.

    Returns:
        *moves the day you typed, Dec 17, to Dec 19*, or, for several items, how many of them
        move there.
    """
    before, after = day_pair_names(days[0], to_day)
    if len(days) > 1:
        return f"moves {what} to {after} for {len(days)} of them"
    return f"moves {what}, {before}, to {after}"


def _outside(rows: "tuple[CandidateRow, ...]", day: "date") -> str:
    """Return what to add where *day* is outside the paycheck of an item's envelope."""
    if any(row.is_outside_its_paycheck(day) for row in rows):
        return f", {OUTSIDE_ITS_PAYCHECK}"
    return ""


def rest_of(bill: "TakenBill") -> "Words":
    """Return what a line is that the bank took for exactly what was left of *bill* (step#8039).

    Args:
        bill: The paid bill, taken for less than was planned.

    Returns:
        *the rest of Electric, $50.00 of $120.00*.
    """
    return (
        plain("the rest of "), strong(bill.name),
        plain(f", {money_text(bill.rest)} of {money_text(bill.money.planned)}"),
    )


def by_your_rule(placement: "Placement | InflowPlacement") -> "Words":
    """Return what a Yes to a store's rule does with the line.

    Args:
        placement: What the rule comes to, naming somewhere for the line to go
            (:attr:`~._placement.Placement.names_a_home`) or a category for the money
            (:attr:`~._placement.InflowPlacement.records`).

    Returns:
        *add it to Groceries, your rule for this store*, and the like: a new envelope and one
        his paycheck has none of yet say so, and money that goes in no envelope says what it
        is recorded as.
    """
    if isinstance(placement, InflowPlacement):
        first, name, after = "record it as ", placement.category, ""
    elif placement.is_card_item:
        first, name, after = "record it as this card's ", placement.home_name, ""
    elif placement.creates:
        first, name, after = "add it to a new envelope, ", placement.home_name, ""
    else:
        after = ", new in this paycheck" if placement.places else ""
        first, name = "add it to ", placement.home_name
    return (plain(first), strong(name), plain(f"{after}, your rule for this store"))
