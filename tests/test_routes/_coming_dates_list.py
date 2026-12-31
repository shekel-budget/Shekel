"""The list of what is due next, read off the fragment an edit page fetches.

Step#5216, its task#5690.  ``recurrence_form.js`` asks the definition's coming-dates route
with what the browser would post from the recurrence rows and the accounts, and puts the
answer in the page.  :func:`listed_by` does the same from the rendered form, so a case
grades the list its owner sees.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from html.parser import HTMLParser

from tests._definition_edits import edit_door
from tests._statement_forms import form_fields

#: The form's fields the script leaves out of its question.
_NOT_ASKED = frozenset({
    "csrf_token", "version_id", "name", "amount", "category_id",
    "transaction_type_id", "companion_visible",
})


@dataclass
class ListedDate:
    """One line of the list.

    Attributes:
        due_now: The day under "Due now", or ``None`` where it says "nothing".  On a list
            that changes nothing, which shows one date, that date.
        due_after: The day under "After you save", or ``None`` where it says "no longer due",
            or "no change" of nothing.
        paycheck: The first day of the paycheck it names, or ``None`` for "no paycheck yet".
        dot: The place its dot posts, or ``None`` where it has none.
        moves_on: The day it says the money "comes out" or "comes in", or ``None`` where it
            says nothing of it.
    """

    due_now: date | None
    due_after: date | None
    paycheck: date | None
    dot: int | None = None
    moves_on: date | None = None


@dataclass
class Listing:
    """What the fragment says.

    Attributes:
        dates: Its lines, the folded ones among them, in order.
        dots: The places a dot offers, in order.
        marked: The places whose dot is marked.
        title: The line above the list.
        refusal: Why the save would be refused, or ``None``.
        fold: The line a long list folds its middle under, or ``None``.
        text: Everything the fragment says.
    """

    dates: list[ListedDate] = field(default_factory=list)
    dots: list[int] = field(default_factory=list)
    marked: list[int] = field(default_factory=list)
    title: str | None = None
    refusal: str | None = None
    fold: str | None = None
    text: str = ""

    @property
    def still_due(self) -> list[ListedDate]:
        """Its lines but those with nothing due once saved, "no longer due" ones."""
        return [one for one in self.dates if one.due_after is not None]


class _Reader(HTMLParser):
    """Gather each classed element's words, line by line, and the dots."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[dict[str, str]] = []
        self.words: dict[str, str] = {}
        self.dots: list[dict[str, str | None]] = []
        self.text = ""
        self._open: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag, attrs):
        """Open an element, a line where it is one."""
        attributes = dict(attrs)
        if tag == "input":
            self.dots.append(attributes)
            self.lines[-1]["dot"] = attributes["value"]
            return
        classes = (attributes.get("class") or "").split()
        if "coming-dates__row" in classes and "coming-dates__row--head" not in classes:
            self.lines.append({})
        self._open.append((tag, " ".join(classes) or tag))

    def handle_endtag(self, tag):
        """Close the element."""
        assert self._open.pop()[0] == tag

    def handle_data(self, data):
        """Give the words to every element they are inside."""
        self.text += data
        for _tag, name in self._open:
            self.words[name] = self.words.get(name, "") + data
        if self.lines and self._open:
            innermost = self._open[-1][1].split()[0]
            self.lines[-1][innermost] = self.lines[-1].get(innermost, "") + data


def _day(words: str) -> date:
    """Return the date *words* write (``Mar 20, 2026``)."""
    return datetime.strptime(words.strip(), "%b %d, %Y").date()


def _day_near(words: str | None, due: date) -> date | None:
    """Return the day *words* write with no year (``comes out Fri, Feb 27``), nearest *due*."""
    if words is None:
        return None
    said = words.split(maxsplit=2)[2]
    days = [due + timedelta(days=apart) for apart in range(-7, 8)]
    (day,) = [day for day in days if f"{day:%a, %b %-d}" == said]
    return day


def listing_of(fragment: str) -> Listing:
    """Return what *fragment* says.

    A paycheck is written without its year, and read in the year of the date beside it.
    """
    reader = _Reader()
    reader.feed(fragment)
    listing = Listing(
        dots=[int(dot["value"]) for dot in reader.dots],
        marked=[int(dot["value"]) for dot in reader.dots if "checked" in dot],
        title=_squeezed(reader.words.get("coming-dates__title")),
        refusal=_squeezed(reader.words.get("small text-danger")),
        fold=_squeezed(reader.words.get("summary")),
        text=_squeezed(reader.text) or "",
    )
    assert all(dot["name"] == "next_due_taken_by" for dot in reader.dots)
    for line in reader.lines:
        after = line["coming-dates__after"].strip()
        now = line.get("coming-dates__now", after).strip()
        now = None if now == "nothing" else _day(now)
        dot = int(line["dot"]) if "dot" in line else None
        if after == "no longer due" or (now is None and after == "no change"):
            assert "coming-dates__paycheck" not in line
            listing.dates.append(ListedDate(now, None, None, dot))
            continue
        after = now if after == "no change" else _day(after)
        paycheck = line["coming-dates__paycheck"].strip()
        listing.dates.append(ListedDate(
            now, after,
            None if paycheck == "no paycheck yet"
            else _day(f"{paycheck.removesuffix(' paycheck')}, {after.year}"),
            dot, _day_near(line.get("coming-dates__moves"), after),
        ))
    return listing


def _squeezed(words: str | None) -> str | None:
    """Return *words* on one line, or ``None``."""
    return None if words is None else " ".join(words.split())


def asked_of(client, definition, **typed) -> dict[str, str]:
    """Return the question the edit page asks for its list, *typed* over what it renders."""
    page = client.get(f"{edit_door(definition)}/edit").data.decode()
    assert f'data-coming-dates-url="{edit_door(definition)}/coming-dates"' in page
    return {
        name: value for name, value in form_fields(page, edit_door(definition))
        if name not in _NOT_ASKED
    } | {name: value for name, value in typed.items() if name not in _NOT_ASKED}


def listed_by(client, definition, **typed) -> Listing:
    """Return the list the edit page shows with *typed* over what it renders."""
    response = client.get(
        f"{edit_door(definition)}/coming-dates",
        query_string=asked_of(client, definition, **typed),
    )
    assert response.status_code == 200, response.data[:400]
    return listing_of(response.data.decode())
