"""One message a press leaves for the page the browser draws next.

Most presses on a grid item have the page load again, so what they did is said on the page that
comes (:mod:`app.routes._act_said`, step#7758).

**It has a place of its own and is never flashed.**  A flash joins the list of what every other
door has to say, one to a sentence; this is one message with a button, and the newest takes the
place of the one before.
"""

from collections.abc import Mapping

from flask import session

#: Where the session keeps it.
_KEPT = "act_said"


def keep_for_the_next_page(said: Mapping[str, object]) -> None:
    """Keep *said* for the page drawn next, in place of any kept before.

    Args:
        said: What ``templates/_act_said.html`` draws, in values a session can hold.
    """
    session[_KEPT] = dict(said)


def said_before_this_page() -> dict[str, object] | None:
    """Return what the last press kept for the page now drawn, once, or ``None``.

    ``base.html`` asks it, so whichever page the browser goes to shows the message.
    """
    return session.pop(_KEPT, None)
