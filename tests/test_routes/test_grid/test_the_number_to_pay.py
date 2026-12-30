"""
Shekel Budget App -- how many bills are to pay now, beside Budget and on the grid (step#7066)

**ruling#7687**: a count of the bills their owner has to pay by hand stands beside Budget in the
menu on every page, and in the grid's corner, and a press on it goes to the one due longest ago.
Which bills those are is ``tests/test_services/test_hand_paid_bills.py``'s to grade; here is what
a page says of them, where the link goes, and who is asked.

**Every case is read on Jan 22**, in the paycheck of Jan 16 to Jan 29, off ``seed_periods``'
paydays: Jan 2, Jan 16, Jan 30, Feb 13 and fortnightly on.  ``to_pay.js``, which carries a press to
the bill, is a browser's to run, so what is graded is all it is given: the address and the two ids.
"""

from dataclasses import dataclass
from datetime import date

import pytest

from app.extensions import db
from tests._cards import add_savings
from tests._empty import EMPTY_LIST
from tests._grid_reads import by_id, grid_page, read_address, read_again, whole
from tests._hand_paid_bills import monthly_bill
from tests._limited_app import limited_app, signed_in_browser, through_nginx
from tests._test_helpers import (
    freeze_today,
    generate_transfer_of,
    make_transfer_template,
)
from tests._the_only import the_only
from tests.figures.page import parsed

#: Which of ``seed_periods`` begins on Jan 2, Jan 16 and Feb 13.
_FROM_JAN_2, _FROM_JAN_16, _FROM_FEB_13 = 0, 1, 3

#: A page that is not the grid.
_ANOTHER_PAGE = "/templates"

#: What asks for the number, on every page that has it.
_READER = "to-pay-read"

#: The app's usual limit for one address, spelled here rather than read from the configuration.
_USUAL_LIMIT_PER_MINUTE = 30

_OWNERS_ADDRESS = "7.7.7.7"


@dataclass(frozen=True)
class _Said:
    """What one place says: the words, and where its link goes and what it names, if it has one."""

    words: str
    address: str | None = None
    names: tuple[str | None, ...] = ()


_NOTHING = _Said("")


@pytest.fixture(name="calendar")
def _calendar(monkeypatch, seed_periods):
    """``seed_periods``, on Jan 22."""
    freeze_today(monkeypatch, date(2026, 1, 22))
    return seed_periods


def _says(place):
    """What *place* says."""
    links = list(_links(place))
    if not links:
        return _Said(place.text())
    link = the_only(links).attributes
    return _Said(place.text(), link["href"], (link["data-cell"], link["data-card"]))


def _links(element):
    """Every link to a bill inside *element*."""
    for child in element.children:
        if "data-to-pay" in child.attributes:
            yield child
        yield from _links(child)


def _answer(client, page):
    """What the number *page* asks for is, as ``{place: element}``."""
    answer = read_again(client, read_address(page, _READER))
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return dict(by_id(parsed(answer.get_data(as_text=True))))


def _page(client, url):
    """The page at *url*."""
    answer = client.get(url)
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return answer.get_data(as_text=True)


def _said_on_the_grid(client):
    """What each place on the grid says once its answer has come."""
    return {place: _says(said) for place, said in _answer(client, grid_page(client)).items()}


class TestWhatItSays:
    """The number, its words on the grid, and the bill its link goes to."""

    def test_two_to_pay(self, auth_client, seed_user, calendar):
        """The phone of Jan 20 and the rent of Jan 29: two, and the link is the phone's.

        A menu button is pressed for the menu, so its number is no link.
        """
        phone = monthly_bill(seed_user, calendar[_FROM_JAN_16], 20)
        monthly_bill(seed_user, calendar[_FROM_JAN_16], 29, name="Rent", amount="900.00")
        db.session.commit()

        said = _said_on_the_grid(auth_client)

        where = "/grid?offset=0#to-pay", (
            f"txn-cell-{phone.id}-{calendar[_FROM_JAN_16].id}", f"card-tp-{phone.id}",
        )
        assert said == {
            "to-pay-menu": _Said("2", *where),
            "to-pay-button": _Said("2"),
            "to-pay-corner": _Said("2 to pay", *where),
            "to-pay-phone": _Said("2 to pay", *where),
        }

    def test_the_link_names_what_the_grid_it_opens_draws(self, auth_client, seed_user, calendar):
        """Late since Jan 10, in the paycheck before today's: the grid opens there and draws it."""
        water = monthly_bill(seed_user, calendar[_FROM_JAN_2], 10, name="Water")
        db.session.commit()

        link = _says(_answer(auth_client, _page(auth_client, _ANOTHER_PAGE))["to-pay-menu"])

        assert link == _Said("1", "/grid?offset=-1#to-pay", (
            f"txn-cell-{water.id}-{calendar[_FROM_JAN_2].id}", f"card-tp-{water.id}",
        ))
        assert set(link.names) <= set(dict(by_id(parsed(_page(auth_client, link.address)))))

    def test_one_paid_from_savings_opens_savings(self, auth_client, seed_user, calendar):
        """The grid opened every day is checking's, which draws the side the money reaches."""
        savings = add_savings(seed_user)
        template = make_transfer_template(
            db.session, {**seed_user, "account": savings}, seed_user["account"],
        )
        template.paid_by_hand = True
        sent = generate_transfer_of(template, calendar[_FROM_JAN_16])
        db.session.commit()

        link = _says(_answer(auth_client, _page(auth_client, _ANOTHER_PAGE))["to-pay-menu"])

        assert link == _Said("1", f"/grid?offset=0&account_id={savings.id}#to-pay", (
            f"xfer-leg-{sent.id}-{savings.id}-{calendar[_FROM_JAN_16].id}",
            f"card-tp-xfer-{sent.id}-{savings.id}",
        ))
        assert set(link.names) <= set(dict(by_id(parsed(_page(auth_client, link.address)))))

    def test_with_none_to_pay_the_grid_says_when_the_next_is(
        self, auth_client, seed_user, calendar,
    ):
        """The car tax of Feb 20 is ahead: a day on the grid, and no number in the menu."""
        monthly_bill(seed_user, calendar[_FROM_FEB_13], 20, name="Car tax")
        db.session.commit()

        assert _said_on_the_grid(auth_client) == {
            "to-pay-menu": _NOTHING,
            "to-pay-button": _NOTHING,
            "to-pay-corner": _Said("Nothing to pay. Next: 2/20"),
            "to-pay-phone": _Said("Nothing to pay. Next: 2/20"),
        }

    def test_with_nothing_ticked_it_says_nothing(self, auth_client, seed_user, calendar):
        """The phone of Jan 20 pays itself, so no place says a word."""
        phone = monthly_bill(seed_user, calendar[_FROM_JAN_16], 20)
        phone.template.paid_by_hand = False
        db.session.commit()

        assert set(_said_on_the_grid(auth_client).values()) == {_NOTHING}


