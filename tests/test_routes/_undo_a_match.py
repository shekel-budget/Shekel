"""Undo of a match pressed on the Reconcile page, what its question says, and its receipt."""

from app.extensions import db
from app.utils.dates import day_with_year_if_not_this
from tests._events import undone_by
from tests._plans import day_of
from tests._undo_question import ask, press

BACK = "Back to what you entered"
UNPAID = "Unpaid again"
REMOVED = "Removed"
STAYS = "Stays, and still counts"

#: What the page says of an item that goes back as the bank's line already had it.
THE_SAME = "The same amount and day as the bank's line."


def reconcile_url(account_id):
    """The address of *account_id*'s Reconcile page."""
    return f"/accounts/{account_id}/statements/reconcile"


def release_url(account_id, show_all=False):
    """Where Undo is sent from *account_id*'s page.

    Args:
        account_id: The account.
        show_all: Whether it was pressed on *Everything you've answered*.
    """
    return f"{reconcile_url(account_id)}/release{'?all=1' if show_all else ''}"


def said_day(seed_user, after=0):
    """The day *after* the paycheck's first, as the page writes it."""
    return day_with_year_if_not_this(day_of(seed_user, after))


def ask_to_undo(client, match, **how):
    """Commit what the case staged, press Undo on *match*, and return the question.

    Args:
        client: The signed-in client.
        match: The match.
        **how: As :func:`tests._undo_question.ask`'s ``dialog``.
    """
    db.session.commit()
    return ask(client, release_url(match.account_id), match_id=undone_by(match), **how)


def told_by(client, asked):
    """Press *asked*'s button and return the one message it leaves: ``(category, words)``.

    One left by an earlier press, on a page nobody has opened, is dropped first.
    """
    with client.session_transaction() as kept:
        kept.pop("_flashes", None)
    press(client, asked, follow=False)
    with client.session_transaction() as kept:
        [said] = kept.pop("_flashes")
    return said
