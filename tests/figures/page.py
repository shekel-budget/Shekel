"""A rendered page as a tree of its elements, for a family that reads what a page says.

The standard library's parser only: the reader runs under production's packages, which hold no
other.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser

from tests.figures.names import NothingMeasured

#: The elements HTML never closes.
_VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
    "track", "wbr",
})


@dataclass
class Element:
    """One element: its tag, its attributes, and what it holds, elements and text in order."""

    tag: str
    attributes: "dict[str, str | None]" = field(default_factory=dict)
    held: "list[Element | str]" = field(default_factory=list)

    @property
    def classes(self) -> "set[str]":
        """The element's CSS classes."""
        return set((self.attributes.get("class") or "").split())

    @property
    def children(self) -> "list[Element]":
        """The elements directly inside this one."""
        return [held for held in self.held if isinstance(held, Element)]

    def inside(self, css_class: str) -> "Iterator[Element]":
        """Yield every element at any depth inside this one with *css_class*, in page order."""
        for child in self.children:
            if css_class in child.classes:
                yield child
            yield from child.inside(css_class)

    def text(self) -> str:
        """Return all the text inside, each run of white space one space."""
        return " ".join("".join(self.texts()).split())

    def texts(self) -> "Iterator[str]":
        """Yield each piece of text inside as the page writes it, in page order."""
        for held in self.held:
            if isinstance(held, Element):
                yield from held.texts()
            else:
                yield held


class _Builder(HTMLParser):
    """Build the tree of one page, refusing one whose elements do not nest."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = Element("page")
        self._open = [self.page]

    def handle_starttag(self, tag: str, attrs: "list[tuple[str, str | None]]") -> None:
        """Put the element in the one open now, and open it unless HTML never closes it."""
        element = Element(tag, dict(attrs))
        self._open[-1].held.append(element)
        if tag not in _VOID:
            self._open.append(element)

    def handle_endtag(self, tag: str) -> None:
        """Close the open element, which *tag* must name."""
        if tag in _VOID:
            return
        if self._open[-1].tag != tag:
            raise NothingMeasured(
                f"</{tag}> closes <{self._open[-1].tag}> at {self.getpos()}, so what is in "
                "which element cannot be told"
            )
        self._open.pop()

    def handle_data(self, data: str) -> None:
        """Put the text in the element open now."""
        self._open[-1].held.append(data)


def parsed(html: str) -> Element:
    """Return *html* as one element holding the whole page.

    Raises:
        NothingMeasured: An element is closed inside another it does not hold.
    """
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.page
