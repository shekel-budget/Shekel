"""
Shekel Budget App -- the Credit press says its day and asks which card (task#3056)

The popover's Credit press shows the day it puts the row on the card and lets
the owner type the real one, using a "Money moved on" box; with no card in the
app it asks him to add one, and with two or more it asks which.  It is a submit
of the popover's form (step#5160), so each press here is built from the rendered
popover (:func:`tests._form_controls.press`), and what the form's other boxes do
under it is ``test_a_popups_buttons_save_what_it_holds``'s.  Credit's own door
takes the C key's press and the palette's, which post nothing: it reads the
row's own day and its one card.

**The example**: $800 of groceries dated Jan 3 in the Jan 2 paycheck, on a Visa
closing on the 5th and due on the 27th.  Each figure is the row's own.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from tests._cards import add_card
from tests._events import payment_of
from tests._form_controls import press
from tests._test_helpers import add_txn, create_account_of_type, restate_account_opening
from tests.test_services.test_card_payment_price import _card

_EIGHT_HUNDRED = Decimal("800.00")
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)


def _groceries(seed_user, period):
    """The $800 Groceries row in *period*, dated Jan 3, committed."""
    row = add_txn(
        db.session, seed_user, period, "Groceries", _EIGHT_HUNDRED, due_date=_JAN_3,
    )
    db.session.commit()
    return row


def _popover(auth_client, row_id):
    """The row's full-edit popover, as the grid opens it."""
    response = auth_client.get(f"/transactions/{row_id}/full-edit")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _block(html, row_id):
    """The Credit press's block, up to the popover's form, which must be drawn."""
    marker = f'id="credit-press-{row_id}"'
    assert marker in html, "the popover draws no Credit press block"
    block = html[html.index(marker):]
    return block[:block.index("<form")]


def _says(html, row_id):
    """What the block's sentence says, whitespace folded."""
    block = _block(html, row_id)
    start = block.index(">", block.index('class="form-text"')) + 1
    return " ".join(block[start:block.index("</div>", start)].split())


def _credit_button(html):
    """The Credit button's opening tag, up to its label."""
    end = html.index('aria-label="Mark as credit card"')
    return html[html.rindex("<button", 0, end):end]


def _read(row_id):
    """The row read fresh, and its payment, or ``None``."""
    db.session.expire_all()
    row = db.session.get(Transaction, row_id)
    return row, payment_of(row)


class TestWhatThePressPosts:
    """The day and the card the press posts are the ones the row goes on the card with."""

    def test_a_typed_day_is_the_day(self, auth_client, seed_user, seed_periods):
        """Jan 5 typed over Jan 3: 200, the $800.00 on the Visa from Jan 5."""
        visa = _card(seed_user)
        row = _groceries(seed_user, seed_periods[0])

        response = press(
            _popover(auth_client, row.id), "Credit", credit_on="2026-01-05",
        ).send(auth_client)

        assert response.status_code == 200
        row, payment = _read(row.id)
        assert (payment.side.account_id, payment.happened_on, payment.amount) == (
            visa.id, _JAN_5, _EIGHT_HUNDRED,
        )

    def test_an_empty_box_is_the_row_s_own_day(self, auth_client, seed_user, seed_periods):
        """The box cleared before the press: the row's own Jan 3, not a cleared day."""
        _card(seed_user)
        row = _groceries(seed_user, seed_periods[0])

        response = press(
            _popover(auth_client, row.id), "Credit", credit_on="",
        ).send(auth_client)

        assert response.status_code == 200
        assert _read(row.id)[1].happened_on == _JAN_3

    def test_the_card_picked_is_the_card(self, auth_client, seed_user, seed_periods):
        """The Visa and the Amex, the Amex picked: the $800.00 is on the Amex."""
        _card(seed_user)
        amex = add_card(seed_user, name="Amex")
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0])

        response = press(
            _popover(auth_client, row.id), "Credit", credit_card_account_id=str(amex.id),
        ).send(auth_client)

        assert response.status_code == 200
        assert _read(row.id)[1].side.account_id == amex.id

    def test_a_malformed_day_is_refused_before_anything_moves(
        self, auth_client, seed_user, seed_periods,
    ):
        """A day that is not a date, which no browser sends: 422 with the field's message.

        The row is still Projected.
        """
        _card(seed_user)
        row = _groceries(seed_user, seed_periods[0])
        asked = press(_popover(auth_client, row.id), "Credit")
        asked.posted["credit_on"] = ["Jan 5th"]

        response = asked.send(auth_client)

        assert response.status_code == 422
        assert "Not a valid date" in response.get_data(as_text=True)
        row, payment = _read(row.id)
        assert payment is None
        assert row.closed_on is None

    def test_another_owner_s_card_is_not_found(
        self, auth_client, seed_user, seed_second_user, seed_periods,
    ):
        """Another owner's card named: 404, one answer for "not found" and "not yours".

        The picker does not offer it, so it is posted by hand, beside ``$64.12`` typed: the
        row is as it was.  The same press naming his own Visa goes on the Visa.
        """
        visa = _card(seed_user)
        theirs = add_card(seed_second_user, name="Theirs")
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0])
        asked = press(_popover(auth_client, row.id), "Credit", estimated_amount="64.12")
        asked.posted["credit_card_account_id"] = [str(theirs.id)]

        response = asked.send(auth_client)

        assert response.status_code == 404
        assert _read(row.id)[1] is None
        asked.posted["credit_card_account_id"] = [str(visa.id)]
        assert asked.send(auth_client).status_code == 200
        payment = _read(row.id)[1]
        assert (payment.side.account_id, payment.amount) == (visa.id, Decimal("64.12"))


