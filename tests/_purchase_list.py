"""The purchase list a companion's card draws, and an envelope to fill one."""

from flask.testing import FlaskClient

from app.extensions import db
from app.models.transaction import Transaction
from tests._test_helpers import generate_row_of, make_expense_template
from tests.figures.page import Element, parsed


def groceries_envelope(seed_user: dict) -> Transaction:
    """A Projected $300.00 Groceries envelope on checking, which the companion sees too."""
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="300.00", name="Groceries",
            category_key="Groceries", is_envelope=True, companion_visible=True,
        ),
        seed_user["bootstrap_period"],
    )
    db.session.commit()
    return row


def list_html(client: FlaskClient, url: str) -> str:
    """The purchase list at *url* as the server draws it, over what the test has recorded."""
    db.session.commit()
    response = client.get(url)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def list_page(client: FlaskClient, url: str) -> Element:
    """The purchase list at *url*, as a tree of elements."""
    return parsed(list_html(client, url))


def list_url(row: Transaction, opened: int | None = None) -> str:
    """The address of *row*'s list on a companion's card, with the purchase *opened* as its form.

    Without the card's host it is the owner's window's list (``item_window/_purchase_list.html``).
    """
    editing = "" if opened is None else f"&editing={opened}"
    return f"/transactions/{row.id}/entries?host=tp{editing}"


#: What draws a heading of a list or one purchase in it, in the owner's window and on a card.
_LINES = frozenset({
    "item-window__heading", "item-window__purchase", "fw-semibold", "purchase",
})


def list_lines(element: Element) -> list[str]:
    """What each heading and each purchase of the list inside *element* says, in page order.

    The box an amount is typed in is as bold as a card's heading and says nothing: it is left out.
    """
    said = []
    for child in element.children:
        if not _LINES & child.classes:
            said.extend(list_lines(child))
        elif child.text():
            said.append(child.text())
    return said
