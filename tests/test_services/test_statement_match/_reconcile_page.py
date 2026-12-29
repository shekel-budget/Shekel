"""The Reconcile page as its producer builds it, one tab at a time, and the cards on it."""

from app.services.statement_match import reconcile_page, REGISTER_LIMIT
from tests._review_pass import a_scope


#: What SECU files a card payment under, which ruling **R-GJ** reads: a
#: merchant a source files as paying an account the owner holds.
CARD_PAYMENT = "Financial Services/Credit Card Payment"


def a_tab(seed_user, tab, agreement=None, limit=REGISTER_LIMIT, *, account=None):
    """Return the Reconcile page for one tab of an account.

    Args:
        seed_user: The seeded user bundle.
        tab: Which :class:`~app.services.statement_match.Tab`.
        agreement: The bank agreement, or ``None`` -- which is the state of an
            account no import has anchored, and the one most cases are in.
        limit: How many SETTLED acts a settled tab may render, or ``None`` for
            the whole record.  **It defaults to the SHIPPED bound** rather than
            to ``None``, so a case that says nothing about it grades the page
            the route actually renders.
        account: Whose statement; the seeded checking account's by default.

    Returns:
        The page.
    """
    return reconcile_page(a_scope(seed_user, account), agreement, tab, limit)


def cards_on(page):
    """Return every card on a page, across its sections.

    Args:
        page: The page.

    Returns:
        The cards, in section order.
    """
    return [card for section in page.sections for card in section.cards]


def tab_counts(page):
    """Return the tab bar as a plain dict.

    Args:
        page: The page.

    Returns:
        A dict of :class:`~app.services.statement_match.Tab` to count.
    """
    return {count.tab: count.count for count in page.counts}
