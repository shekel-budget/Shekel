"""step#7758: after a press on a grid item a short message says what was done.

The window shuts as an act goes through, and most acts load the page again, so the message comes
beside the changed cell where the page stays and with the next page where it does not.  It has
an Undo only where that one press leaves every stored fact as it was before the act: an amount
typed in the same press is the plan by then, and a repeating item once moved is held as changed
by hand.

What the browser does with it is measured in ``tests/manual/verify_what_a_press_says.py``.
"""

import json
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.enums import OneTimeAnswerEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services.one_time_answer import OneTimeTerms, state_terms
from app.utils.balance_predicates import is_cancelled
from tests._cards import add_card, add_savings, payoffs_around_a_charge
from tests._events import bought
from tests._form_controls import press, presses_of
from tests._grid_reads import grid_page
from tests._popups import bills_popup, recorded
from tests._test_helpers import (
    add_txn,
    create_envelope_txn,
    create_transfer,
    generate_row_of,
    make_expense_template,
)
from tests._two_factor_sign_in import sign_in_seed_companion
from tests._undo_outcomes import an_envelope_filled_from
from tests._unplanned import set_aside
from tests.figures.page import parsed

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4

#: What a save's own bookkeeping moves, which no undo puts back.
_BOOKKEEPING = {"version_id", "updated_at"}


class _Message(NamedTuple):
    """The short message: its words, and its Undo's attributes or ``None``."""

    says: str
    undo: dict | None


@pytest.fixture(name="items")
def _items(seed_user, seed_periods_today):
    """One of each kind of item, not paid, in the paycheck holding today."""
    now = seed_periods_today[_NOW]
    groceries = create_envelope_txn(seed_user, db.session, now, "Groceries", "200.00")
    bought(groceries, Decimal("30.00"), now.start_date)
    _item, (unplanned,) = set_aside(seed_user, now)
    made = {
        "a bill": add_txn(db.session, seed_user, now, "Water", "61.00"),
        "a repeating bill": generate_row_of(make_expense_template(
            db.session, seed_user, amount="120.00", name="Electric",
        ), now),
        "a deposit": add_txn(db.session, seed_user, now, "Refund", "500.00", is_income=True),
        "an envelope": groceries,
        "an empty envelope": create_envelope_txn(seed_user, db.session, now, "Gas", "80.00"),
        "the money set aside": unplanned,
        "a transfer": create_transfer(
            seed_user, seed_user["account"], add_savings(seed_user), now, Decimal("50.00"),
            name="To savings",
        ),
    }
    db.session.commit()
    return made


def _stored():
    """Every stored fact but a save's own bookkeeping: each table's rows, by its name."""
    db.session.expire_all()
    return {
        table.fullname: db.session.execute(
            db.select(*(
                column for column in table.columns if column.name not in _BOOKKEEPING
            )).order_by(*table.primary_key.columns),
        ).all()
        for table in db.metadata.sorted_tables
    }


def _window(client, item):
    """The window *item* opens."""
    if isinstance(item, Transfer):
        drawn = client.get(f"/transfers/{item.id}/full-edit")
        assert drawn.status_code == 200
        return drawn.get_data(as_text=True)
    return bills_popup(client, item)


def _message_in(html):
    """The one message *html* holds, or ``None``."""
    found = list(parsed(html).inside("act-said"))
    assert len(found) < 2
    if not found:
        return None
    presses = list(found[0].inside("act-said__undo"))
    (words,) = [part.text() for part in found[0].children[0].children if part.tag == "span"]
    return _Message(words, presses[0].attributes if presses else None)


def _said_by(client, answer):
    """The message a press's *answer* leads to: beside its cell, or on the page it loads."""
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    beside = _message_in(answer.get_data(as_text=True))
    if answer.headers["HX-Trigger"] == "balanceChanged":
        return beside
    assert beside is None
    page = grid_page(client)
    assert _message_in(grid_page(client)) is None, "a message is said once"
    return _message_in(page)


def _press(client, item, button, **typed):
    """Press *button* in *item*'s window, with *typed* over what it drew."""
    return press(_window(client, item), button, **typed).send(client)


def _undo(client, message):
    """Press *message*'s Undo as htmx sends it."""
    return client.patch(
        message.undo["hx-patch"], data=json.loads(message.undo["hx-vals"]),
        headers=json.loads(message.undo["hx-headers"]),
    )


def _day(start):
    """A paycheck's first day as the window names it: "Jan 8"."""
    return f"{start:%b} {start.day}"


