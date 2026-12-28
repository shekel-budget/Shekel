"""step#7082: adding a purchase on a phone, on the companion's page and the owner's.

ruling#7345: a large amount, the store, one answer to where the money went and one
wide button, with a refund and another day behind a link.  Its Decisions: every
"Paid with" button posts ``account_id``; the day is left empty and the door dates
such a purchase the day it is saved; and a companion's purchase is answered with
their whole card, open, where their page loaded itself again.

What the form posts is read off the rendered form and never picked by hand, so a
control a browser would not send fails here.  Which accounts it offers beside the
popup is ``test_cc5_2_purchase_picker``'s; how large it draws was measured in a
browser at 390 px.

The money, worked by hand: Gas is planned at $80.00 with $12.35 bought.  $45.40
more leaves $80.00 - $57.75 = $22.25, and a $5.42 refund after it $27.67.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._events import bought, purchases_of
from tests._test_helpers import current_pay_period, generate_row_of, make_expense_template
from tests.test_routes._statement_forms import ReconcileFormReader


@pytest.fixture(name="now")
def _now(seed_user, seed_periods_today):
    """The paycheck that is open today, of the ten ``seed_periods_today`` saves."""
    today = current_pay_period(seed_user["user"].id)
    assert today in seed_periods_today
    return today


@pytest.fixture(name="gas")
def _gas(seed_user, now):
    """An $80.00 Gas the companion sees too, $12.35 of it spent today."""
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="80.00", name="Gas", category_key="Groceries",
            is_envelope=True, companion_visible=True,
        ),
        now,
    )
    bought(row, Decimal("12.35"), display_today(), description="Corner Fuel")
    db.session.commit()
    return row


def _card_of(browser, row, *, page="/companion/"):
    """*row*'s card on *page*, from its wrapper to the end of its purchase list's form."""
    db.session.commit()
    html = browser.get(page).get_data(as_text=True)
    start = html.index(f'id="card-tp-{row.id}"')
    return html[start:html.index("</form>", start)]


def _add(browser, row, *, page="/companion/", **typed):
    """Fill the form *row*'s card draws with *typed* and press its button."""
    card = _card_of(browser, row, page=page)
    reader = ReconcileFormReader()
    reader.feed(card[card.index("<form"):])
    posted = {**dict(reader.fields), "amount": "45.40", "description": "Highway Stop"}
    for name, value in typed.items():
        assert name in posted or (name, value) in reader.offerable, (name, value)
        posted[name] = value
    url = re.search(r'hx-post="([^"]*)"', card).group(1)
    answer = browser.post(url, data=posted)
    db.session.expire_all()
    return answer


def _newest(row):
    """The purchase recorded last under *row*."""
    return max(purchases_of(db.session.get(Transaction, row.id)), key=lambda one: one.ref)


class TestWhatItPosts:
    """The amount and the store are enough; the rest is asked only when it differs."""

    def test_an_amount_and_a_store_are_a_charge_on_checking_today(
        self, companion_client, seed_user, gas,
    ):
        """Nothing else touched: $45.40 out of checking, dated today by the user's clock."""
        add_card(seed_user)

        assert _add(companion_client, gas).status_code == 200

        added = _newest(gas)
        assert (added.description, added.amount) == ("Highway Stop", Decimal("45.40"))
        assert added.side.account_id == seed_user["account"].id
        assert added.happened_on == display_today()

    def test_credit_card_files_it_on_the_card(self, companion_client, seed_user, gas):
        """The owner's card, by the one field every button posts."""
        card = add_card(seed_user)

        assert _add(companion_client, gas, account_id=str(card.id)).status_code == 200

        assert _newest(gas).side.account_id == card.id

    def test_a_refund_is_the_tick(self, companion_client, gas):
        """$5.42 back is stored below zero, as the popup's Refund is."""
        assert _add(companion_client, gas, amount="5.42", direction="refund").status_code == 200

        assert _newest(gas).amount == Decimal("-5.42")

    def test_another_day_is_kept(self, companion_client, gas):
        """Yesterday picked is yesterday stored."""
        yesterday = display_today() - timedelta(days=1)

        assert _add(companion_client, gas, purchased_on=yesterday.isoformat()).status_code == 200

        assert _newest(gas).happened_on == yesterday

    def test_a_day_after_today_is_refused_on_the_open_card(self, companion_client, gas):
        """The door's own sentence, drawn in the list; nothing is recorded."""
        tomorrow = display_today() + timedelta(days=1)

        answer = _add(companion_client, gas, purchased_on=tomorrow.isoformat())

        assert answer.status_code == 400
        assert "HX-Retarget" not in answer.headers
        assert 'role="alert"' in answer.get_data(as_text=True)
        assert [one.amount for one in purchases_of(gas)] == [Decimal("12.35")]

    def test_the_owners_phone_posts_the_same(self, auth_client, seed_user, gas):
        """His form files on savings from behind the link, and his page is told to read again."""
        savings = add_savings(seed_user)

        answer = _add(
            auth_client, gas, page="/grid?periods=1&offset=0", account_id=str(savings.id),
        )

        assert answer.status_code == 200
        assert answer.headers["HX-Trigger"] == "balanceChanged"
        assert "HX-Retarget" not in answer.headers
        assert f'id="entry-list-tp-{gas.id}"' in answer.get_data(as_text=True)
        assert _newest(gas).side.account_id == savings.id


