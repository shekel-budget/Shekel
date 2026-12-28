"""Pages whose figures were drawn for what their boxes held, so the browser refills none
(step#4991).

After the browser's Back, Chromium fetches a page again and puts back what was typed in it, with no
event.  On a page that asks the server for its figures as a box changes, a value put back alone
sits beside figures that never read it: a 40-year horizon beside a chart of 2.
``autocomplete="off"``
on a control, or on its form, tells the browser to leave it as drawn.  Only a browser shows it
working; these cases hold each page to saying it.
"""

from html.parser import HTMLParser

import pytest

from app.extensions import db
from tests.test_routes.test_retirement._helpers import _TestTheRailProbesARaisesEndYearMembers
from tests.test_routes.test_statement_reconcile._helpers import _page, an_unexplained_outflow


class _Refilled(HTMLParser):
    """Every control the browser would refill, and every one it would not, by name or id."""

    def __init__(self):
        super().__init__()
        self._form_says = None
        self.refilled: "dict[str, dict]" = {}
        self.left: "dict[str, dict]" = {}

    def handle_starttag(self, tag, attrs):
        """Read a form's own word, then each control's, which stands over it."""
        attributes = dict(attrs)
        if tag == "form":
            self._form_says = attributes.get("autocomplete")
        elif tag in ("input", "select", "textarea") and attributes.get("type") != "hidden":
            says = attributes.get("autocomplete", self._form_says)
            named = attributes.get("id") or attributes["name"]
            (self.left if says == "off" else self.refilled)[named] = attributes

    def handle_endtag(self, tag):
        """Leave the form."""
        if tag == "form":
            self._form_says = None


def _read(page):
    """Return the reader of *page*'s controls."""
    reader = _Refilled()
    reader.feed(page)
    return reader


def _asks_the_server(attributes):
    """Whether a script or htmx re-asks for the page's figures when this control changes."""
    return bool(
        {"js-whatif-input", "js-lever-input"} & set((attributes.get("class") or "").split())
    ) or "data-slider-group" in attributes


@pytest.mark.usefixtures("seed_periods_today")
def test_the_retirement_what_ifs(auth_client, seed_user):
    """The return, the withdrawal rate, a raise's end and both steppers; a saved box is
    refilled.
    """
    raise_id, _ = _TestTheRailProbesARaisesEndYearMembers._seed_forever_raise(seed_user)

    controls = _read(auth_client.get("/retirement").get_data(as_text=True))

    asking = {name for name, attributes in controls.left.items() if _asks_the_server(attributes)}
    assert asking == {
        "assump-return-rate", "assump-swr", "lever-contribution", "lever-months",
        f"assump-raise-end-mode-{raise_id}", f"assump-raise-end-year-{raise_id}",
    }
    assert not [name for name, box in controls.refilled.items() if _asks_the_server(box)]
    assert "assump-tax-rate" in controls.refilled


def test_the_investment_what_ifs(auth_client, cross_page_investment_ctx):
    """The horizon's slider and box, and the contribution; the parameters form is refilled."""
    page = auth_client.get(f"/accounts/{cross_page_investment_ctx['account_id']}/investment")

    controls = _read(page.get_data(as_text=True))

    assert set(controls.left) == {"horizon_slider", "horizon_years", "what_if_contribution"}
    assert "employer_contribution_type_id" in controls.refilled


@pytest.mark.usefixtures("seed_full_user_data_today")
def test_the_phone_grids_period_jump(auth_client):
    """The jump names the period the page shows, and leaves for the one picked."""
    controls = _read(auth_client.get("/grid?periods=1").get_data(as_text=True))

    assert controls.left["offset"]["aria-label"] == "Jump to pay period"


def test_the_bank_matching_cards(auth_client, seed_user):
    """Every control of a card, whose answers the server draws for what the card picked."""
    line = an_unexplained_outflow(seed_user, merchant="Target", amount="-9.99")
    db.session.commit()

    controls = _read(_page(auth_client, seed_user))

    on_the_card = {name for name in (*controls.left, *controls.refilled) if str(line.id) in name}
    assert f"ok-{line.id}" in on_the_card
    assert not on_the_card & set(controls.refilled)