class _Act(NamedTuple):
    """One act of a window's own form: the item and its button, its name and what is said."""

    kind: str
    button: str
    name: str
    says: str


_ACTS = (
    _Act("a bill", "Paid from Checking", "Water", "Water paid, $61.00."),
    _Act("a repeating bill", "Paid from Checking", "Electric", "Electric paid, $120.00."),
    _Act("a bill", "Put on credit card", "Water", "Water is on your credit card."),
    _Act("a deposit", "Received in Checking", "Refund", "Refund received, $500.00."),
    _Act("an envelope", "Close it now", "Groceries", "Groceries closed."),
    _Act("an empty envelope", "All spent, nothing to list", "Gas", "Gas closed."),
    _Act("a transfer", "Mark paid", "To savings", "To savings paid, $50.00."),
)


class TestAPressIsSaidAndTakenBack:
    """The message after each act, and an Undo that leaves every stored fact as it was."""

    @pytest.mark.parametrize("act", _ACTS, ids=lambda act: f"{act.kind}, {act.button}")
    def test_paid(self, auth_client, seed_user, items, act):
        """Paid, received, put on the card or closed, in the item's window."""
        add_card(seed_user)
        db.session.commit()
        before = _stored()

        message = _said_by(auth_client, _press(auth_client, items[act.kind], act.button))

        assert message.says == act.says
        assert _stored() != before
        assert _said_by(auth_client, _undo(auth_client, message)) == _Message(
            f"{act.name} is open again.", None,
        )
        assert _stored() == before

    @pytest.mark.parametrize("kind, name", (
        ("a bill", "Water"), ("a repeating bill", "Electric"), ("a deposit", "Refund"),
        ("an empty envelope", "Gas"), ("a transfer", "To savings"),
    ))
    def test_skipped(self, auth_client, items, kind, name):
        """Left out this once, which "Put it back" takes back."""
        item = items[kind]
        door = "transfers/instance" if isinstance(item, Transfer) else "transactions"
        before = _stored()

        message = _said_by(auth_client, auth_client.post(f"/{door}/{item.id}/cancel"))

        assert message.says == f"{name} skipped this time."
        assert _stored() != before
        assert _said_by(auth_client, _undo(auth_client, message)) == _Message(
            f"{name} is planned again.", None,
        )
        assert _stored() == before

    @pytest.mark.parametrize("kind, name", (
        ("a bill", "Water"), ("a deposit", "Refund"), ("a transfer", "To savings"),
    ))
    def test_moved(self, auth_client, items, seed_periods_today, kind, name):
        """A one-time item goes to the next paycheck and back; the move back has its own Undo.

        The bill comes out of this paycheck's Unplanned money, and is on top of the next one's.
        """
        now, after = seed_periods_today[_NOW:_NOW + 2]
        here, there = _day(now.start_date), _day(after.start_date)
        before = _stored()

        message = _said_by(auth_client, _press(auth_client, items[kind], there))

        assert message.says == f"{name} moved to the {there} paycheck."
        assert _stored() != before
        back = _said_by(auth_client, _undo(auth_client, message))
        assert back.says == f"{name} moved to the {here} paycheck."
        assert back.undo is not None
        assert _stored() == before

    def test_the_money_set_aside(self, auth_client, items):
        """Unplanned's own button gives back what is left, and is taken back like a close."""
        unplanned = items["the money set aside"]
        before = _stored()
        (button,) = [
            part.text()
            for part in parsed(_window(auth_client, unplanned)).inside("item-window__act")
            if part.text().startswith("Put $")
        ]

        message = _said_by(auth_client, _press(auth_client, unplanned, button))

        assert message.says == "Unplanned closed."
        _said_by(auth_client, _undo(auth_client, message))
        assert _stored() == before


