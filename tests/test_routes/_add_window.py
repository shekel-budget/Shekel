"""The Add Transaction window, and the small box of an empty cell, as a browser has them.

A test names a row and types in the boxes the window draws, so what it sends is what
the page would: :class:`AddWindow` puts each answer where htmx puts it, and sends every read and
the save with what the form holds then.  A box the window does not draw fails the press.
"""

import re
from urllib.parse import parse_qsl

from flask.testing import FlaskClient
from werkzeug.test import TestResponse

from app.models.transaction_template import TransactionTemplate
from tests._form_controls import press
from tests._statement_forms import form_fields

#: Where the window's form saves, which is its one form.
_DOOR = "/transactions"

#: The box no read is sent: none needs the amount.
_KEPT_BACK = "estimated_amount"

#: What tells the door that the window sent the save: where its refusal is said.
_FROM_THE_WINDOW = {"HX-Request": "true", "HX-Target": "add-refusal"}


class AddWindow:
    """The window as it stands on the page.

    Attributes:
        html: The window as it is drawn now.
    """

    def __init__(self, client: FlaskClient, **opened_on: object) -> None:
        """Open it, by the page's Add or, with *opened_on*, by an empty cell's three dots."""
        self._client = client
        self.html = _html(client.get("/transactions/add", query_string=opened_on))

    def sends(self) -> list[tuple[str, str]]:
        """Every box of the form with what it holds, as its save would send them."""
        return form_fields(self.html, _DOOR, attribute="hx-post")

    def ask(self, address: str, **typed: object) -> TestResponse:
        """Ask *address* with what the form holds, *typed* over it, and take the answer in.

        What the address says itself, as a row's button does, stands over what the form holds.
        """
        held = {
            name: value for name, value in self.sends() if name != _KEPT_BACK
        }
        path, _, pressed = address.partition("?")
        answer = self._client.get(
            path, query_string={**held, **dict(parse_qsl(pressed)), **typed},
        )
        if answer.status_code == 200:
            self._take_in(answer.get_data(as_text=True))
        return answer

    def go_on_from(self, name: str) -> "AddWindow":
        """Type *name* and go on to the next box."""
        assert self.ask("/transactions/add/row", name=name).status_code == 200
        return self

    def new_row(self, name: str) -> "AddWindow":
        """Type *name* and press "New row"."""
        assert self.ask(
            "/transactions/add/row?is_new=true", name=name,
        ).status_code == 200
        return self

    def pick(self, item: TransactionTemplate) -> "AddWindow":
        """Press *item*'s row in the list."""
        assert self.ask(f"/transactions/add/row?item_id={item.id}").status_code == 200
        return self

    def add(self, **typed: object) -> TestResponse:
        """Press Add with *typed* in its boxes; a refusal is drawn where the page puts it."""
        answer = press(self.html, "Add", **{
            name: str(value) for name, value in typed.items()
        }).send(self._client, headers=_FROM_THE_WINDOW)
        if answer.headers.get("HX-Retarget") == "#add-name":
            self._take_in(answer.get_data(as_text=True))
        return answer

    def _take_in(self, drawn: str) -> None:
        """Put an answer in the two parts of the window it is drawn for."""
        name, _, rest = drawn.partition('<div id="add-rest" hx-swap-oob="innerHTML">')
        self.html = _filled(self.html, "add-name", name)
        if rest:
            self.html = _filled(self.html, "add-rest", rest.rpartition("</div>")[0])


def _html(answer: TestResponse) -> str:
    """What *answer* draws."""
    html = answer.get_data(as_text=True)
    assert answer.status_code == 200, html[:400]
    return html


def _filled(html: str, slot: str, inner: str) -> str:
    """*html* with *inner* in place of what its ``<div id="SLOT">`` holds."""
    opening = re.search(rf'<div id="{slot}"[^>]*>', html)
    assert opening, f"the window holds no #{slot}"
    depth = 1
    for tag in re.finditer(r"<(/?)div\b", html[opening.end():]):
        depth += -1 if tag[1] else 1
        if depth == 0:
            return f"{html[:opening.end()]}{inner}{html[opening.end() + tag.start():]}"
    raise AssertionError(f"#{slot} is never closed")


def add_in_the_small_box(
    client: FlaskClient, item: TransactionTemplate, period_id: int, amount: str,
) -> TestResponse:
    """Press *item*'s empty cell in a paycheck, type *amount* in its box, and press Enter."""
    box = _html(client.get("/transactions/new/quick", query_string={
        "item_id": item.id, "period_id": period_id, "account_id": item.newest_account_id,
    }))
    held = dict(form_fields(box, _DOOR, attribute="hx-post"))
    assert held["estimated_amount"] == ""
    return client.post(
        _DOOR, data={**held, "estimated_amount": amount}, headers={"HX-Request": "true"},
    )
