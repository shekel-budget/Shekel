"""
Shekel Budget App -- the bills their owner pays by hand are lit where they stand (step#7066)

**ruling#7687**: a bill its owner pays is amber on the Budget grid until it is paid, red once late,
and says it was sent until the bank shows it; **ruling#7694**: nothing else asks to be paid or says
it is late.  Which bill is which is ``tests/test_services/test_hand_paid_bills.py``'s to grade;
here each is read off the pages that draw it: the table, a phone's cards and its Plan tab.

**The example is read on Jan 22**, in the paycheck of Jan 16 to Jan 29:

* Phone, $50.00 due Jan 20: 2 days late.
* Rent, $900.00 due Jan 29: to pay.
* Water, $30.00 due Jan 18 and paid on Jan 20, whose bank file ends Jan 15: sent.
* Car tax, $80.00 due Feb 20, in the paycheck of Feb 13: ahead.
* Internet, $60.00 due Jan 27, which pays itself.
"""

import json
from dataclasses import dataclass
from datetime import date

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from tests._cards import add_savings
from tests._empty import EMPTY_LIST
from tests._events import paid
from tests._grid_reads import read_address
from tests._hand_paid_bills import monthly_bill
from tests._statement_rows import an_import
from tests._test_helpers import (
    freeze_today,
    generate_transfer_of,
    make_transfer_template,
)
from tests._the_only import the_only
from tests._two_factor_sign_in import sign_in_seed_companion
from tests._unplanned import set_aside
from tests.figures.page import parsed

_TODAY = date(2026, 1, 22)

#: Which of ``seed_periods`` begins on Jan 16 and on Feb 13.
_THIS_ONE, _TWO_ON = 1, 3

_GRID = "/grid?periods=3"


@dataclass(frozen=True)
class _Drawn:
    """What one item is drawn as: the class of its state, the words, and whether it waits."""

    state: str | None
    words: str = ""
    waits: bool = False
    has_paid_button: bool = False


@pytest.fixture(name="bills")
def _bills(monkeypatch, seed_user, seed_periods):
    """The example, on Jan 22, as ``{name: row}``."""
    freeze_today(monkeypatch, _TODAY)
    now, two_on = seed_periods[_THIS_ONE], seed_periods[_TWO_ON]
    made = {
        "Phone": monthly_bill(seed_user, now, 20),
        "Rent": monthly_bill(seed_user, now, 29, name="Rent", amount="900.00"),
        "Water": monthly_bill(seed_user, now, 18, name="Water", amount="30.00"),
        "Car tax": monthly_bill(seed_user, two_on, 20, name="Car tax", amount="80.00"),
        "Internet": monthly_bill(seed_user, now, 27, name="Internet", amount="60.00"),
    }
    made["Internet"].template.paid_by_hand = False
    paid(made["Water"], on=date(2026, 1, 20))
    an_import(seed_user, declared=(date(2026, 1, 1), date(2026, 1, 15)))
    db.session.commit()
    return made


def _html(client, url):
    """The page at *url*."""
    answer = client.get(url)
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return answer.get_data(as_text=True)


def _every(element):
    """Every element at any depth inside *element*, in page order."""
    for child in element.children:
        yield child
        yield from _every(child)


def _state_of(classes):
    """The state among *classes*: what follows ``bill-``, or ``None``."""
    found = [name.removeprefix("bill-") for name in sorted(classes) if name.startswith("bill-")]
    return the_only(found) if found else None


def _as_drawn(holder, classes):
    """What *holder* draws, its state being among *classes*."""
    return _Drawn(
        _state_of(classes),
        " ".join(words.text() for words in holder.inside("bill-words")),
        bool(list(holder.inside("bill-waits"))),
        any("data-pays-now" in one.attributes for one in _every(holder)),
    )


def _cells(html):
    """The table's cells in *html*, as ``{(name, label after it): what is drawn}``."""
    drawn = {}
    for holder in _every(parsed(html)):
        if (holder.attributes.get("id") or "").startswith(("txn-cell-", "xfer-leg-")):
            chip, opener = the_only(list(holder.inside("txn-chip"))), the_only(
                list(holder.inside("txn-open")),
            )
            name, _, says = opener.attributes["aria-label"].partition(": ")
            drawn[name, says] = _as_drawn(holder, chip.classes)
    return drawn


