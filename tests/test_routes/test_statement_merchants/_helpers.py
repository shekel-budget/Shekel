"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_routes/test_statement_merchants.py``, moved verbatim by ``tools/split``.
"""

import re
from collections import namedtuple

from app.extensions import db
from app.models.merchant_rule import MerchantRule
from tests._ledger_rows import a_transaction
from tests._statement_rows import a_merchant
from tests.test_routes._statement_forms import rule_form_controls


#: What SECU files a card payment under, which ruling **R-GJ** reads.
_CARD_PAYMENT = "Financial Services/Credit Card Payment"


def _url(account_id, **args):
    """Return the merchants page's URL for *account_id*.

    Args:
        account_id: The account.
        **args: Query arguments (``show``, ``q``, ``edit``, ``all``).

    Returns:
        The URL.
    """
    query = "&".join(f"{name}={value}" for name, value in args.items())
    return (
        f"/accounts/{account_id}/statements/merchants"
        + (f"?{query}" if query else "")
    )


def _page(auth_client, account_id, **args):
    """Return the rendered merchants page, asserting it rendered."""
    response = auth_client.get(_url(account_id, **args))
    assert response.status_code == 200, (
        f"the page did not render: {response.status_code}"
    )
    return response.get_data(as_text=True)


def _the_groceries(seed_user):
    """A $500.00 Groceries envelope, for an answer to name."""
    return a_transaction(
        seed_user, name="Groceries", amount="500.00", is_envelope=True,
    )


def _opened(auth_client, seed_user, name="Walmart"):
    """The merchant *name*, nothing said of it yet, its row opened for an answer.

    Returns:
        ``(merchant, page, form)``: *form* is what a browser would send from the page as it
        stands, every control at the value it renders, and the token.
    """
    merchant = a_merchant(seed_user, name)
    db.session.commit()
    page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
    return merchant, page, {**rule_form_controls(page), "csrf_token": "x"}


#: One anchor of the filter bar: its href, and the count it prints.
#:
#: **The bar is READ rather than searched for by substring.**  A case asserting
#: ``">1<" in page`` is satisfied by any figure anywhere on the screen -- the
#: activity column prints counts too -- so it would pass over a bar that had
#: stopped being re-derived, which is the one thing those cases exist to catch.
_TAB = re.compile(
    r'<a class="rec-tab[^"]*"\s*\n?\s*href="([^"]+)"[^>]*>\s*'
    r"([^<]+?)\s*<span[^>]*>(\d+)</span>",
    re.MULTILINE,
)


#: The Edit/Change link on one row, as ``(href, merchant name)``.
_EDIT = re.compile(
    r'<a class="btn btn-sm btn-outline-secondary" href="([^"]+)">\s*'
    r"(?:Change|Answer)\s*<span[^>]*>\s*where ([^<]+?) goes",
    re.MULTILINE,
)


def _filters(page):
    """Return the filter bar as ``{label: (href, count)}``.

    Args:
        page: The rendered page, as text.

    Returns:
        Its three tabs.

    Raises:
        AssertionError: When the bar rendered no tabs at all -- an absence a
            dictionary comparison would report as a difference in counts.
    """
    found = {
        label: (href.replace("&amp;", "&"), int(count))
        for href, label, count in _TAB.findall(page)
    }
    assert found, "the page rendered no filter bar at all"
    return found


def _counts(page):
    """Return the filter bar's counts by label, for a before/after read."""
    return {label: count for label, (_, count) in _filters(page).items()}


def _edit_links(page):
    """Return ``{merchant name: href}`` for every row's Edit control."""
    return {
        merchant: href.replace("&amp;", "&")
        for href, merchant in _EDIT.findall(page)
    }


#: The SAVE form's own `action`, read off the page.
#:
#: **The address is part of what a browser submits, and hand-composing it is
#: how a defect ships green** (adversarial review 2026-08-31).  Three cases
#: here scraped the page's controls and then posted them to a URL built by
#: `_url(..., edit=...)` -- a URL the template never emits.  The save action
#: had no `edit`, so every real refusal re-rendered with the row CLOSED while
#: the case asserting it stayed open passed.  That is this arc's own "a route
#: test must post what the template emits" lesson, moved up one level from the
#: payload to the target.
_SAVE_FORM = re.compile(r'<form method="post"\s*\n?\s*action="([^"]+)"')