class TestThePopoverSaysItsDayAndCard:
    """What the popover shows beside Credit, and what its press posts."""

    def test_one_card_is_named_and_the_day_is_shown(self, auth_client, seed_user, seed_periods):
        """The Visa alone: Jan 3 in the box, "Credit puts this on Visa", no picker."""
        _card(seed_user)
        row = _groceries(seed_user, seed_periods[0])

        html = _popover(auth_client, row.id)

        block = _block(html, row.id)
        assert f'id="credit-on-{row.id}"' in block
        assert f'id="credit-card-{row.id}"' not in block
        assert _says(html, row.id) == "Credit puts this on Visa on the day shown."
        posted = press(html, "Credit").posted
        assert posted["credit_on"] == ["2026-01-03"]
        assert "credit_card_account_id" not in posted

    def test_two_cards_ask_which(self, auth_client, seed_user, seed_periods):
        """The Visa and the Amex: a picker with neither chosen, "the card you pick"."""
        visa = _card(seed_user)
        amex = add_card(seed_user, name="Amex")
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0])

        html = _popover(auth_client, row.id)

        block = _block(html, row.id)
        picker = block[block.index(f'id="credit-card-{row.id}"'):block.index("</select>")]
        assert press(html, "Credit").posted["credit_card_account_id"] == [""]
        assert '<option value="" selected>Pick one</option>' in picker
        assert f'<option value="{visa.id}">Visa</option>' in picker
        assert f'<option value="{amex.id}">Amex</option>' in picker
        assert _says(html, row.id) == "Credit puts this on the card you pick on the day shown."

    def test_no_card_asks_to_add_one(self, auth_client, seed_user, seed_periods):
        """No card in the app: Credit is drawn disabled beside a link to add one."""
        row = _groceries(seed_user, seed_periods[0])

        html = _popover(auth_client, row.id)

        block = _block(html, row.id)
        assert "there is no card in the app to put it on" in block
        assert 'href="/accounts/new"' in block
        assert f'disabled aria-describedby="credit-press-{row.id}"' in _credit_button(html)
        assert "credit_on" not in press(html, "Save").posted

    def test_a_zero_row_says_there_is_nothing_to_put_on(
        self, auth_client, seed_user, seed_periods,
    ):
        """$0.00 Groceries: Credit disabled beside the sentence; a press anyway is refused.

        The 400 names why, and the row read back is still Projected with no
        payment: the door rolled the settle back.
        """
        _card(seed_user)
        row = add_txn(
            db.session, seed_user, seed_periods[0], "Groceries", Decimal("0.00"),
            due_date=_JAN_3,
        )
        db.session.commit()

        html = _popover(auth_client, row.id)

        block = _block(html, row.id)
        assert "Groceries is $0.00, so there is nothing to put on the card" in block
        assert "credit_on" not in press(html, "Save").posted
        assert f'disabled aria-describedby="credit-press-{row.id}"' in _credit_button(html)

        response = auth_client.post(f"/transactions/{row.id}/mark-credit")

        assert response.status_code == 400
        assert "nothing to put on the card" in response.get_data(as_text=True)
        row, payment = _read(row.id)
        assert payment is None
        assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)

    def test_a_settled_row_draws_no_credit_press(self, auth_client, seed_user, seed_periods):
        """Paid on checking: no Credit, so no day and no card beside it."""
        _card(seed_user)
        row = _groceries(seed_user, seed_periods[0])
        transaction_service.settle_transaction(row)
        db.session.commit()

        html = _popover(auth_client, row.id)

        assert f'id="credit-press-{row.id}"' not in html


