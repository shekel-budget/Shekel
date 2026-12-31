"""The short message after a press on a grid item, read and undone as a browser does.

What each act says, and which have an Undo, is graded in ``tests/test_routes/test_grid
/test_what_a_press_says.py``.
"""

import json
from typing import NamedTuple

from app.extensions import db
from tests._grid_reads import grid_page
from tests.figures.page import parsed

#: What a save's own bookkeeping moves, which no undo puts back.
_BOOKKEEPING = {"version_id", "updated_at"}


class Message(NamedTuple):
    """The short message: its words, and its Undo's attributes or ``None``."""

    says: str
    undo: dict | None


def stored():
    """Every stored fact but a save's own bookkeeping: each table's rows, by its name."""
    db.session.expire_all()
    return {
        table.fullname: db.session.execute(
            db.select(*(
                column for column in table.columns if column.name not in _BOOKKEEPING
            )).order_by(*table.primary_key.columns),
        ).all()
        for table in db.metadata.sorted_tables
    }


def message_in(html):
    """The one message *html* holds, or ``None``."""
    found = list(parsed(html).inside("act-said"))
    assert len(found) < 2
    if not found:
        return None
    presses = list(found[0].inside("act-said__undo"))
    (words,) = [part.text() for part in found[0].children[0].children if part.tag == "span"]
    return Message(words, presses[0].attributes if presses else None)


def said_by(client, answer):
    """The message a press's *answer* leads to: beside its cell, or on the page it loads."""
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    beside = message_in(answer.get_data(as_text=True))
    if answer.headers["HX-Trigger"] == "balanceChanged":
        return beside
    assert beside is None
    page = grid_page(client)
    assert message_in(grid_page(client)) is None, "a message is said once"
    return message_in(page)


def undo(client, message):
    """Press *message*'s Undo as htmx sends it."""
    return client.patch(
        message.undo["hx-patch"], data=json.loads(message.undo["hx-vals"]),
        headers=json.loads(message.undo["hx-headers"]),
    )
