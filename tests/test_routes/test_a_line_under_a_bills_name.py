"""What the pages say of a bank line filed under a bill's name (step#6532).

It is a purchase of its own in the bill's row (ruling#7985), so the two are one box; a refund is
called one, in the box's list and in its own window; and the undo of its match says that the
bill is not what goes.

**The example**: Electric is planned at $120.00 and the bank took $70.00 on Jan 17, which paid
it.  A charge of $50.00 on Jan 19 is something extra, or $50.00 came back.  Read on Jan 20.
"""

from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from tests._another_charge import (
    a_line,
    on_a_card_paid_later,
    paid_at_its_first_charge,
    under_the_name,
)
from tests._electric_in_parts import FIFTY, JAN_20
from tests._events import match_on, payment_of, undone_by
from tests._filed_lines import add_purchase
from tests._form_controls import press
from tests._popups import bills_popup
from tests._statement_rows import a_rule
from tests._test_helpers import freeze_today
from tests._the_only import the_only
from tests._undo_question import ask
from tests.figures.page import parsed
from tests.test_routes._undo_a_match import REMOVED, STAYS, release_url, told_by

_HIS_NOW = (
    "This match made it, but you changed it, so it's yours now. If you don't want it, delete it "
    "afterwards."
)
#: The boxes of a payment: its day, its amount and the account it is from.
_ITS_PAYMENTS = ("settled_on", "settled_amount", "settled_from_account_id")
_ALONE = "This match made it, and nothing else in Electric changes."


@pytest.fixture(name="today", autouse=True)
def _today(monkeypatch):
    """Jan 20."""
    freeze_today(monkeypatch, JAN_20)


def _filed(books, line):
    """File *line* under Electric as something extra, committed; the plan it is."""
    made = add_purchase(
        books.seed_user,
        under_the_name(books.seed_user, line, no_part_of=frozenset({books.bill.id})),
        account=books.account,
    )
    db.session.commit()
    return db.session.get(Transaction, made.transaction_id)


@pytest.fixture(name="charge")
def _charge(seed_user, seed_periods):
    """$50.00 of checking's, filed under Electric: the books, the line and the plan."""
    books = paid_at_its_first_charge(seed_user, seed_periods[1])
    return SimpleNamespace(books=books, line=books.second, plan=_filed(books, books.second))


@pytest.fixture(name="refund")
def _refund(seed_user, seed_periods):
    """$50.00 back on a card, filed under Electric: the books, the line and the plan."""
    books = on_a_card_paid_later(seed_user, seed_periods[1])
    line = a_line(books, "50.00")
    return SimpleNamespace(books=books, line=line, plan=_filed(books, line))


def _in_the_box(client, plan):
    """The box's total, and each of its lines in words."""
    answer = client.get(f"/transactions/{plan.id}/box")
    assert answer.status_code == 200
    window = parsed(answer.get_data(as_text=True))
    return (
        the_only(window.inside("item-window__figure")).text(),
        [line.children[0].text() for line in the_only(window.inside("box-list")).children],
    )


def _said(page):
    """What a window says became of the item, under its amount."""
    return the_only(parsed(page).inside("item-window__said")).text()


def _to_undo(client, filed):
    """The question Undo asks of the match that filed the line."""
    account_id = filed.books.account.id
    return ask(
        client, release_url(account_id), match_id=undone_by(match_on(filed.line.id)),
    )


class TestTheBox:
    """The bill and the line are one box, opened from either."""

    def test_a_charge(self, auth_client, charge):
        """$70.00 and $50.00."""
        for row in (charge.books.bill, charge.plan):
            assert _in_the_box(auth_client, row) == (
                "$120.00", [
                    "Paid Jan 17 $70.00 Checking · POWER CO",
                    "Paid Jan 19 $50.00 Checking · POWER CO",
                ],
            )

    def test_a_refund(self, auth_client, refund):
        """$70.00 less the $50.00 that came back."""
        for row in (refund.books.bill, refund.plan):
            assert _in_the_box(auth_client, row) == (
                "$20.00", [
                    "Paid Jan 17 $70.00 Visa · POWER CO",
                    "Refund, Jan 19 -$50.00 Visa · POWER CO",
                ],
            )


class TestTheWindowOfMoneyBack:
    """It is called a refund, and its amount is the bank's to say."""

    def test_on_a_card(self, auth_client, refund):
        """With the day, and the way to its match."""
        assert _said(bills_popup(auth_client, refund.plan)) == (
            "Refund on your credit card, Jan 19, matched to your bank"
        )

    def test_on_checking(self, auth_client, charge):
        """Power Co always goes under Electric, which is where its money back goes too."""
        books = charge.books
        a_rule(
            books.seed_user, "Power Co", envelope_name="Electric",
            category_id=books.seed_user["categories"]["Groceries"].id,
        )
        line = a_line(books, "50.00", merchant="Power Co")

        assert _said(bills_popup(auth_client, _filed(books, line))) == (
            "Refund, Jan 19, matched to your bank"
        )

    def test_it_has_a_box_for_its_day_and_none_for_its_amount(self, auth_client, refund):
        """No amount typed is below zero, so there is nothing to type."""
        page = bills_popup(auth_client, refund.plan)

        assert ">Refunded on</label>" in page
        assert [name for name in _ITS_PAYMENTS if f'name="{name}"' in page] == ["settled_on"]

    def test_a_charge_has_all_three(self, auth_client, charge):
        """CONTROL: the boxes are there for what was paid, locked by its match."""
        page = bills_popup(auth_client, charge.plan)

        assert ">Paid on</label>" in page
        assert [name for name in _ITS_PAYMENTS if f'name="{name}"' in page] == [
            "settled_on", "settled_amount",
        ]

    def test_a_save_of_its_note_leaves_the_payment(self, auth_client, refund):
        """And with its match undone since, when it is his."""
        before = payment_of(refund.plan)
        for note in ("for the March outage", "checked"):
            saved = press(bills_popup(auth_client, refund.plan), "Save", notes=note).send(
                auth_client,
            )
            assert saved.status_code == 200
            db.session.expire_all()
            assert refund.plan.notes == note
            assert (payment_of(refund.plan).amount, payment_of(refund.plan).side.account_id) == (
                -FIFTY, before.side.account_id,
            )
            if match_on(refund.line.id) is not None:
                told_by(auth_client, _to_undo(auth_client, refund))
                db.session.expire_all()


class TestTheUndosQuestion:
    """It names the one charge or refund, and not the bill."""

    def test_a_charge(self, auth_client, charge):
        """The bill is Electric too, and stays."""
        asked = _to_undo(auth_client, charge)

        assert asked.groups == {REMOVED: [("Electric, one charge", "$50.00", _ALONE)]}
        assert "  One charge of Electric ($50.00) is removed.  " in told_by(auth_client, asked)[1]

    def test_a_refund(self, auth_client, refund):
        """Below zero, as its box lists it."""
        asked = _to_undo(auth_client, refund)

        assert asked.groups == {REMOVED: [("Electric, one refund", "-$50.00", _ALONE)]}
        assert "  One refund of Electric (-$50.00) is removed.  " in told_by(auth_client, asked)[1]

    def test_one_he_changed(self, auth_client, charge):
        """It stays, and it is that charge that is his."""
        press(bills_popup(auth_client, charge.plan), "Save", notes="a new meter").send(auth_client)
        db.session.expire_all()

        assert _to_undo(auth_client, charge).groups == {
            STAYS: [("Electric, one charge", "$50.00, Jan 19", _HIS_NOW)],
        }