class TestWhereItIsSaid:
    """Each answer fills the places its page has, and the grid draws its own two at once."""

    @pytest.fixture(name="phone", autouse=True)
    def _phone(self, seed_user, calendar):
        """The phone of Jan 20, two days late."""
        made = monthly_bill(seed_user, calendar[_FROM_JAN_16], 20)
        db.session.commit()
        return made

    @pytest.mark.parametrize("url, places", [
        ("/grid", {"to-pay-menu", "to-pay-button", "to-pay-corner", "to-pay-phone"}),
        (_ANOTHER_PAGE, {"to-pay-menu", "to-pay-button"}),
    ])
    def test_every_place_in_the_answer_is_on_the_page(self, auth_client, url, places):
        """htmx raises an error for one that is not."""
        page = _page(auth_client, url)

        assert set(_answer(auth_client, page)) == places
        assert places <= set(dict(by_id(parsed(page))))

    def test_the_grid_draws_what_the_answer_says(self, auth_client):
        """So nothing on it moves when the answer comes."""
        page = grid_page(auth_client)
        drawn, answer = dict(by_id(parsed(page))), _answer(auth_client, page)

        for place in ("to-pay-corner", "to-pay-phone"):
            assert _says(drawn[place]).words == "1 to pay"
            assert whole(drawn[place]) == whole(answer[place])

    def test_it_is_asked_again_after_a_change(self, auth_client, phone):
        """Paid sends what every page asks again on, and the phone has left the number."""
        page = grid_page(auth_client)
        reader = dict(by_id(parsed(page)))[_READER]
        assert reader.attributes["hx-trigger"] == "load, balanceChanged from:body"

        paid = auth_client.post(
            f"/transactions/{phone.id}/mark-done", headers={"HX-Request": "true"},
        )

        assert "balanceChanged" in paid.headers["HX-Trigger"]
        assert _says(_answer(auth_client, page)["to-pay-corner"]) == _NOTHING


class TestWhoIsAsked:
    """The bills are the owner's, and only a page that can be answered asks."""

    @pytest.fixture(name="phone", autouse=True)
    def _phone(self, seed_user, calendar):
        """The owner's phone of Jan 20, two days late."""
        made = monthly_bill(seed_user, calendar[_FROM_JAN_16], 20)
        db.session.commit()
        return made

    def test_a_companion_is_neither_shown_nor_answered(self, companion_client):
        """No place on the companion's page, and the address is not found."""
        page = _page(companion_client, "/companion/")

        assert [one for one in dict(by_id(parsed(page))) if one.startswith("to-pay")] == EMPTY_LIST
        assert companion_client.get("/grid/to-pay").status_code == 404

    @pytest.mark.usefixtures("seed_second_periods")
    def test_another_owner_is_told_of_their_own_bills(self, second_auth_client):
        """They pay none by hand."""
        assert set(_said_on_the_grid(second_auth_client).values()) == {_NOTHING}

    def test_a_page_that_holds_its_owner_never_asks(self, no_two_factor_client):
        """htmx would be sent back to the setup page by every answer, for ever."""
        page = _page(no_two_factor_client, "/mfa/setup")

        assert _READER not in dict(by_id(parsed(page)))


def test_with_no_paycheck_today_the_page_is_left_as_it_is(auth_client):
    """There is no grid to send the owner to."""
    answer = read_again(auth_client, read_address(_page(auth_client, "/settings"), _READER))

    assert (answer.status_code, answer.get_data()) == (204, b"")


@pytest.mark.usefixtures("app", "calendar")
def test_a_busy_minute_is_answered():
    """Every page and change asks here, so the usual 30 a minute would leave the number empty."""
    with limited_app() as limited:
        browser = signed_in_browser(limited, _OWNERS_ADDRESS)

        statuses = {
            browser.get("/grid/to-pay", **through_nginx(_OWNERS_ADDRESS)).status_code
            for _ in range(_USUAL_LIMIT_PER_MINUTE + 1)
        }

    assert statuses == {200}
