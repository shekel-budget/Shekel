"""The Undo button of a paid item's page, read off the page and pressed as a browser presses it.

step#6229, ruling#6495: a paid transaction's and a paid transfer's page each
draw one button that takes the payment back, Undo payment, Undo deposit or
Reopen.  What it posts is its own ``hx-vals`` and nothing else, so a test reads
those off the page rather than writing a payload the page may not send.
"""

import html as html_lib
import json
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class UndoButton:
    """One Undo button as its page draws it.

    Attributes:
        words: What the button says.
        question: What its dialog asks before the press goes ahead.
        action: The URL it posts to.
        values: What it posts, its ``hx-vals``.
        target: The element its answer is swapped into.
    """

    words: str
    question: str
    action: str
    values: dict[str, str]
    target: str

    def press(self, client):
        """Post what the button posts; return the answer."""
        return client.post(self.action, data=self.values)


def undo_button(html):
    """Return the page's :class:`UndoButton`, or ``None`` when it draws none.

    Args:
        html: The page of a transaction or a transfer.

    Returns:
        The button.  A page drawing two, or one inside a form (whose controls
        htmx would post beside it), fails here.
    """
    found = list(re.finditer(
        r'<button(?P<tag>[^>]*hx-post="[^"]*/undo-payment"[^>]*)>(?P<words>.*?)</button>',
        html, re.S,
    ))
    assert len(found) < 2, "a paid item's page draws one Undo button"
    if not found:
        return None
    (button,) = found
    before = html[:button.start()]
    assert before.count("<form") == before.count("</form>"), (
        "inside a form htmx would post the form's controls beside the button's own"
    )

    def attribute(name, quote='"'):
        """The value of the button's *name* attribute, as a browser reads it."""
        return html_lib.unescape(re.search(
            f"{name}={quote}([^{quote}]*){quote}", button["tag"],
        ).group(1))

    return UndoButton(
        words=" ".join(re.sub(r"<[^>]*>", "", button["words"]).split()),
        question=attribute("hx-confirm"),
        action=attribute("hx-post"),
        values=json.loads(attribute("hx-vals", "'")),
        target=attribute("hx-target"),
    )


def said(html):
    """Return *html* as the prose a reader sees: no tags, one space between words."""
    return " ".join(html_lib.unescape(re.sub(r"<[^>]*>", " ", html)).split())