class TestWhereNothingTakesItBack:
    """The message alone: one press would leave another plan behind."""

    def test_an_amount_typed_before_paid(self, auth_client, items):
        """$64.12 typed over $61.00 is the plan too by then (step#5160)."""
        water = items["a bill"]
        assert _said_by(auth_client, _press(
            auth_client, water, "Paid from Checking", estimated_amount="64.12",
        )) == _Message("Water paid, $64.12.", None)
        assert recorded(water.id)[1] == Decimal("64.12")

    def test_an_amount_typed_before_a_transfer_is_paid(self, auth_client, items):
        """$55.00 typed over $50.00, then Mark paid."""
        assert _said_by(
            auth_client, _press(auth_client, items["a transfer"], "Mark paid", amount="55.00"),
        ) == _Message("To savings paid, $55.00.", None)

    def test_a_note_typed_before_paid(self, auth_client, items):
        """The note stays after an Undo, so none is offered."""
        assert _said_by(auth_client, _press(
            auth_client, items["a bill"], "Paid from Checking", notes="late fee",
        )) == _Message("Water paid, $61.00.", None)

    @pytest.mark.parametrize("kind, name", (
        ("a repeating bill", "Electric"), ("an envelope", "Groceries"),
    ))
    def test_a_repeating_item_moved_the_first_time(
        self, auth_client, items, seed_periods_today, kind, name,
    ):
        """It is held as changed by hand from then on, so the next move can be taken back."""
        after, then = (_day(one.start_date) for one in seed_periods_today[_NOW + 1:_NOW + 3])

        first = _said_by(auth_client, _press(auth_client, items[kind], after))
        assert first == _Message(f"{name} moved to the {after} paycheck.", None)

        before = _stored()
        second = _said_by(auth_client, _press(auth_client, items[kind], then))
        assert second.says == f"{name} moved to the {then} paycheck."
        _said_by(auth_client, _undo(auth_client, second))
        assert _stored() == before

    def test_a_one_time_bill_he_put_on_top_of_unplanned_moved(
        self, auth_client, items, seed_periods_today,
    ):
        """His pick is given up as it moves on: back here, it would come out of Unplanned."""
        state_terms(items["a bill"], OneTimeTerms(OneTimeAnswerEnum.ON_TOP))
        db.session.commit()
        there = _day(seed_periods_today[_NOW + 1].start_date)
        assert _said_by(auth_client, _press(auth_client, items["a bill"], there)) == _Message(
            f"Water moved to the {there} paycheck.", None,
        )

    def test_an_envelope_a_bank_match_made_moved(self, auth_client, seed_user, seed_periods_today):
        """It is the owner's from then on: undoing the match would leave it, moved back or not."""
        envelope, _import, _lines = an_envelope_filled_from(
            {**seed_user, "bootstrap_period": seed_periods_today[_NOW]}, ("30.00", 0),
        )
        _said_by(auth_client, _press(auth_client, envelope, "Reopen"))
        where = [
            button["says"] for button in presses_of(_window(auth_client, envelope))
            if button["name"] == "move_to"
        ]

        first, second = (
            _said_by(auth_client, _press(auth_client, envelope, there)) for there in where[:2]
        )

        assert first == _Message(f"Store B moved to the {where[0]} paycheck.", None)
        assert second.says == f"Store B moved to the {where[1]} paycheck."
        assert second.undo is not None

    def test_a_cards_payment_put_off(self, auth_client, seed_user, seed_periods_today):
        """It and the one after are skipped, not moved, and no one press plans both again."""
        _card, (_this, owed, after, asked, *_later) = payoffs_around_a_charge(
            auth_client, seed_user, seed_periods_today,
        )
        name = owed.name
        there = _day(asked.pay_period.start_date)

        message = _said_by(auth_client, _press(auth_client, owed, there))

        assert message == _Message(f"{name} put off.", None)
        db.session.expire_all()
        assert [is_cancelled(one) for one in (owed, after, asked)] == [True, True, False]

    def test_only_the_plan_changed(self, auth_client, items):
        """ "Only change the plan" says the amount; the page stays, so it comes with the cell."""
        assert _said_by(auth_client, _press(
            auth_client, items["a bill"], "Only change the plan", estimated_amount="64.12",
        )) == _Message("Water is now $64.12.", None)
        assert _said_by(auth_client, _press(
            auth_client, items["a transfer"], "Only change the plan", amount="1055.00",
        )) == _Message("To savings is now $1,055.00.", None)

    def test_a_note_saved(self, auth_client, items):
        """Save under Edit."""
        assert _said_by(auth_client, _press(
            auth_client, items["a bill"], "Save", notes="call them",
        )) == _Message("Saved.", None)

    def test_deleted(self, auth_client, items):
        """It asked first, and there is no row to put back."""
        assert _said_by(
            auth_client, auth_client.delete(f"/transactions/{items['a bill'].id}"),
        ) == _Message("Water deleted.", None)


