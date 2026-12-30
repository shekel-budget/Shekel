"""The page "Can I afford it?" as its owner has it (step#7085).

:class:`AffordPage` opens it, reads what it says as a browser shows it, and sends its form as
the form is drawn: with Check, or with the button on the Unplanned line.
"""

import json
import re
from html import unescape

from tests._form_controls import FormControls

#: Where the form sends itself, and the answer the browser scrolls to.
_ACTION = "/afford#afford-answer"


class _AskForm(FormControls):
    """The page's form, and its two buttons.

    Attributes:
        sends: Whether it has Check, a button that sends the form and adds nothing to it.
        button: What the button on the Unplanned line is drawn with, which posts its name and
            value only when it is pressed; ``None`` where that line has none.
    """

    def __init__(self):
        """Read the form the page sends to itself."""
        super().__init__(_ACTION)
        self.sends = False
        self.button = None

    def handle_starttag(self, tag, attrs):
        """Keep each button that sends the form apart from what every press sends."""
        attributes = dict(attrs)
        if self._inside and tag == "button" and attributes.get("type", "submit") == "submit":
            if "name" in attributes:
                self.button = attributes
            else:
                self.sends = True
            return
        super().handle_starttag(tag, attrs)


def shown(html):
    """What *html* says, its tags and entities read as a browser does."""
    return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())


class AffordPage:
    """The page as a browser holds it.

    Attributes:
        status: What the last request answered.
        html: What the browser holds now.
    """

    def __init__(self, client, **said):
        """Open the page at an address that says *said*."""
        self._client = client
        self._get(said)

    def _get(self, said):
        """Ask for the page at an address that says *said*."""
        response = self._client.get("/afford", query_string=said)
        self.status = response.status_code
        self.html = response.get_data(as_text=True)

    @property
    def says(self):
        """The page's own words, the menu left out."""
        return shown(self.html.split('<div class="afford">')[1].split("</main>")[0])

    @property
    def answer(self):
        """The words of the answer, or ``None`` where the page gives none."""
        if 'id="afford-answer"' not in self.html:
            return None
        return shown(self.html.split('id="afford-answer"')[1].split("</section>")[0].split(
            ">", 1,
        )[1])

    @property
    def chart(self):
        """The chart's lines, as its script reads them."""
        return json.loads(unescape(re.search(r"data-chart='([^']*)'", self.html).group(1)))

    @property
    def chips(self):
        """The figures beside the answer: how each is coloured, by what it is called."""
        return dict(
            (label, colour) for colour, label in re.findall(
                r'<div class="pulse-chip ?([^"]*)">\s*<div class="pulse-chip__label">([^<]*)<',
                self.html,
            )
        )

    @property
    def form(self):
        """The form as it is drawn now."""
        reader = _AskForm()
        reader.feed(self.html)
        return reader

    @property
    def boxes(self):
        """What the form sends with nothing typed: each box's value by its name."""
        return {name: value for name, (value,) in self.form.controls.items()}

    def check(self, **typed):
        """Type *typed* over what the form was drawn with and press Check."""
        assert self.form.sends, "the form has no button that sends it"
        self._get({**self.boxes, **typed})
        return self

    def switch(self, **typed):
        """Type *typed* and press the button on the Unplanned line."""
        button = self.form.button
        self._get({**self.boxes, **typed, button["name"]: button["value"]})
        return self
