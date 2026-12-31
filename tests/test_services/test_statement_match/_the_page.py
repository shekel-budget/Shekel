"""The Reconcile page as its producer builds it, and one line of it."""

from app.services.statement_match._came_back import FormEcho
from app.services.statement_match._page import reconcile_page
from app.services.statement_match._waiting import waiting_lines
from app.services.statement_match import review_set
from tests._review_pass import a_scope


def the_page(seed_user, account=None, agreement=None, **more):
    """Return the whole page of an account, the seeded checking one by default.

    Args:
        seed_user: The seeded user bundle.
        account: Whose statement.
        agreement: The bank and Shekel day by day, or ``None`` for no import that says a
            balance.
        **more: What :func:`~app.services.statement_match._page.reconcile_page` takes by name.
    """
    return reconcile_page(a_scope(seed_user, account), agreement, **more)


def waiting(seed_user, account=None, echo=FormEcho()):
    """Return the lines with no answer yet, in their lists."""
    scope = a_scope(seed_user, account)
    return waiting_lines(scope, review_set(scope), echo)


def only_line(seed_user, account=None, echo=FormEcho()):
    """Return the one line with no answer yet, failing where there are more or none."""
    (line,) = waiting(seed_user, account, echo).lines
    return line


def ids(lines):
    """Return the bank line ids of *lines*, in order."""
    return [one.line.line_id for one in lines]
