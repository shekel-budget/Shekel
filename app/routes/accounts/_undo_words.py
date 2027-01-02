"""What the owner reads of an undo: the question before it, and its receipt.

Undoing a match, removing one bank line and deleting an import are one act over more or fewer
matches (step#7253), and each says the same of every item it touches, under the four headings of
:class:`~app.services.statement_match.Afterwards` (ruling#7558).  **The question and the receipt
are written from one value**: what the act did and what each item is afterwards
(:func:`~app.services.statement_match.what_became`), the question's from the act done and taken
back (:mod:`._undo_doors`).

Every word is made here and the template only draws them, so a question's :attr:`Question.code`
stands for all it said, and a press can be held to it.

Route-layer module: words and money text, no query and no request.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

from app.enums import CardItemKindEnum
from app.services.statement_import import ImportRemoval, LineRemoval
from app.services.statement_match import (
    Afterwards,
    Became,
    FreedLine,
    KeptBy,
    UndoneItem,
    UndoneKind,
    UndoPlan,
    listed,
)
from app.services.transfer_legs import TransferLeg
from app.utils.dates import day_with_year_if_not_this
from app.utils.money import money_text

#: How many items a receipt names under one heading before it counts the rest, and how much of
#: a name it gives.  A receipt is a flash, which rides in the session's 4 KB cookie.
_NAMED_IN_A_RECEIPT = 3
_NAME_IN_A_RECEIPT = 40

#: What a card did with its own items, where a purchase is bought.
_CARD_ITEM_VERBS = {
    CardItemKindEnum.INTEREST: "charged",
    CardItemKindEnum.FEE: "charged",
    CardItemKindEnum.CASH_BACK: "received",
}


class _Fate(NamedTuple):
    """What a receipt says became of one item, and of several."""

    one: str
    several: str


_AS_ENTERED = _Fate("is back to what you entered", "are back to what you entered")
_UNPAID = _Fate("is unpaid again", "are unpaid again")
_CANCELLED = _Fate("is cancelled", "are cancelled")
_REMOVED = _Fate("is removed", "are removed")
_STAYS = _Fate("stays and still counts", "stay and still count")


@dataclass(frozen=True)
class Row:
    """One item of the list.

    Attributes:
        name: What it is called.
        amount: What it is afterwards: ``$115.00, paid Oct 4``.
        why: Why, in a sentence or two.
        fate: What a receipt says became of it.
        in_a_receipt: What a receipt calls it.
        is_as_before: Whether it is at the amount and day it had while it was matched.
    """

    name: str
    amount: str
    why: str
    fate: _Fate
    in_a_receipt: str
    is_as_before: bool = False


@dataclass(frozen=True)
class Group:
    """The items under one heading.

    Attributes:
        heading: The heading.
        icon: Its Bootstrap icon.
        rows: Those listed.
        alike: The sentence for those that are not listed one by one, or ``""``.
        alike_count: How many those are.
        is_removal: Whether these go.
    """

    heading: str
    icon: str
    rows: tuple[Row, ...]
    alike: str
    alike_count: int
    is_removal: bool


@dataclass(frozen=True)
class LineShown:
    """One bank line that needs its owner again."""

    day: str
    amount: str
    description: str


@dataclass(frozen=True)
class Question:
    """What is asked before an undo.

    Attributes:
        title: The question.
        button: What the button that does it says.
        lines: The bank lines that need him again, for one match.
        facts: What the act does besides, said before the list.
        groups: The list.
        also: What else goes, said after it.
        is_removal: Whether it takes anything off the record for good.
    """

    title: str
    button: str
    lines: tuple[LineShown, ...]
    facts: tuple[str, ...]
    groups: tuple[Group, ...]
    also: tuple[str, ...]
    is_removal: bool

    @property
    def code(self) -> str:
        """Return a short code standing for every word of this question.

        A comparison and not a secret: whoever can press can read the question.
        """
        return hashlib.sha256(repr(self).encode()).hexdigest()


def undo_question(undone: UndoPlan, became: Sequence[Became]) -> Question:
    """Return what is asked before one match is undone.

    Args:
        undone: What the undo does.
        became: What each item is afterwards.
    """
    return Question(
        title="Undo this match?",
        button="Undo the match",
        lines=tuple(_line_shown(line) for line in undone.lines),
        facts=(),
        groups=_groups(became, matches=1),
        also=(),
        is_removal=bool(undone.removed),
    )


def line_question(removal: LineRemoval, became: Sequence[Became]) -> Question:
    """Return what is asked before one recorded bank line is removed.

    Args:
        removal: What the removal does.
        became: What each item its match names is afterwards.
    """
    day = day_with_year_if_not_this(removal.posted_on)
    facts = [
        f"This removes the bank's {day} {money_text(removal.amount)} line, "
        f"{removal.description}{', and undoes the match on it' if removal.match_released else ''}."
    ]
    also = [_imports_that_stay(removal.imports, day)]
    if removal.skip_forgotten:
        also.append("You had skipped it, and that answer goes with it.")
    if removal.anchors_released:
        also.append(_checked_balances_go(
            f"{_count(removal.anchors_released, 'checked balance')} worked out over that "
            f"day's lines",
        ))
    if removal.merchants_forgotten:
        also.append(
            f"It also forgets {_count(removal.merchants_forgotten, 'merchant')} only this "
            f"line names and you have no rule for."
        )
    also.append("To get the line back, import a file that shows it.")
    return Question(
        title="Remove this bank line?",
        button="Remove the line",
        lines=(),
        facts=tuple(facts),
        groups=_groups(became, matches=1),
        also=tuple(also),
        is_removal=True,
    )


def import_question(removal: ImportRemoval, became: Sequence[Became]) -> Question:
    """Return what is asked before one import is deleted.

    Args:
        removal: What the delete does.
        became: What each item its lines' matches name is afterwards.
    """
    if removal.lines_removed:
        undoes = (
            f", and undoes the {_count(removal.matches_released, 'match', 'matches')} on "
            f"{'it' if removal.lines_removed == 1 else 'them'}"
            if removal.matches_released else ""
        )
        fact = (
            f"This removes the {_count(removal.lines_removed, 'bank line')} only this file "
            f"shows{undoes}."
        )
    else:
        fact = "Your other imports show every bank line in this file, so none is removed."
    also = []
    if removal.skips_forgotten:
        also.append(f"It also forgets {_count(removal.skips_forgotten, 'line')} you had skipped.")
    if removal.anchors_released:
        also.append(_checked_balances_go(
            f"the checked balance {_count(removal.anchors_released, 'other import')} had "
            f"placed on these lines",
        ))
    if removal.merchants_forgotten:
        also.append(
            f"It also forgets {_count(removal.merchants_forgotten, 'merchant')} nothing else "
            f"names and you have no rule for."
        )
    if removal.identity_forgotten:
        also.append(
            "This is the last import from that source, so the app also forgets which bank "
            "account it is, and the next import learns it again."
        )
    if removal.lines_removed:
        also.append("To get the lines back, import the file again.")
    return Question(
        title=f"Delete the import of {removal.file_name}?",
        button="Delete the import",
        lines=(),
        facts=(fact,),
        groups=_groups(became, matches=removal.matches_released),
        also=tuple(also),
        is_removal=True,
    )


def lines_are_back(lines: Sequence[FreedLine]) -> str:
    """Return the receipt's sentence for the lines that need an answer again.

    Args:
        lines: At least one.
    """
    if len(lines) > 1:
        return f"The bank's {len(lines)} lines need you again."
    day = day_with_year_if_not_this(lines[0].posted_on)
    return f"The bank's {day} line needs you again."


def came_to(question: Question, removed_cash: Decimal) -> str:
    """Return the receipt's sentences for what became of each item, as *question* listed them.

    Args:
        question: The question the press answered, whose list was found true again.
        removed_cash: What the account stopped recording as things went, positive into it.

    Returns:
        The sentences, each led by two spaces, or ``""`` where the list was empty.
    """
    return "".join(
        f"  {_told(group, removed_cash)}" for group in question.groups
    )


def _told(group: Group, removed_cash: Decimal) -> str:
    """Return the receipt's sentences for one heading's items.

    Args:
        group: The heading and its items.
        removed_cash: As :func:`came_to`'s, said of what goes where not every item is named.
    """
    if len(group.rows) == 1 and not group.alike_count and group.rows[0].fate is _AS_ENTERED:
        return f"{group.rows[0].in_a_receipt} is {group.rows[0].amount}, as you entered."
    said = []
    for fate in dict.fromkeys(row.fate for row in group.rows):
        rows = [row for row in group.rows if row.fate is fate]
        unnamed = max(len(rows) - _NAMED_IN_A_RECEIPT, 0)
        if fate is _AS_ENTERED:
            unnamed += group.alike_count
        names = [
            row.in_a_receipt if fate is _AS_ENTERED or not row.amount
            else f"{row.in_a_receipt} ({row.amount})"
            for row in rows[:_NAMED_IN_A_RECEIPT]
        ]
        if unnamed:
            names.append(_count(unnamed, "other"))
        worth = f": {money_text(removed_cash)} in all" if group.is_removal and unnamed else ""
        whom = listed(names)
        said.append(
            f"{whom[0].upper()}{whom[1:]} "
            f"{fate.one if len(rows) + unnamed == 1 else fate.several}{worth}."
        )
    if not group.rows:
        said.append(f"{_count(group.alike_count, 'item')} {_AS_ENTERED.several}.")
    return " ".join(said)


def _groups(became: Sequence[Became], *, matches: int) -> tuple[Group, ...]:
    """Return the list: each heading that has an item, in the ruling's order.

    Args:
        became: What each item is afterwards.
        matches: How many matches end.  What goes back unchanged is counted and not listed
            where several do, or a month's import would bury the items that change.
    """
    words = _Words("This match" if matches == 1 else "Its match", is_one=matches == 1)
    groups = []
    for heading, icon in _HEADINGS.items():
        rows = [words.row(one) for one in became if one.item.afterwards is heading]
        if not rows:
            continue
        alike = [] if matches == 1 else [row for row in rows if row.is_as_before]
        if len(alike) == 1:
            alike = []
        shown = tuple(row for row in rows if not (alike and row.is_as_before))
        groups.append(Group(
            heading=heading.value, icon=icon, rows=shown,
            alike=(
                f"{_count(len(alike), 'other' if shown else 'item')} keep the same amount "
                f"and day."
            ) if alike else "",
            alike_count=len(alike),
            is_removal=heading is Afterwards.REMOVED,
        ))
    return tuple(groups)


_HEADINGS = {
    Afterwards.BACK: "bi-arrow-counterclockwise",
    Afterwards.UNPAID: "bi-circle",
    Afterwards.REMOVED: "bi-trash",
    Afterwards.STAYS: "bi-check-circle",
}


@dataclass(frozen=True)
class _Words:
    """How the list speaks of the match an item was in.

    Attributes:
        match: "This match", or "Its match" where several end.
        is_one: Whether one ends.
    """

    match: str
    is_one: bool

    def row(self, one: Became) -> Row:
        """Return the row for one item.

        Args:
            one: What it is afterwards.
        """
        item = one.item
        amount, why, fate = self._became(one)
        name, in_a_receipt = item.name, _short(item.name)
        if item.matched is None:
            name, in_a_receipt = f"{name}, its envelope", f"the {in_a_receipt} envelope"
        elif item.kind is UndoneKind.ADDED_CHARGE or _is_beside_its_bill(item):
            # The bill is not what goes.
            one_of_it = "one refund" if item.matched.reading.amount < 0 else "one charge"
            name, in_a_receipt = f"{name}, {one_of_it}", f"{one_of_it} of {in_a_receipt}"
        return Row(
            name=name, amount=amount, why=why, fate=fate, in_a_receipt=in_a_receipt,
            is_as_before=fate is _AS_ENTERED and one.reading == item.matched.reading,
        )

    def _became(self, one: Became) -> tuple[str, str, _Fate]:
        """Return what an item is afterwards, why, and how a receipt puts it."""
        item = one.item
        if item.afterwards is Afterwards.BACK:
            return _as_entered(one), _what_the_bank_says(one), _AS_ENTERED
        if item.afterwards is Afterwards.UNPAID:
            if one.cancelled is not None:
                return "", one.cancelled, _CANCELLED
            said = "received" if item.plan.is_income and not _is_transfer(item) else "paid"
            return (
                _what_is_waiting(one),
                f"Only {self.match[0].lower()}{self.match[1:]} said it was {said}.",
                _UNPAID,
            )
        if item.afterwards is Afterwards.REMOVED:
            return (
                "" if item.matched is None else money_text(item.matched.reading.amount),
                self._why_it_goes(item), _REMOVED,
            )
        return _what_stays(one), self._why_it_stays(one), _STAYS

    def _why_it_goes(self, item: UndoneItem) -> str:
        """Return why *item* is removed."""
        if item.matched is None:
            return f"{self.match} made it, and nothing else is in it."
        if _is_transfer(item):
            return (
                f"{self._maker(item)} made it and no other bank line shows it, so it goes from "
                f"both accounts."
            )
        if item.kind is UndoneKind.ADDED_CHARGE:
            # Where several matches end, the bill's own can be among them.
            return (
                f"{self.match} added it to the bill, and nothing else in the bill changes."
                if self.is_one else f"{self.match} added it to the bill."
            )
        if item.purchase_id is not None and item.matched.reading.amount > 0:
            return f"{self.match} made the purchase."
        if self.is_one and _is_beside_its_bill(item):
            return f"{self.match} made it, and nothing else in {item.name} changes."
        return f"{self.match} made it."

    def _why_it_stays(self, one: Became) -> str:
        """Return what keeps an item that stays."""
        item = one.item
        if item.kept_by is KeptBy.ANOTHER_LINE:
            if one.shown_by is None:
                return "Another bank line still shows something in it."
            return (
                f"{_possessive(one.shown_by.account_name)} "
                f"{day_with_year_if_not_this(one.shown_by.posted_on)} bank line still shows it, "
                f"so it stays paid on both accounts."
            )
        maker = self._maker(item)
        if item.kept_by is KeptBy.WHAT_IT_HOLDS:
            return f"{maker} made it, and something in it stays."
        why = f"{maker} made it, but you changed it, so it's yours now."
        if not self.is_one or item.matched is None:
            return why
        where = " from its envelope" if item.purchase_id is not None else ""
        return f"{why} If you don't want it, delete it{where} afterwards."

    def _maker(self, item: UndoneItem) -> str:
        """Return what made *item*: its match, or the button a transfer is made by."""
        return "The Transfer button" if _is_transfer(item) else self.match


def _is_transfer(item: UndoneItem) -> bool:
    """Return whether *item* is one side of a transfer."""
    return isinstance(item.plan, TransferLeg)


def _is_beside_its_bill(item: UndoneItem) -> bool:
    """Return whether *item* is a plan its own match made in the row of an item that repeats.

    A charge or a refund filed under a bill's name (step#6532).  The bill has the same name and
    is no part of the match.
    """
    return (
        item.kind is UndoneKind.PLAN and item.matched is not None and not _is_transfer(item)
        and (item.afterwards is Afterwards.REMOVED or item.kept_by is KeptBy.HIS_CHANGE)
        and item.plan.template.recurs
    )


def _as_entered(one: Became) -> str:
    """Return the amount and the days an item that goes back is recorded at."""
    reading = one.reading
    posted = (
        "" if reading.posted_on is None
        else f", posted {day_with_year_if_not_this(reading.posted_on)}"
    )
    return (
        f"{money_text(reading.amount)}, {_verb(one)} "
        f"{day_with_year_if_not_this(reading.day)}{posted}"
    )


def _what_is_waiting(one: Became) -> str:
    """Return the amount an item that is unpaid again waits at.

    With other money still recorded for it, what is left of its plan: $50.00 left of a $120.00
    bill whose first payment of $70.00 stays (step#6239).
    """
    waiting = one.waiting
    if waiting.spent == 0:
        return f"planned {money_text(waiting.planned)}"
    return f"{money_text(waiting.left)} left of {money_text(waiting.planned)}"


def _verb(one: Became) -> str:
    """Return what was done on the day an item that goes back is recorded at."""
    if one.item.purchase_id is None:
        if _is_transfer(one.item):
            return "moved"
        return "received" if one.item.plan.is_income else "paid"
    if one.card_item is not None:
        return _CARD_ITEM_VERBS[one.card_item]
    return "refunded" if one.reading.amount < 0 else "bought"


def _what_stays(one: Became) -> str:
    """Return the amount and the day an item that stays is recorded at.

    An envelope's purchases are items of their own, so it has only the day it closed.
    """
    if one.reading is not None:
        return f"{money_text(one.reading.amount)}, {day_with_year_if_not_this(one.reading.day)}"
    closed_on = one.item.plan.closed_on
    return "" if closed_on is None else f"closed {day_with_year_if_not_this(closed_on)}"


def _what_the_bank_says(one: Became) -> str:
    """Return what the bank's line says of an item where that is not what he entered.

    Args:
        one: An item that goes back.
    """
    item, now = one.item, one.reading
    was = item.matched.reading
    if was == now:
        return "The same amount and day as the bank's line."
    bank_day, own_day = (
        (was.day, now.day) if item.purchase_id is None else (was.posted_on, now.posted_on)
    )
    day = None if bank_day == own_day else day_with_year_if_not_this(bank_day)
    amount = None if was.amount == now.amount else money_text(was.amount)
    if amount is not None and item.matched.shares_it:
        said = f"Its share of the bank's line is {amount}{'' if day is None else f', on {day}'}."
    else:
        told = " on ".join(word for word in (amount, day) if word is not None)
        if not told:
            # A purchase whose posting day he gave rightly, and whose line came before
            # the day he said he bought it.
            told = f"it was {_verb(one)} {day_with_year_if_not_this(was.day)}"
        said = f"The bank's line says {told}."
    return f"Not posted yet. {said}" if item.purchase_id is not None and own_day is None else said


def _imports_that_stay(imports: int, day: str) -> str:
    """Return the sentence for the imports that showed a removed line.

    Args:
        imports: How many showed it.
        day: The line's day, in words.
    """
    if imports == 1:
        return (
            f"The import that shows this line stays, one line shorter, and no longer covers "
            f"{day} until you import a file that does."
        )
    none_covers = "neither covers" if imports == 2 else "none of them covers"
    return (
        f"The {imports} imports that show this line stay, one line shorter, and {none_covers} "
        f"{day} until you import a file that does."
    )


def _checked_balances_go(which: str) -> str:
    """Return the sentence for the balances a removal releases, *which* naming them."""
    return (
        f"It also releases {which}, so the account has no checked balance from them until a "
        f"later import places one."
    )


def _line_shown(line: FreedLine) -> LineShown:
    """Return one bank line as the question shows it."""
    return LineShown(
        day_with_year_if_not_this(line.posted_on), money_text(line.amount), line.description,
    )


def _count(many: int, one: str, several: str | None = None) -> str:
    """Return ``1 bank line``, ``2 bank lines``: *several* where an ``s`` does not make it."""
    return f"{many} {one if many == 1 else several or f'{one}s'}"


def _short(name: str) -> str:
    """Return *name*, cut where a receipt has no room for the whole of it."""
    if len(name) <= _NAME_IN_A_RECEIPT:
        return name
    return f"{name[:_NAME_IN_A_RECEIPT].rstrip()}..."


def _possessive(name: str) -> str:
    """Return ``Checking's``, ``Savings'``."""
    return f"{name}'" if name.endswith("s") else f"{name}'s"