def _lines(html):
    """A phone's lines in *html*, as ``{name: what is drawn}``."""
    return {
        line.attributes["aria-label"].partition(": ")[0]: _as_drawn(line, line.classes)
        for line in parsed(html).inside("mobile-txn-card")
    }


def _plan(html):
    """The Plan tab's rows in *html*, as ``{name: what is drawn}``, of the example's items."""
    names = ("Phone", "Rent", "Water", "Car tax", "Internet")
    rows = [
        row for held in _every(parsed(html))
        if (held.attributes.get("id") or "").startswith("plan-period-")
        for row in held.inside("list-group-item")
    ]
    return {
        name: _as_drawn(row, row.classes)
        for row in rows for name in names if row.text().startswith(name)
    }


def _paid_button(html, card_id):
    """The address and the fields the Paid button on a card's line posts from a browser.

    htmx sends what the elements around it carry too, the nearest winning.
    """
    card = the_only([
        one for one in _every(parsed(html)) if one.attributes.get("id") == card_id
    ])
    button = the_only([one for one in _every(card) if "data-pays-now" in one.attributes])
    return button.attributes["hx-post"], {
        **json.loads(card.attributes["hx-vals"]), **json.loads(button.attributes["hx-vals"]),
    }


@pytest.mark.usefixtures("bills")
class TestWhereEachStands:
    """The three places the grid draws an item."""

    def test_the_table(self, auth_client):
        """Each lit in its own state, its day or its wait under it, and said to a screen reader.

        Internet pays itself, so it is its amount alone: Jan 27 is in its label.
        """
        assert _cells(_html(auth_client, _GRID)) == {
            ("Phone", "$50.00 -- Projected -- 2 days late, due 1/20"):
                _Drawn("late", "2 days late"),
            ("Rent", "$900.00 -- Projected -- to pay, due 1/29"): _Drawn("to-pay", "1/29"),
            ("Water", "$30.00 -- Paid -- sent 1/20, your bank has not shown it yet"):
                _Drawn("sent", "sent 1/20", waits=True),
            ("Car tax", "$80.00 -- Projected -- you pay this, due 2/20"): _Drawn("ahead", "2/20"),
            ("Internet", "$60.00 -- Projected -- due 1/27"): _Drawn(None),
        }

    def test_a_phones_cards(self, auth_client):
        """This paycheck's four; the two to pay have their Paid button on the line."""
        assert _lines(_html(auth_client, _GRID)) == {
            "Phone": _Drawn("late", "2 days late", has_paid_button=True),
            "Rent": _Drawn("to-pay", "1/29", has_paid_button=True),
            "Water": _Drawn("sent", "sent 1/20", waits=True),
            "Internet": _Drawn(None),
        }

    def test_a_phones_read_draws_the_same_lines(self, auth_client):
        """What a phone asks for after a change puts each line back as the page drew it."""
        page = _html(auth_client, _GRID)

        assert _lines(_html(auth_client, read_address(page, "phone-read"))) == _lines(page)

    def test_the_plan_tab(self, auth_client):
        """All five, with no button: the tab is read, and never pressed."""
        assert _plan(_html(auth_client, _GRID)) == {
            "Phone": _Drawn("late", "2 days late"),
            "Rent": _Drawn("to-pay", "1/29"),
            "Water": _Drawn("sent", "sent 1/20", waits=True),
            "Car tax": _Drawn("ahead", "2/20"),
            "Internet": _Drawn(None),
        }


@pytest.mark.usefixtures("seed_companion")
def test_a_companion_is_shown_none(app, bills):
    """They are the owner's to pay: on a companion's page every bill is as it was."""
    for bill in bills.values():
        bill.template.companion_visible = True
    db.session.commit()

    drawn = _lines(_html(sign_in_seed_companion(app), "/companion/"))

    assert sorted(drawn) == ["Internet", "Phone", "Rent", "Water"]
    assert set(drawn.values()) == {_Drawn(None)}


