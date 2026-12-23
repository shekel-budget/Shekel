"""Money that moved, as a test builds it and checks it: in the event model's words.

A test that means "$40.00 left checking on Jan 5" says so through this package and names no
table or column, so the tables can be replaced (step#6237) while the test stays as it is.
The words are in :mod:`._values`, and how today's tables are read into them in :mod:`._read`.

A test whose subject IS a column, a constraint or a migration names it, as before.
"""

from ._read import (
    all_events,
    event,
    event_of,
    events_of,
    match_on,
    matches,
    payment_of,
    purchases_of,
    share_for,
    side_on,
)
from ._values import (
    BankDay,
    Event,
    HowKnown,
    Kind,
    Match,
    Plan,
    Record,
    Share,
    Side,
    WhoSaid,
    WrongDay,
)

__all__ = [
    "BankDay",
    "Event",
    "HowKnown",
    "Kind",
    "Match",
    "Plan",
    "Record",
    "Share",
    "Side",
    "WhoSaid",
    "WrongDay",
    "all_events",
    "event",
    "event_of",
    "events_of",
    "match_on",
    "matches",
    "payment_of",
    "purchases_of",
    "share_for",
    "side_on",
]
