"""What a page says on a phone, and on a computer.

One template draws both, and Bootstrap's own classes hide a part of it at one size
(``d-md-none`` from 768px up, ``d-none d-md-inline`` below it), so a page's bare text says
both at once.
"""

from collections.abc import Iterator

from tests.figures.page import Element, parsed


def says_on_a_phone(html: str) -> str:
    """The words of *html* on a screen under 768px, each run of white space one space."""
    return _words(html, hidden_by="d-none")


def says_on_a_computer(html: str) -> str:
    """The words of *html* on a screen of 768px or more, each run of white space one space."""
    return _words(html, hidden_by="d-md-none")


def _words(html: str, hidden_by: str) -> str:
    """The text of *html* outside every element that is hidden, by *hidden_by* or outright."""
    return " ".join("".join(_shown(parsed(html), hidden_by)).split())


def _shown(element: Element, hidden_by: str) -> Iterator[str]:
    """Yield each piece of text *element* shows, in page order."""
    for held in element.held:
        if not isinstance(held, Element):
            yield held
        elif hidden_by not in held.classes and "hidden" not in held.attributes:
            yield from _shown(held, hidden_by)