class TestPressingPaid:
    """The bill says it was sent today, where it was pressed."""

    def test_on_a_phones_line(self, auth_client, bills):
        """The button's own fields bring the card back, waiting for the bank and with no button."""
        phone = bills["Phone"]
        url, fields = _paid_button(_html(auth_client, _GRID), f"card-tp-{phone.id}")

        answer = auth_client.post(url, data=fields, headers={"HX-Request": "true"})

        assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
        assert _lines(answer.get_data(as_text=True)) == {
            "Phone": _Drawn("sent", "sent today", waits=True),
        }
        assert db.session.get(Transaction, phone.id).status_id == ref_cache.status_id(
            StatusEnum.DONE,
        )

    def test_in_the_table(self, auth_client, bills):
        """The cell comes back waiting for the bank."""
        phone = bills["Phone"]

        answer = auth_client.post(
            f"/transactions/{phone.id}/mark-done", headers={"HX-Request": "true"},
        )

        assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
        cell = parsed(answer.get_data(as_text=True))
        chip = the_only(list(cell.inside("txn-chip")))
        assert _as_drawn(cell, chip.classes) == _Drawn("sent", "sent today", waits=True)


class TestATransfer:
    """$200.00 to savings each paycheck, which its owner sends."""

    @pytest.fixture(name="sent")
    def _sent(self, monkeypatch, seed_user, seed_periods):
        """The one of Jan 16, on Jan 22, checking's file ending Jan 15."""
        freeze_today(monkeypatch, _TODAY)
        template = make_transfer_template(db.session, seed_user, add_savings(seed_user))
        template.paid_by_hand = True
        made = generate_transfer_of(template, seed_periods[_THIS_ONE])
        an_import(seed_user, declared=(date(2026, 1, 1), date(2026, 1, 15)))
        db.session.commit()
        return made

    def test_it_is_lit_where_the_money_leaves(self, auth_client, sent):
        """Amber on checking's grid, with no day since it has none of its own; not on savings'."""
        leaves = _cells(_html(auth_client, _GRID))
        reaches = _cells(_html(auth_client, f"{_GRID}&account_id={sent.to_account_id}"))

        assert leaves == {
            ("Transfer to Savings", "$200.00 -- Projected -- to pay"): _Drawn("to-pay"),
        }
        assert reaches == {("Transfer from Checking", "$200.00 -- Projected"): _Drawn(None)}

    def test_paid_on_a_phones_line(self, auth_client, seed_user, sent):
        """The transfer's own door takes the button's fields, and the side comes back sent."""
        url, fields = _paid_button(
            _html(auth_client, _GRID), f"card-tp-xfer-{sent.id}-{seed_user['account'].id}",
        )

        answer = auth_client.post(url, data=fields, headers={"HX-Request": "true"})

        assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
        assert list(_lines(answer.get_data(as_text=True)).values()) == [
            _Drawn("sent", "sent today", waits=True),
        ]


def test_the_money_set_aside_has_no_paid_button(monkeypatch, auth_client, seed_user, seed_periods):
    """Ticked, $350.00 for one-time expenses is lit, and no press on its line closes it.

    Paid is not what closing it does: what is left would go back to the paycheck (step#6129).
    """
    freeze_today(monkeypatch, _TODAY)
    item, _rows = set_aside(seed_user, seed_periods[_THIS_ONE])
    item.paid_by_hand = True
    db.session.commit()

    assert _lines(_html(auth_client, _GRID)) == {"Unplanned": _Drawn("to-pay")}


def test_with_nothing_ticked_nothing_is_lit(auth_client, bills):
    """Every item is its amount alone, as it is for an owner who never ticks one."""
    for bill in bills.values():
        bill.template.paid_by_hand = False
    db.session.commit()

    page = parsed(_html(auth_client, _GRID))

    assert [
        one.classes for one in _every(page)
        if any(name.startswith("bill-") for name in one.classes)
    ] == EMPTY_LIST
