"""A bill paid in part says how much of it is paid, wherever the grid draws it (step#6239).

Electric, ``$120.00``, due on its payday, Jan 16, has ``$70.00`` of it paid on Jan 17 and is read
on Jan 20: the table and a phone say ``$70 / $120`` over a bar, as an envelope with ``$70.00``
spent does, and a companion is told what is left.  An item that holds no payment, or is paid,
reads as it did.
"""

from dataclasses import dataclass
from decimal import Decimal

import pytest

from app.extensions import db
from tests._electric_in_parts import JAN_17, JAN_20, electric_planned, seventy_paid
from tests._empty import EMPTY_LIST
from tests._events import bought, paid, paid_in_part
from tests._test_helpers import add_txn, freeze_today, leftover_answer_for
from tests._the_only import the_only
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.page import parsed


@dataclass(frozen=True)
class _Drawn:
    """What an item's figure is drawn as: its label, its words, its bar and whether it is red."""

    says: str
    figure: str
    filled: str | None = None
    is_red: bool = False


@pytest.fixture(name="electric")
def _electric(monkeypatch, seed_user, seed_periods):
    """The $120.00 bill, nothing of it paid yet, on Jan 20."""
    freeze_today(monkeypatch, JAN_20)
    return electric_planned(seed_user, seed_periods)


def _page(client, url):
    """The page at *url*, read."""
    db.session.commit()
    answer = client.get(url)
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    return parsed(answer.get_data(as_text=True))


def _bar(holder):
    """How full the bar in *holder* is drawn, or ``None`` where it draws none."""
    bars = list(holder.inside("progress-bar"))
    return the_only(bars).attributes["data-progress-pct"] if bars else None


def _cell(client, row):
    """What the table's cell for *row* draws."""
    cell = _page(client, f"/transactions/{row.id}/cell")
    opener = the_only(list(cell.inside("txn-open")))
    figure = list(opener.inside("font-mono"))[-1]
    return _Drawn(
        opener.attributes["aria-label"], " ".join(figure.text().split()), _bar(cell),
        "text-danger" in figure.classes,
    )


def _phone(client, url):
    """The one line a phone draws at *url*, and how full each bar it unfolds to is.

    The owner's unfolds to nothing: a tap on it opens the item's window (step#7758).
    """
    page = _page(client, url)
    line = the_only(list(page.inside("mobile-txn-card")))
    figure = list(line.inside("font-mono"))[0]
    return _Drawn(
        line.attributes["aria-label"], " ".join(figure.text().split()),
        is_red="text-danger" in figure.classes,
    ), [_bar(opened) for opened in page.inside("mobile-txn-progress")]


def test_the_tables_cell(auth_client, electric):
    """$70.00 of $120.00 is 58.33 percent, and $50.00 is left."""
    seventy_paid(electric)

    assert _cell(auth_client, electric) == _Drawn(
        "Electric: $70.00 / $120.00 -- $50.00 remaining -- 1 payment",
        "$70 / $120", "58.33",
    )


def test_two_payments_are_counted(auth_client, electric):
    """$70.00 and $30.00 leave $20.00."""
    seventy_paid(electric)
    paid_in_part(electric, Decimal("30.00"), on=JAN_20)

    assert _cell(auth_client, electric).says == (
        "Electric: $100.00 / $120.00 -- $20.00 remaining -- 2 payments"
    )


def test_more_than_was_planned_is_over(auth_client, electric):
    """$70.00 and $65.00 came to $135.00: $15.00 over, in red, and still unpaid."""
    seventy_paid(electric)
    paid_in_part(electric, Decimal("65.00"), on=JAN_20)

    assert _cell(auth_client, electric) == _Drawn(
        "Electric: $135.00 / $120.00 -- $15.00 over -- 2 payments",
        "$135 / $120", "100.00", is_red=True,
    )


def test_a_deposit_received_in_part(auth_client, monkeypatch, seed_user, seed_periods):
    """$300.00 of a $500.00 refund has come."""
    freeze_today(monkeypatch, JAN_20)
    refund = add_txn(
        db.session, seed_user, seed_periods[1], "Tax refund", "500.00", is_income=True,
        due_date=JAN_20,
    )
    paid_in_part(refund, Decimal("300.00"), on=JAN_17)

    assert _cell(auth_client, refund) == _Drawn(
        "Tax refund: $300.00 / $500.00 -- $200.00 remaining -- 1 payment -- due 1/20",
        "$300 / $500", "60.00",
    )


def test_nothing_paid_and_all_paid_read_as_they_did(auth_client, electric):
    """The plan alone before its first payment, and what it cost once it is closed."""
    assert _cell(auth_client, electric) == _Drawn(
        "Electric: $120.00 -- Projected", "$120",
    )

    paid(seventy_paid(electric))

    assert _cell(auth_client, electric) == _Drawn(
        "Electric: $120.00 -- Paid", "$120",
    )


def test_a_bill_made_an_envelope_after_its_first_payment(auth_client, electric):
    """$70.00 paid while it was a bill, and $20.00 bought since: both are named."""
    seventy_paid(electric)
    electric.template.leftover_answer_id = leftover_answer_for(is_envelope=True)
    db.session.flush()
    bought(electric, Decimal("20.00"), JAN_20)

    assert _cell(auth_client, electric).says == (
        "Electric: $90.00 / $120.00 -- $30.00 remaining -- 1 entry and 1 payment"
    )


def test_a_phones_card(auth_client, electric):
    """The same figure on its line, whose tap opens its window."""
    seventy_paid(electric)

    assert _phone(auth_client, "/grid?periods=1") == (
        _Drawn("Electric: $70.00 / $120.00 -- $50.00 remaining -- 1 payment", "$70 / $120"),
        EMPTY_LIST,
    )


@pytest.mark.usefixtures("seed_companion")
def test_a_companions_card(app, electric):
    """Theirs says what is left, as their envelopes do."""
    electric.template.companion_visible = True
    seventy_paid(electric)

    assert _phone(sign_in_seed_companion(app), "/companion/") == (
        _Drawn("Electric: $50.00 left of $120.00", "$50 left"), ["58.33"],
    )
