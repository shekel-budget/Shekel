"""The Undo button of a paid item's page, read off the page and pressed as a browser presses it.

step#6229, ruling#6495: a paid transaction's and a paid transfer's page each
draw one button that takes the payment back, Undo payment, Undo deposit or
Reopen.  It is a press of the page's one form, so what it posts is every box the
page draws, beside its act; a test reads those off the page
(:func:`tests._form_controls.press`) rather than writing a payload the page may
not send.
"""

import html as html_lib
import re
from dataclasses import dataclass

from werkzeug.datastructures import MultiDict

from tests._form_controls import press


@dataclass(frozen=True)
class UndoButton:
    """One Undo button as its page draws it.

    Attributes:
        words: What the button says.
        question: What its dialog asks before the press goes ahead.
        action: The URL it sends its request to.
        values: What it posts: each box's value, or its every value where it
            posts more than one (a ticked box and its hidden "false").
        target: The element its answer is swapped into.
    """

    words: str
    question: str
    action: str
    values: dict[str, str | list[str]]
    target: str

    def press(self, client):
        """Send what the button sends; return the answer."""
        return client.patch(self.action, data=MultiDict(self.values))


def undo_button(html, **typed):
    """Return the page's :class:`UndoButton`, or ``None`` when it draws none.

    Args:
        html: The page of a transaction or a transfer.
        **typed: What a person put in each named box before pressing it.

    Returns:
        The button.  A page drawing two fails here.
    """
    found = re.findall(
        r'<button([^>]*name="act" value="undo"[^>]*)>(.*?)</button>', html, re.S,
    )
    assert len(found) < 2, "a paid item's page draws one Undo button"
    if not found:
        return None
    ((tag, inside),) = found

    def attribute(name):
        """The value of the button's *name* attribute, as a browser reads it."""
        return html_lib.unescape(re.search(f'{name}="([^"]*)"', tag).group(1))

    words = " ".join(re.sub(r"<[^>]*>", "", inside).split())
    asked = press(html, words, **typed)
    return UndoButton(
        words=words,
        question=attribute("hx-confirm"),
        action=asked.door,
        values={
            name: values[0] if len(values) == 1 else values
            for name, values in asked.posted.items()
        },
        target=attribute("hx-target"),
    )


def said(html):
    """Return *html* as the prose a reader sees: no tags, one space between words."""
    return " ".join(html_lib.unescape(re.sub(r"<[^>]*>", " ", html)).split())