class TestTheOnePressDoors:
    """The check on an amount, a phone's row and the C key say it as the window does."""

    @pytest.mark.parametrize("sends", ({}, {"render": "mobile_card", "card_prefix": "tp"}))
    def test_a_bill_checked(self, auth_client, items, sends):
        """The page stays, so the message comes with the cell or the row."""
        before = _stored()
        answer = auth_client.post(f"/transactions/{items['a bill'].id}/mark-done", data=sends)
        assert answer.headers["HX-Trigger"] == "balanceChanged"

        message = _said_by(auth_client, answer)

        assert message.says == "Water paid, $61.00."
        _said_by(auth_client, _undo(auth_client, message))
        assert _stored() == before

    def test_a_transfer_checked(self, auth_client, seed_user, items):
        """Its other side is another cell, so a computer's page loads again; a phone's does not."""
        transfer = items["a transfer"]
        leg = {"leg_account_id": seed_user["account"].id}
        before = _stored()

        message = _said_by(auth_client, auth_client.post(
            f"/transfers/instance/{transfer.id}/mark-done", data=leg,
        ))
        assert message.says == "To savings paid, $50.00."
        _said_by(auth_client, _undo(auth_client, message))
        assert _stored() == before

        answer = auth_client.post(f"/transfers/instance/{transfer.id}/mark-done", data={
            **leg, "render": "mobile_card", "card_prefix": "tp",
        })
        assert answer.headers["HX-Trigger"] == "balanceChanged"
        assert _said_by(auth_client, answer).says == "To savings paid, $50.00."

    def test_the_c_key(self, auth_client, seed_user, items):
        """Put on the card with nothing asked."""
        add_card(seed_user)
        db.session.commit()
        assert _said_by(
            auth_client, auth_client.post(f"/transactions/{items['a bill'].id}/mark-credit"),
        ).says == "Water is on your credit card."

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companion_is_told_nothing_new(self, app, seed_user, seed_periods_today):
        """Their page stays as it was, so neither the answer nor the next page has a message."""
        phone = generate_row_of(make_expense_template(
            db.session, seed_user, amount="45.00", name="Phone", companion_visible=True,
        ), seed_periods_today[_NOW])
        db.session.commit()
        client = sign_in_seed_companion(app)

        answer = client.post(f"/transactions/{phone.id}/mark-done", data={
            "render": "mobile_card", "card_prefix": "tp",
        })

        assert answer.status_code == 200
        assert _message_in(answer.get_data(as_text=True)) is None
        assert _message_in(client.get("/companion/").get_data(as_text=True)) is None


class TestAnUndoRefused:
    """Something else happened to the item in between."""

    def test_changed_since(self, auth_client, items):
        """Refused among the page's messages, with nothing undone: the message is in no cell."""
        water = items["a bill"]
        message = _said_by(auth_client, _press(auth_client, water, "Paid from Checking"))
        _said_by(auth_client, _press(auth_client, water, "Save", notes="on another screen"))
        before = _stored()

        answer = _undo(auth_client, message)

        assert answer.status_code == 409
        assert answer.headers["HX-Retarget"] == "#anchor-ack-mount"
        assert [
            toast.text() for toast in parsed(answer.get_data(as_text=True)).inside("toast")
        ] == ["This was changed again since, so nothing was undone. Reload the page to see it."]
        assert _stored() == before

    def test_a_transfer_changed_since(self, auth_client, items):
        """The transfer's door says the same."""
        transfer = items["a transfer"]
        message = _said_by(auth_client, _press(auth_client, transfer, "Mark paid"))
        _said_by(auth_client, _press(auth_client, transfer, "Save", notes="on another screen"))

        answer = _undo(auth_client, message)

        assert (answer.status_code, answer.headers["HX-Retarget"]) == (409, "#anchor-ack-mount")
        assert "so nothing was undone" in answer.get_data(as_text=True)

    def test_deleted_since(self, auth_client, items):
        """The item is gone: said the same way."""
        water = items["a bill"]
        message = _said_by(auth_client, _press(auth_client, water, "Paid from Checking"))
        assert auth_client.delete(f"/transactions/{water.id}").status_code == 200

        answer = _undo(auth_client, message)

        assert (answer.status_code, answer.headers["HX-Retarget"]) == (404, "#anchor-ack-mount")
        assert "This transaction no longer exists." in answer.get_data(as_text=True)


def test_the_newest_is_the_one_drawn(auth_client, items):
    """Two acts before one page load: a phone with no signal, or a window left open."""
    for kind, name in (("a bill", "Water"), ("a deposit", "Refund")):
        answer = auth_client.post(f"/transactions/{items[kind].id}/cancel")
        assert answer.status_code == 200, name
    assert _message_in(grid_page(auth_client)).says == "Refund skipped this time."
