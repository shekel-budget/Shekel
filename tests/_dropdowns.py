"""The reader of the dropdowns a run of HTML draws: a select's lines, or a Bootstrap menu's.

Read by the two tests that hold every dropdown of names A to Z (step#6377):
``tests/test_arch/test_every_dropdown_is_drawn_a_to_z.py``, which hands it a template laid flat,
and ``tests/test_routes/test_every_dropdown_reads_a_to_z.py``, which hands it a rendered page.
:mod:`tests._form_controls` reads what a whole form POSTS; this reads what a dropdown SHOWS, its
lines in the order they are drawn, whichever form or menu it stands in.
"""

from dataclasses import dataclass, field
from html.parser import HTMLParser


@dataclass
class Line:
    """One line of a dropdown.

    Attributes:
        attributes: The tag's attributes, ``value`` and ``selected`` among them.
        group: The label of the ``<optgroup>`` it stands in, or ``None``.
        text: The words it shows, their white space collapsed.
    """

    attributes: "dict[str, str | None]"
    group: "str | None"
    text: str = ""


@dataclass
class Dropdown:
    """One dropdown: a ``<select>``, or a menu of links or buttons.

    Attributes:
        tag: The tag that opens it, ``select`` or the menu's own.
        attributes: That tag's attributes.
        lines: Its lines, in the order they are drawn.
    """

    tag: str
    attributes: "dict[str, str | None]"
    lines: "list[Line]" = field(default_factory=list)

    @property
    def is_menu(self) -> bool:
        """Whether its lines are links or buttons, which a form never posts."""
        return self.tag != "select"

    @property
    def name(self) -> "str | None":
        """What it posts under, else its id, else what a screen reader calls it."""
        named = (self.attributes.get(key) for key in ("name", "id", "aria-label"))
        return next((name for name in named if name), None)

    @property
    def words(self) -> "list[str]":
        """The words of each line, in order."""
        return [line.text for line in self.lines]

    @property
    def opens_on(self) -> "str | None":
        """The words of the line shown, and posted, before anyone touches it.

        A browser takes the last line marked ``selected``, else the first that is not disabled.
        """
        chosen = [line for line in self.lines if "selected" in line.attributes]
        if chosen:
            return chosen[-1].text
        offered = [line for line in self.lines if "disabled" not in line.attributes]
        return offered[0].text if offered else None


class DropdownReader(HTMLParser):
    """Every dropdown of the HTML it is fed.

    Attributes:
        dropdowns: The dropdowns, in document order.
        strays: Lines drawn outside any dropdown, as a macro of lines alone draws them.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.dropdowns: "list[Dropdown]" = []
        self.strays: "list[Line]" = []
        self._open: "Dropdown | None" = None
        self._group: "str | None" = None
        self._line: "Line | None" = None
        self._line_tag = ""

    def handle_starttag(self, tag: str, attrs: "list[tuple[str, str | None]]") -> None:
        """Open a dropdown, a group of lines, or a line."""
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "select" or "dropdown-menu" in classes:
            self._open = Dropdown(tag, attributes)
            self.dropdowns.append(self._open)
        elif tag == "optgroup":
            self._group = attributes.get("label")
        elif tag == "option" or "dropdown-item" in classes:
            self._line, self._line_tag = Line(attributes, self._group), tag
            (self.strays if self._open is None else self._open.lines).append(self._line)

    def handle_data(self, data: str) -> None:
        """Add to the open line's words."""
        if self._line is not None:
            self._line.text += data

    def handle_endtag(self, tag: str) -> None:
        """Close the line, the group or the dropdown *tag* opened."""
        if self._line is not None and tag == self._line_tag:
            self._line.text = " ".join(self._line.text.split())
            self._line = None
        elif tag == "optgroup":
            self._group = None
        elif self._open is not None and tag == self._open.tag:
            self._open = None


def read_dropdowns(html: str) -> DropdownReader:
    """Return the reader fed the whole of *html*."""
    reader = DropdownReader()
    reader.feed(html)
    reader.close()
    return reader


__all__ = ["Dropdown", "DropdownReader", "Line", "read_dropdowns"]
