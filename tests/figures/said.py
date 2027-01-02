"""The amounts one page of a reading says, taken apart so that some of them can become others.

What a module of ``tests/figures/moves/`` works with where a figure it moves is drawn on pages:
which amount of a page is which is the module's to say, and this only keeps the page's order.
"""

import re
from collections.abc import Iterable, Iterator
from decimal import ROUND_HALF_EVEN, Decimal

from tests.figures.names import BETWEEN, figure_text

_DOLLARS = Decimal("1")
#: What a page with no amount on it reads as.
NO_AMOUNT = "no amount"
#: A number, with the sign and the dollar sign before it.  What follows is looked at once the
#: whole number is taken (``(?>``), so ``$9.9M`` is not read as ``$9``.
_NUMBER = re.compile(
    r"(?<![\d.])(?P<sign>-?)(?P<dollar>\$?)(?P<digits>(?>\d+(?:,\d{3})*(?:\.\d+)?))(?![%\w])"
)


def amounts_in(words: str) -> "Iterator[Decimal]":
    """Yield each amount *words* say, in order: a number with a dollar sign or a decimal point, and
    with no percent sign or letter after it."""
    for number in _NUMBER.finditer(words):
        if number["dollar"] or "." in number["digits"]:
            yield Decimal(number["sign"] + number["digits"].replace(",", ""))


def in_dollars(amount: "Decimal | str") -> str:
    """An amount as a page says it to the dollar."""
    return figure_text(Decimal(amount).quantize(_DOLLARS, rounding=ROUND_HALF_EVEN))


class Said:
    """One page's amounts, and what some of them become."""

    def __init__(self, text: str) -> None:
        """Take the page apart."""
        self.was = [] if text == NO_AMOUNT else text.split(BETWEEN)
        self.now = [[amount] for amount in self.was]
        self._told = [False] * len(self.was)

    def put(self, at: int, *amounts: str) -> None:
        """Say *amounts*, one, none or several, where the page says its amount *at*."""
        self.now[at], self._told[at] = list(amounts), True

    def find(self, run: "list[str]", start: int = 0) -> "int | None":
        """Where from *start* the page says *run*, one amount after the other."""
        return next(
            (at for at in range(start, len(self.was) - len(run) + 1)
             if self.was[at] == run[0] and self.was[at:at + len(run)] == run), None,
        ) if run else None

    def run(self, was: "list[str]", now: "list[str]", start: int = 0) -> "int | None":
        """Say *now* in place of the first run of *was* from *start*, and return where it ends."""
        at = self.find(was, start)
        if at is None:
            return None
        for place in range(at, at + len(was)):
            self.put(place)
        self.now[at] = list(now)
        return at + len(was)

    def each(self, told: "dict[str, str]", start: int = 0) -> None:
        """Say what *told* has for every amount from *start* not told of yet."""
        for at in range(start, len(self.was)):
            if not self._told[at] and self.was[at] in told:
                self.put(at, told[self.was[at]])

    def text(self) -> str:
        """The page as the reading writes it."""
        return BETWEEN.join(amount for said in self.now for amount in said) or NO_AMOUNT


def becomes(
    pairs: "Iterable[tuple[str, str]]", *, cents: bool = True, dollars: bool = True,
) -> "dict[str, str]":
    """What each amount of *pairs*, before and now, becomes as a page says it.

    The first of two that read alike is the one kept, and one that was nothing is left alone,
    since a page says nothing of many things.
    """
    told = {}
    for was, now in pairs:
        if "None" not in (was, now) and was != now and Decimal(was):
            if cents:
                told.setdefault(was, now)
            if dollars:
                told.setdefault(in_dollars(was), in_dollars(now))
    return told


def drawn_again(said: str, pairs: "Iterable[tuple[list[str], list[str]]]") -> str:
    """Return a page that says *said* with each run of amounts replaced, from its top to its end.

    Args:
        said: The page's amounts.
        pairs: The amounts it says and what it says in their place, in the page's order.  Where
            the first is empty the second is new, and follows what came before it; new ones ahead
            of everything else named go in front of the first that is.

    Raises:
        ValueError: The page does not say one of them after the one before it.
    """
    was, now, at, new = [] if said == NO_AMOUNT else said.split(BETWEEN), [], 0, []
    for run, instead in pairs:
        if not run and not at:
            new += instead
            continue
        begins = next(
            (place for place in range(at, len(was) - len(run) + 1)
             if was[place:place + len(run)] == run), None,
        )
        if begins is None:
            raise ValueError(f"the page does not say {run} after its first {at} amounts")
        now += [*was[at:begins], *new, *instead]
        at, new = begins + len(run), []
    return BETWEEN.join([*now, *new, *was[at:]]) or NO_AMOUNT
