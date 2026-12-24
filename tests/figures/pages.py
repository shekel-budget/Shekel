"""Every amount on every page, in order: ``page/<path>``, as it opens, or ``page/<path>/<window>``.

A figure is one page: every amount it says, in the order it says them, or ``no amount``.  Where a
page is answered with anything else the figure is the answer, ``answered 404``.  Which pages are
read, and what each is called, is :mod:`.addresses`.

**Which window a page opens on** is a figure of its own, ``page/<path>/opens-on``, since two
windows can say the same amounts: every window of it that is the same page as it is with nothing
chosen, or ``none of its windows``.  The whole of each page is compared, and one version draws
both, so no wording and no style is a difference.  Where a page is not asked for in what it
opens on, as the grid is by its whole schedule alone, its amounts have to show it.

**An amount** is a number with a dollar sign or a decimal point, and with no percent sign or
letter after it.  It is looked for in the page's text, in what a control holds, in the words read
aloud, shown on a hover or asked before an act, and in ``data-`` attributes, where the charts keep
theirs.  An attribute does not say which of its numbers are money, so a rate typed in a box and
the length of a bar are read as well.

Each page is asked for as htmx asks: many answer their amounts to nothing else, and none says less
to it than to a browser (1,306 addresses of a production copy, 2026-12-23).
"""

import re
from collections.abc import Iterator
from decimal import Decimal
from itertools import groupby
from operator import attrgetter

from flask.testing import FlaskClient

from app.services.balance_at import BalanceContext
from tests.figures.addresses import addresses
from tests.figures.names import BETWEEN, NothingMeasured, figures_text
from tests.figures.owners import Owner, on_its_own
from tests.figures.page import Element, parsed
from tests.manual.forged_sign_in import signed_in_client

_AS_HTMX = {"HX-Request": "true"}
_ANSWERED = 200
_SERVER_ERROR = 500

#: What names the figure of the window a page opened on, and what one that matches none reads.
_OPENS_ON, _ON_NONE = "opens-on", "none of its windows"
#: Where a browser's session keeps what an answer that drew no page left to say on the next.
_WAITING = "_flashes"
#: What the token that guards a page's forms is called, in its head and in each form, and the
#: attribute that holds it.  It says the second it was made in, so two requests can hold two.
_TOKENS = {"csrf-token": "content", "csrf_token": "value"}

#: The attributes, beside every ``data-`` one, whose words can hold an amount.
_WORDS = frozenset({"value", "aria-label", "title", "placeholder", "hx-confirm"})
#: A number, with the sign and the dollar sign before it.  What follows is looked at once the
#: whole number is taken (``(?>``), so ``$9.9M`` is not read as ``$9``.
_NUMBER = re.compile(
    r"(?<![\d.])(?P<sign>-?)(?P<dollar>\$?)(?P<digits>(?>\d+(?:,\d{3})*(?:\.\d+)?))(?![%\w])"
)


def read(owner: Owner) -> "Iterator[tuple[tuple, str]]":
    """Yield what every page says, each asked by whoever's page it is, and what it opened on.

    Raises:
        NothingMeasured: A page answered with a server error, or its elements do not nest.
    """
    app = owner.client.application
    browsers = {owner.user_id: owner.client}
    every = addresses(app, BalanceContext.build(owner.user_id))
    for page, (as_it_opens, *windows) in groupby(every, key=attrgetter("page")):
        if as_it_opens.asked_by not in browsers:
            browsers[as_it_opens.asked_by] = on_its_own(
                signed_in_client, app, as_it_opens.asked_by,
            )
        browser = browsers[as_it_opens.asked_by]
        opened, opened_on = _answer_at(browser, as_it_opens.url), []
        yield as_it_opens.name, _said(opened)
        for address in windows:
            answer = _answer_at(browser, address.url)
            yield address.name, _said(answer)
            if answer == opened:
                opened_on.append(address.window)
        if windows and isinstance(opened, Element):
            yield (*page, _OPENS_ON), BETWEEN.join(opened_on) or _ON_NONE


def _answer_at(browser: FlaskClient, url: str) -> "Element | str":
    """Return the page at *url* without its token, or the words for an answer that is no page.

    What an earlier address left to say is dropped first, so no page rests on the one before it.
    """
    on_its_own(_drop_what_waits, browser)
    answer = on_its_own(browser.get, url, headers=_AS_HTMX)
    if answer.status_code >= _SERVER_ERROR:
        raise NothingMeasured(f"{url} answered {answer.status_code}")
    if answer.status_code != _ANSWERED:
        return f"answered {answer.status_code}"
    page = parsed(answer.get_data(as_text=True))
    _drop_tokens(page)
    return page


def _drop_what_waits(browser: FlaskClient) -> None:
    """Take every message that waits for the next page out of *browser*'s session."""
    with browser.session_transaction() as session:
        session.pop(_WAITING, None)


def _drop_tokens(element: Element) -> None:
    """Take the token out of every element inside *element*."""
    for child in element.children:
        child.attributes.pop(_TOKENS.get(child.attributes.get("name")), None)
        _drop_tokens(child)


def _said(answer: "Element | str") -> str:
    """Return the figure of one answer: a page's amounts, or the words of what is no page."""
    if isinstance(answer, str):
        return answer
    return figures_text(amounts_on(answer)) or "no amount"


def amounts_on(page: Element) -> "Iterator[Decimal]":
    """Yield every amount *page* says, in order, an element's attributes before what it holds."""
    for words in _words_of(page):
        for number in _NUMBER.finditer(words):
            if number["dollar"] or "." in number["digits"]:
                yield Decimal(number["sign"] + number["digits"].replace(",", ""))


def _words_of(element: Element) -> "Iterator[str]":
    """Yield each piece of text an amount can be in."""
    for name, words in element.attributes.items():
        if words and (name in _WORDS or name.startswith("data-")):
            yield words
    for held in element.held:
        if isinstance(held, Element):
            yield from _words_of(held)
        else:
            yield held
