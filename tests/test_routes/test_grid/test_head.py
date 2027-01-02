"""The head of the grid: what the table shows, and the ways on from it (ruling#7757).

The balance at its left is ``tests/test_routes/test_a_check_against_the_bank.py``'s, the Bank
button ``tests/test_routes/test_grid_bank_door.py``'s, and which spans the list offers for which
pay cadence ``test_cadence.py``'s.  These grade the list itself, Add and the Ctrl K button.
"""

import re

import pytest

from tests._dropdowns import read_dropdowns

pytestmark = pytest.mark.usefixtures("seed_periods_today")

_EVERY_ROW = "Show every row"


def _page(client, path="/grid"):
    """GET *path* as the browser does, and return its body."""
    answer = client.get(path)
    assert answer.status_code == 200
    return answer.get_data(as_text=True)


def _menu(html, menu_id):
    """The lines of the list with the id *menu_id*, each by its words."""
    (menu,) = [
        menu for menu in read_dropdowns(html).dropdowns if menu.attributes.get("id") == menu_id
    ]
    return {line.text: line.attributes for line in menu.lines}


def _arrow(html, title):
    """Where the arrow with this *title* leads: Ctrl and an arrow key find it by that."""
    (link,) = re.findall(rf'<a href="([^"]*)"\s+class="btn btn-sm" title="{title}"', html)
    return link.replace("&amp;", "&")


def _closed_list(html):
    """The words the closed list reads."""
    (words,) = re.findall(r'title="How much to show">([^<]*)</button>', html)
    return words


class TestHowMuchToShow:
    """The list between the arrows: five ranges, and the rows with nothing in them."""

    @pytest.mark.parametrize(("periods", "words", "marked"), [
        (3, "3 paychecks", ["3 paychecks"]),
        (13, "6 months", ["6 months"]),
        (26, "1 year", ["1 year"]),
        (8, "8 paychecks", []),
        (1, "1 paycheck", []),
    ])
    def test_closed_it_says_what_the_page_shows(self, auth_client, periods, words, marked):
        """Paid every 14 days, 13 paychecks are 6 months; 8 are no line of it, so it says 8."""
        html = _page(auth_client, f"/grid?periods={periods}")

        assert _closed_list(html) == words
        assert [
            line for line, attributes in _menu(html, "grid-range").items()
            if attributes.get("aria-current") == "true"
        ] == marked

    def test_every_link_keeps_the_rows_as_they_are_shown(self, auth_client):
        """With every row shown, the arrows and the ranges show every row too.

        A range starts again at today's paycheck, so its offset is 0 where the arrows' is one
        either side of the page's 2.
        """
        html = _page(auth_client, "/grid?periods=6&offset=2&show_all=1")
        ranges = _menu(html, "grid-range")
        every_row = ranges.pop(_EVERY_ROW)

        assert {words: line["href"] for words, line in ranges.items()} == {
            "3 paychecks": "/grid?periods=3&offset=0&show_all=1",
            "6 paychecks": "/grid?periods=6&offset=0&show_all=1",
            "6 months": "/grid?periods=13&offset=0&show_all=1",
            "1 year": "/grid?periods=26&offset=0&show_all=1",
            "2 years": "/grid?periods=52&offset=0&show_all=1",
        }
        assert _arrow(html, "Earlier") == "/grid?periods=6&offset=1&show_all=1"
        assert _arrow(html, "Later") == "/grid?periods=6&offset=3&show_all=1"
        # A press turns it off, on the same paychecks.
        assert every_row["href"] == "/grid?periods=6&offset=2"
        assert every_row["aria-current"] == "true"

    def test_until_it_is_pressed_no_link_shows_every_row_but_its_own(self, auth_client):
        """The other way: only "Show every row" itself asks for them."""
        html = _page(auth_client, "/grid?periods=6&offset=2")
        ranges = _menu(html, "grid-range")
        every_row = ranges.pop(_EVERY_ROW)

        assert every_row["href"] == "/grid?periods=6&offset=2&show_all=1"
        assert "aria-current" not in every_row
        links = [line["href"] for line in ranges.values()]
        links += [_arrow(html, "Earlier"), _arrow(html, "Later")]
        assert len(links) == 7
        assert not [link for link in links if "show_all" in link]


class TestTheWaysOn:
    """Add, and the button for the list of commands."""

    def test_add_holds_the_item_form_and_the_transfer_form(self, auth_client):
        """Both ways to add, and each opens: the item form's window in the page's own place."""
        html = _page(auth_client)
        ways = _menu(html, "grid-add")

        assert list(ways) == ["Bill, envelope or income", "Transfer"]
        item = ways["Bill, envelope or income"]
        window = auth_client.get(item["hx-get"])
        assert window.status_code == 200
        assert 'id="addTransactionModal"' in window.get_data(as_text=True)
        assert f'id="{item["hx-target"].removeprefix("#")}"' in html
        assert auth_client.get(ways["Transfer"]["href"]).status_code == 200

    def test_ctrl_k_is_a_button_on_this_page_and_on_no_other(self, auth_client):
        """The list of commands is the grid's own, so no other page draws a way to it."""
        assert re.findall(r'<(\w+)[^>]*\bid="cmdk-open-btn"', _page(auth_client)) == ["button"]
        assert "cmdk-open-btn" not in _page(auth_client, "/dashboard")