class TestCreditsOwnDoorReadsNoBox:
    """The C key's door takes nothing: a day or a card sent to it is not read (step#5160)."""

    def test_a_day_sent_is_not_read(self, auth_client, seed_user, seed_periods):
        """Jan 5 sent beside the press: the groceries go on the Visa on their own Jan 3."""
        visa = _card(seed_user)
        row = _groceries(seed_user, seed_periods[0])

        response = auth_client.post(
            f"/transactions/{row.id}/mark-credit",
            data={"settled_on": "2026-01-05", "credit_on": "2026-01-05"},
        )

        assert response.status_code == 200
        row, payment = _read(row.id)
        assert (payment.side.account_id, payment.happened_on) == (visa.id, _JAN_3)

    def test_a_card_sent_is_not_read(self, auth_client, seed_user, seed_periods):
        """Two cards, the Amex named: refused as a press that names none, nothing written."""
        _card(seed_user)
        amex = add_card(seed_user, name="Amex")
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0])

        response = auth_client.post(
            f"/transactions/{row.id}/mark-credit",
            data={
                "card_account_id": str(amex.id), "credit_card_account_id": str(amex.id),
            },
        )

        assert response.status_code == 400
        assert "You have 2 credit cards: pick the one Groceries went on." in (
            response.get_data(as_text=True)
        )
        row, payment = _read(row.id)
        assert payment is None
        assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)


class TestABillOfAnAccountOpenedLater:
    """The $800 groceries again, planned on a Second Checking whose books open Jan 10.

    The day is asked of the account the money moved on.  Until step#6236 the bill's own row
    kept a copy of that day, so it was asked of the bill's account too, and Credit was
    refused naming a bank that never moved (finding#3058).
    """

    @staticmethod
    def _groceries(seed_user, period):
        """The row, dated Jan 3, committed."""
        second = create_account_of_type(
            seed_user, db.session, "Checking", "Second Checking",
            anchor_balance=_EIGHT_HUNDRED, observed_on=_JAN_10,
        )
        restate_account_opening(db.session, second, _JAN_10)
        row = add_txn(
            db.session, seed_user, period, "Groceries", _EIGHT_HUNDRED,
            due_date=_JAN_3, account=second,
        )
        db.session.commit()
        return row

    def test_credit_takes_a_day_before_it_opened(self, auth_client, seed_user, seed_periods):
        """Jan 5, after the Visa opened: 200, and the $800.00 is on the Visa from Jan 5."""
        visa = _card(seed_user)
        row = self._groceries(seed_user, seed_periods[0])

        response = press(
            _popover(auth_client, row.id), "Credit", credit_on="2026-01-05",
        ).send(auth_client)

        assert response.status_code == 200
        _row, payment = _read(row.id)
        assert (payment.side.account_id, payment.happened_on, payment.amount) == (
            visa.id, _JAN_5, _EIGHT_HUNDRED,
        )

    def test_paid_from_it_is_still_refused(self, auth_client, seed_user, seed_periods):
        """The same Jan 5, paid from Second Checking: its Jan 10 balance already has it."""
        _card(seed_user)
        row = self._groceries(seed_user, seed_periods[0])

        response = press(
            _popover(auth_client, row.id), "Paid", credit_on="2026-01-05",
        ).send(auth_client)

        assert response.status_code == 400
        said = response.get_data(as_text=True)
        assert "Second Checking" in said and "books open on 2026-01-10" in said
        row, payment = _read(row.id)
        assert payment is None
        assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)


class TestThePressMadeTwice:
    """The C key pressed again on a row it put on the card.

    A popover's second press is refused as out of date before the row is asked
    (``test_a_popups_buttons_save_what_it_holds``).
    """

    def test_the_c_key_twice_changes_nothing(self, auth_client, seed_user, seed_periods):
        """200 both times, and the groceries are on the Visa once, for $800.00 from Jan 3."""
        visa = _card(seed_user)
        row = _groceries(seed_user, seed_periods[0])

        for _ in range(2):
            assert auth_client.post(f"/transactions/{row.id}/mark-credit").status_code == 200

        _row, payment = _read(row.id)
        assert (payment.side.account_id, payment.happened_on, payment.amount) == (
            visa.id, _JAN_3, _EIGHT_HUNDRED,
        )