class TestWhatItAsks:
    """"Paid with" names what could be meant, and asks nothing where one account could."""

    @staticmethod
    def _labels(card):
        """What each "Paid with" button of *card* says, in order."""
        buttons = re.findall(r"<label class=\"btn [^>]*><i [^>]*></i>([^<]*)", card)
        return [label.strip() for label in buttons]

    def test_with_no_card_there_is_nothing_to_ask(self, companion_client, seed_user, gas):
        """Checking alone: no button, and savings is not the companion's to pick."""
        add_savings(seed_user)

        assert not self._labels(_card_of(companion_client, gas))

    def test_two_cards_are_each_named(self, companion_client, seed_user, gas):
        """"Credit card" would not say which."""
        add_card(seed_user, "Visa")
        add_card(seed_user, "Amex")

        assert self._labels(_card_of(companion_client, gas)) == ["Checking", "Visa", "Amex"]

    def test_an_envelope_on_a_card_names_both_cards(self, companion_client, seed_user, now):
        """Its own account is a card too, so neither is called "Credit card"."""
        visa = add_card(seed_user, "Visa")
        add_card(seed_user, "Amex")
        row = generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="80.00", name="Fuel", category_key="Groceries",
                is_envelope=True, companion_visible=True, account=visa,
            ),
            now,
        )

        assert self._labels(_card_of(companion_client, row)) == ["Visa", "Amex"]


class TestTheCompanionsCardStaysOpen:
    """Each change to the list is answered with the whole card, in the card's place."""

    @staticmethod
    def _is_their_open_card(answer, row, figures):
        """*answer* replaces *row*'s card, open, reading *figures*, and asks for no reload."""
        assert answer.status_code == 200
        assert answer.headers["HX-Retarget"] == f"#card-tp-{row.id}"
        assert "HX-Trigger" not in answer.headers
        body = answer.get_data(as_text=True)
        assert body.lstrip().startswith("<div class=\"mobile-card-wrapper\"")
        assert 'class="collapse mobile-card-expansion show"' in body
        assert f'aria-label="Gas: {figures}' in body, re.findall(r'aria-label="Gas[^"]*"', body)

    def test_an_add_a_change_and_a_delete(self, companion_client, gas):
        """$22.25 left after the add, $20.00 after its change, $67.65 after its delete.

        What is left of $80.00 with $57.75, $60.00 and $12.35 bought, in the words of
        ruling#7349 (3A).
        """
        self._is_their_open_card(_add(companion_client, gas), gas, "$22.25 left of $80.00")
        added = _newest(gas)
        address = f"/transactions/{gas.id}/entries/{added.ref}?host=tp"

        changed = companion_client.patch(address, data={
            "amount": "47.65", "direction": "charge", "description": "Highway Stop",
        })
        self._is_their_open_card(changed, gas, "$20.00 left of $80.00")
        self._is_their_open_card(companion_client.delete(address), gas, "$67.65 left of $80.00")

    def test_a_closed_envelope_keeps_its_form_one_tap_away(self, companion_client, gas):
        """Closed, the form is folded; a purchase added there answers the closed card, open."""
        assert f'id="add-entry-list-tp-{gas.id}"' not in _card_of(companion_client, gas)
        companion_client.post(
            f"/transactions/{gas.id}/mark-done",
            data={"render": "mobile_card", "card_prefix": "tp", "can_edit": "0"},
        )

        folded = f'<div class="collapse" id="add-entry-list-tp-{gas.id}">'
        assert folded in _card_of(companion_client, gas)
        answer = _add(companion_client, gas)

        assert answer.status_code == 200
        assert f'hx-post="/transactions/{gas.id}/reopen"' in answer.get_data(as_text=True)
        row = db.session.get(Transaction, gas.id)
        assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert sum(one.amount for one in purchases_of(row)) == Decimal("57.75")
