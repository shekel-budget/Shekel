"""Every amount on every page, in order: ``page/<path>``, as it opens, or ``page/<path>/<window>``.

A figure is one page: every amount it says, in the order it says them, or ``no amount``.  Where a
page is answered with anything else the figure is the answer, ``answered 404``.  Which pages are
read, and what each is called, is :mod:`.addresses`.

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

from flask.testing import FlaskClient

from app.services.balance_at import BalanceContext
from tests.figures.addresses import addresses
from tests.figures.names import NothingMeasured, figures_text
from tests.figures.owners import Owner, on_its_own
from tests.figures.page import Element, parsed
from tests.manual.forged_sign_in import signed_in_client

_AS_HTMX = {"HX-Request": "true"}
_ANSWERED = 200
_SERVER_ERROR = 500

#: The attributes, beside every ``data-`` one, whose words can hold an amount.
_WORDS = frozenset({"value", "aria-label", "title", "placeholder", "hx-confirm"})
#: A number, with the sign and the dollar sign before it.  What follows is looked at once the
#: whole number is taken (``(?>``), so ``$9.9M`` is not read as ``$9``.
_NUMBER = re.compile(
    r"(?<![\d.])(?P<sign>-?)(?P<dollar>\$?)(?P<digits>(?>\d+(?:,\d{3})*(?:\.\d+)?))(?![%\w])"
)


def read(owner: Owner) -> "Iterator[tuple[tuple, str]]":
    """Yield what every page says, each asked by whoever's page it is.

    Raises:
        NothingMeasured: A page answered with a server error, or its elements do not nest.
    """
    app = owner.client.application
    browsers = {owner.user_id: owner.client}
    for address in addresses(app, BalanceContext.build(owner.user_id)):
        if address.asked_by not in browsers:
            browsers[address.asked_by] = on_its_own(
                signed_in_client, app, address.asked_by,
            )
        yield address.name, _said_at(browsers[address.asked_by], address.url)


def _said_at(browser: FlaskClient, url: str) -> str:
    """Return the figure of the page at *url*."""
    answer = on_its_own(browser.get, url, headers=_AS_HTMX)
    if answer.status_code >= _SERVER_ERROR:
        raise NothingMeasured(f"{url} answered {answer.status_code}")
    if answer.status_code != _ANSWERED:
        return f"answered {answer.status_code}"
    return figures_text(amounts_on(parsed(answer.get_data(as_text=True)))) or "no amount"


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
