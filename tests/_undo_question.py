"""Undo, Remove on a bank line and Delete on an import, pressed as the owner presses them.

Each press is answered with a question listing what will change (step#7253, ruling#7558), and the
question's own button does it.  Both are posted here as the page renders them: what a press sends
is read off the form, never composed.
"""

import re
from functools import cached_property
from html import unescape

_TAG = re.compile(r"<[^>]+>")
#: What marks a request as htmx's, which is answered with the dialog and not a page.
_HTMX = {"HX-Request": "true"}


class Asked:
    """One question as its page says it, a dialog's markup or a whole page's."""

    def __init__(self, body):
        """Read *body*, the markup, which must be a question or why there is none."""
        self.body = body
        assert self.title is not None, body[:2000]

    @cached_property
    def title(self):
        """Its heading."""
        found = re.search(r'<h[12] class="[^"]*text-break"[^>]*>(.*?)</h[12]>', self.body, re.S)
        return None if found is None else _words(found[1])

    @cached_property
    def lines(self):
        """``(day, amount, what the bank calls it)`` of each bank line it frees."""
        return [
            tuple(_words(part) for part in re.findall(
                r'<(?:span|div) class="(?:fw-semibold|font-mono|rec-raw font-mono)">(.*?)</',
                box, re.S,
            ))
            for box in re.findall(
                r'<div class="undo-line">(.*?</div>\s*<div.*?</div>)', self.body, re.S,
            )
        ]

    @cached_property
    def facts(self):
        """What it says before the list, a sentence a paragraph."""
        return [_words(one) for one in re.findall(r"<p>(.*?)</p>", self.body, re.S)]

    @cached_property
    def groups(self):
        """``{heading: [(name, amount, why)]}``, in the page's order.

        One that only counts the rest is ``("", "", the sentence)``.
        """
        return dict(
            (_words(re.search(r"<h3[^>]*>(.*?)</h3>", group, re.S)[1]), _rows(group))
            for group in re.findall(
                r'<section class="undo-group">(.*?)</section>', self.body, re.S,
            )
        )

    @cached_property
    def also(self):
        """What it says after the list."""
        return [
            _words(one)
            for one in re.findall(r'<p class="undo-also">(.*?)</p>', self.body, re.S)
        ]

    @cached_property
    def refusal(self):
        """Why there is no question, or ``None``."""
        found = re.search(r'<p class="mb-0">(\w+ is refused: .*?)</p>', self.body, re.S)
        return None if found is None else _words(found[1])

    @cached_property
    def _form(self):
        """``(where its button posts, the form's markup)``, or ``None`` where it has none."""
        return re.search(
            r'<form method="post" action="([^"]*)">((?:(?!</form>).)*name="asked".*?)</form>',
            self.body, re.S,
        )

    @cached_property
    def _button(self):
        """``(its button's classes, what it says)``, or ``None`` where it has none."""
        return None if self._form is None else re.search(
            r'<button type="submit" class="([^"]*)">(.*?)</button>', self._form[2], re.S,
        )

    @cached_property
    def action(self):
        """Where its button posts, ``None`` where there is none."""
        return None if self._form is None else unescape(self._form[1])

    @cached_property
    def form(self):
        """What its button posts."""
        return {} if self._form is None else {
            unescape(name): unescape(value) for name, value in re.findall(
                r'<input type="hidden" name="([^"]*)" value="([^"]*)">', self._form[2],
            )
        }

    @property
    def button(self):
        """What the button says, ``None`` where there is none."""
        return None if self._button is None else _words(self._button[2])

    @property
    def is_danger(self):
        """Whether the button is the red one."""
        return self._button is not None and "btn-danger" in self._button[1]


def ask(client, url, *, dialog=True, **about):
    """Press the button on the page and return the question it is answered with.

    Args:
        client: The signed-in client.
        url: Where the page's form posts.
        dialog: Whether scripting is on, so the answer is the dialog.
        **about: What the form names: ``match_id``, ``line_id`` or ``import_id``.
    """
    response = client.post(
        url, data={name: str(value) for name, value in about.items()},
        headers=_HTMX if dialog else {},
    )
    assert response.status_code == 200, (response.status_code, response.headers.get("Location"))
    return Asked(response.get_data(as_text=True))


def press(client, asked, *, follow=True):
    """Press the question's own button and return the answer.

    Args:
        client: The signed-in client.
        asked: The question, which may be out of date by now.
        follow: Whether to follow the redirect to the page it lands on.
    """
    assert asked.action is not None, f"there is no button to press: {asked.refusal}"
    return client.post(asked.action, data=asked.form, follow_redirects=follow)


def undo(client, url, *, follow=True, **about):
    """Press the button, then the question's: what the owner does to undo it.

    Args:
        client: The signed-in client.
        url: As :func:`ask`'s.
        follow: As :func:`press`'s.
        **about: As :func:`ask`'s.
    """
    return press(client, ask(client, url, **about), follow=follow)


def _rows(group):
    """Return each item under one heading: ``(name, amount, why)``."""
    rows = []
    for row in re.findall(r'<li class="undo-row">(.*?)</li>', group, re.S):
        parts = {
            kind: _words(text) for kind, text in re.findall(
                r'<span class="(undo-name|undo-amount font-mono|undo-why)">(.*?)</span>\s*'
                r'(?=<span class="undo-|\Z)',
                row, re.S,
            )
        }
        rows.append((
            parts.get("undo-name", ""), parts.get("undo-amount font-mono", ""),
            parts["undo-why"],
        ))
    return rows


def _words(markup):
    """Return what *markup* reads as."""
    return " ".join(unescape(_TAG.sub("", markup)).split())
