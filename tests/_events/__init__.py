"""Money that moved, as a test builds it and checks it: in the event model's words.

A test that means "$40.00 left checking on Jan 5" says so through this package and names no
table or column, so it stays as it is when they change.
The words are in :mod:`._values`, and how the tables are read into them in :mod:`._read`.
The acts that make money move are in :mod:`._acts`, each through the app's own door.

A test whose subject IS a column, a constraint or a migration names it, as before.
"""

from ._acts import (
    bought,
    entered_at,
    in_balance,
    matched,
    numbered,
    paid,
    paid_in_part,
    planted,
    reopened,
    shown,
    taken_back,
    transferred,
    unmatched,
)
from ._read import (
    all_events,
    all_made,
    event,
    event_of,
    events_of,
    made_by,
    match_on,
    matches,
    payment_of,
    payments_of,
    purchases_of,
    share_for,
    side_on,
    takes_the_rest,
    undone_by,
)
from ._values import (
    BankDay,
    Event,
    HowKnown,
    Kind,
    Made,
    Match,
    Plan,
    Record,
    Share,
    Side,
    WrongDay,
)

__all__ = [
    "BankDay",
    "Event",
    "HowKnown",
    "Kind",
    "Made",
    "Match",
    "Plan",
    "Record",
    "Share",
    "Side",
    "WrongDay",
    "all_events",
    "all_made",
    "bought",
    "entered_at",
    "event",
    "event_of",
    "events_of",
    "in_balance",
    "made_by",
    "match_on",
    "matched",
    "matches",
    "numbered",
    "paid",
    "paid_in_part",
    "payment_of",
    "payments_of",
    "planted",
    "purchases_of",
    "reopened",
    "share_for",
    "shown",
    "side_on",
    "taken_back",
    "takes_the_rest",
    "transferred",
    "undone_by",
    "unmatched",
]
