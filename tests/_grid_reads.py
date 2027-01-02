"""What the grid asks for again after a change, asked as the page asks.

The page names each of its reads on an element of its own (``#table-read``, ``#phone-read``), so
a test takes the address from the page and never writes one: a read at an address no page gives
would prove nothing about what the owner sees.
"""

from collections.abc import Iterator

from flask.testing import FlaskClient
from werkzeug.test import TestResponse

from app.models.transaction import Transaction
from app.services.grid_view_service import box_card_dom_id, cell_dom_id
from tests.figures.page import Element, parsed


def cell_id(row: Transaction, period_id: int | None = None) -> str:
    """The id of the table's cell *row* is drawn in.

    Args:
        row: The row.
        period_id: The paycheck whose column it is in, its own where none is given.
    """
    return cell_dom_id(row, row.pay_period_id if period_id is None else period_id)


def phone_id(row: Transaction) -> str:
    """The id of the owner's phone row *row* is drawn in."""
    return box_card_dom_id(row, "tp")


def heading_id(row: Transaction) -> str:
    """The id of the heading of the owner's phone row *row* is drawn in."""
    return phone_id(row).replace("card-", "card-heading-", 1)


def by_id(element: Element) -> Iterator[tuple[str, Element]]:
    """Yield the id of every element inside *element* that has one, and the element."""
    for child in element.children:
        if child.attributes.get("id"):
            yield child.attributes["id"], child
        yield from by_id(child)


def whole(element: Element) -> tuple[str, dict[str, str | None], list]:
    """All of *element*: its tag, attributes and what it holds, each run of space one space.

    But for the attribute that says a piece of a read goes to its place by its id, which the
    page's own does not carry.
    """
    held = []
    for part in element.held:
        if isinstance(part, str):
            words = " ".join(part.split())
            if words:
                held.append(words)
        else:
            held.append(whole(part))
    attributes = {
        name: value for name, value in element.attributes.items() if name != "hx-swap-oob"
    }
    return element.tag, attributes, held


def grid_page(client: FlaskClient, query: str = "") -> str:
    """The grid's page as it loads at ``/grid`` with *query*."""
    answer = client.get(f"/grid{query}")
    assert answer.status_code == 200
    return answer.get_data(as_text=True)


def shown_in_each_paycheck(client: FlaskClient, query: str) -> dict[int, list[str]]:
    """What each cell of ``/grid`` with *query* that opens an item says, by its paycheck's id."""
    said: dict[int, list[str]] = {}
    for _name, cell in by_id(parsed(grid_page(client, query))):
        if "data-shown-in" in cell.attributes:
            said.setdefault(int(cell.attributes["data-shown-in"]), []).extend(
                opener.attributes["aria-label"] for opener in cell.inside("txn-open")
            )
    return said


def read_address(page: str, reader: str = "table-read") -> str:
    """The address the element *reader* of *page* asks for after a change."""
    return dict(by_id(parsed(page)))[reader].attributes["hx-get"]


def read_again(client: FlaskClient, address: str) -> TestResponse:
    """What *address* answers htmx with."""
    return client.get(address, headers={"HX-Request": "true"})


def table_read(client: FlaskClient, query: str = "") -> str:
    """What the table of ``/grid`` with *query* is drawn again from after a change."""
    answer = read_again(client, read_address(grid_page(client, query)))
    assert answer.status_code == 200
    return answer.get_data(as_text=True)