def _save_action(page):
    """Return the action of the save form the page rendered.

    Args:
        page: The rendered page, as text.

    Returns:
        The URL a browser would POST to, unescaped.

    Raises:
        AssertionError: When the page rendered no save form -- which is a
            different failure from posting to the wrong place, and one a
            missing-key error would report as something else.
    """
    found = _SAVE_FORM.search(page)
    assert found is not None, (
        "the page rendered no save form, so there is no action to post to"
    )
    return found.group(1).replace("&amp;", "&")


#: What one CLOSED row of the list states: its answer, and its activity.
_Row = namedtuple("_Row", "says lines last_seen")


#: A closed row, as the body renders it.  The answer cell's class varies with
#: whether the merchant is answered, so the pattern does not pin it.
_ROW = re.compile(
    r'<tr>\s*<td class="fw-semibold">([^<]+)</td>\s*'
    r'<td class="[^"]*">\s*(.*?)\s*</td>\s*'
    r'<td class="small[^"]*">\s*(.*?)\s*</td>',
    re.S,
)


#: The two figures the activity cell prints, in the order it prints them.
_FIGURE = re.compile(r'<span class="font-mono">([^<]+)</span>')


#: The SEARCH form, and every control inside it, IN DOCUMENT ORDER.
_SEARCH_FORM = re.compile(r'<form method="get"(.*?)</form>', re.S)


_CONTROL = re.compile(r'<input[^>]*?name="([^"]+)"[^>]*?value="([^"]*)"')


_SEARCH_CONTROL = re.compile(r'<input[^>]*?type="search"[^>]*?>', re.S)


def _search_url(page, account_id, term):
    """Return the URL a BROWSER would request when the search box is submitted.

    **A GET form serialises EVERY control it renders, in document order, and
    duplicates are preserved** -- which is the whole of the defect this exists
    to reproduce.  A case that hand-composes ``?q=<term>`` cannot see a second
    hidden control named ``q``, because the test client sends exactly what it
    is told; only building the query string the way the browser does makes the
    duplicate observable.

    Args:
        page: The rendered page carrying the search form.
        account_id: The account, for the URL's path.
        term: What the owner typed into the visible box.

    Returns:
        The URL, with repeated arguments repeated.

    Raises:
        AssertionError: When the page renders no search form.
    """
    found = _SEARCH_FORM.search(page)
    assert found is not None, "the page rendered no search form"
    inside = found.group(1)
    # The visible box submits what was TYPED, not what it was rendered with.
    typed = _SEARCH_CONTROL.sub(f'<input name="q" value="{term}">', inside)
    pairs = _CONTROL.findall(typed)
    query = "&".join(f"{name}={value}" for name, value in pairs)
    return f"/accounts/{account_id}/statements/merchants?{query}"


def _rows(page):
    """Return ``{merchant name: _Row}`` for every CLOSED row the page drew.

    **The row is read as a ROW.**  Asserting a substring against the whole page
    is what let two cases here pass on markup that meant something else: the
    UNANSWERED filter's label is the same string as an unanswered row's phrase,
    and the activity column prints numbers, so a page-wide search finds either
    from anywhere.  Reading the cells makes an assertion about a merchant an
    assertion about that merchant.

    Args:
        page: The rendered page, as text.

    Returns:
        One entry per closed row.  The OPEN row is absent -- it renders as a
        form spanning the whole row and has no cells of this shape, which is
        itself a fact worth reading (`_edit_links` is the closed-row set too).
    """
    found = {}
    for merchant, says, activity in _ROW.findall(page):
        figures = _FIGURE.findall(activity)
        found[merchant.strip()] = _Row(
            says=" ".join(says.split()),
            lines=figures[0] if figures else None,
            last_seen=figures[1] if len(figures) > 1 else None,
        )
    return found


def _rule_of(merchant_id):
    """Return the stored rule for *merchant_id*, or ``None``."""
    return (
        db.session.query(MerchantRule)
        .filter(MerchantRule.merchant_id == merchant_id)
        .one_or_none()
    )
