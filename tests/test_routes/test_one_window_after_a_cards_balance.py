"""
Shekel Budget App -- one window on a card after Enter: what to tick, then the payment

step#7183, task#7211 (**ruling#7208**, "One window").  A payment sent and not marked Paid is hidden,
as the card's new balance is typed, by the purchases nobody has ticked as posted.  So the window
over the balance form lists those purchases, asks about the payment under them as he ticks, and its
one Save stores the balance, the ticks and the answer together.

**The one example.**  Checking holds $1,000.00.  $200.00 is owed, typed for Jan 17.  $400.00 is
bought Jan 20, all $600.00 is sent on Jan 27 and not marked Paid, $250.00 is bought that day, and on
Jan 28 $250.00 is typed.  By hand, once everything is paid off, checking holds 1,000 - 600 - 250 =
$150.00 where he says Yes, and 1,000 - 250 = $750.00 where a refund brought the card down and he
says No.  ``tests/test_services/test_a_cards_balance_is_saved_with_its_ticks.py`` works the rest.

**The failing control**, measured at 1c1ee0b02: Enter saved the balance and opened the list, ticking
it asked nothing, and checking read $750.00 with the $600.00 sent.

Every request posts what the page rendered, with what a person ticked or typed over it.
"""

import re
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transaction import Transaction
from app.services import transaction_service
from app.utils.balance_predicates import is_projected
from tests._cards import tick_the_purchases
from tests._events import all_events, event_of, side_on
from tests._form_controls import press
from tests._test_helpers import generate_row_of, make_expense_template
from tests.test_routes._statement_forms import reconcile_offerable
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import (
    _answered,
    _asking,
    _enter,
    _question,
    _refused,
    _says,
    _stored,
    _window,
)
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_bill_counts_from_its_date import (
    _envelope,
    _swipe,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _payoff,
    _true_up,
)
from tests.test_services.test_card_payment_price import _card, _one_off

_JAN_17 = date(2026, 1, 17)
_JAN_20 = date(2026, 1, 20)
_JAN_26 = date(2026, 1, 26)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)

_SAVE = "Save balance"
_LEAD = "You typed $250.00 owed for Jan 28 . Nothing is saved yet."
_TICK_FIRST = "First tick every purchase your statement shows as posted."
_HX = {"HX-Request": "true"}


@pytest.fixture(name="on_jan_28", autouse=True)
def _on_jan_28():
    """Today is Jan 28, from before the client signs in."""
    with _held_at(_JAN_28):
        yield


@pytest.fixture(name="client")
def _client(on_jan_28, request):  # pylint: disable=unused-argument
    """The signed-in client.

    Pylint: ``unused-argument`` -- *on_jan_28* orders the clock before the sign-in.
    """
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user):
    """A card, its $200.00 typed for Jan 17 by the example that needs it."""
    return _card(seed_user)


@pytest.fixture(name="bought")
def _bought(seed_user, seed_periods, card):
    """The example's two purchases once $200.00 is typed, all their envelope holds; their ids."""
    _true_up(card, "200.00", _JAN_17)
    envelope = _envelope(seed_user, seed_periods[1], "650.00")
    for amount, day in (("400.00", _JAN_20), ("250.00", _JAN_27)):
        _swipe(seed_user, envelope, card, amount, day)
    return [
        event.ref for event in sorted(all_events(), key=lambda event: event.ref)
        if card.id in {side.account_id for side in event.sides}
    ]


@pytest.fixture(name="payment")
def _the_payoff_sent(seed_user, card, bought):  # pylint: disable=unused-argument
    """Jan 30's payoff of everything owed, which he sends on Jan 27.

    Pylint: ``unused-argument`` -- *bought* is made first, as it is in the example.
    """
    return _row_of(_payoff(seed_user, card), _JAN_30)


@pytest.fixture(name="ends_at")
def _ends_at(seed_user, card):
    """What checking holds once the card is paid off."""
    def read():
        db.session.expire_all()
        checking, held = _balances(seed_user, card, _JAN_28, _FEB_13)
        assert held == Decimal("0.00"), "the card is paid off"
        return checking
    return read


def _ticks(*purchases):
    """What ticking *purchases* posts."""
    return {"entry_ids": [str(purchase) for purchase in purchases]} if purchases else {}


def _as_he_ticks(client, window, **said):
    """*window* as it stands once its questions are asked for again, with *said* in it."""
    place = re.search(r'<div id="payment-questions"[^>]*>', window).group(0)
    assert f'hx-trigger="change from:#{_list_id(window)}"' in place
    response = client.post(
        re.search(r'hx-post="([^"]+)"', place).group(1),
        data=MultiDict(press(window, _SAVE, **said).posted), headers=_HX,
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    db.session.expire_all()
    return _asking(window, response.get_data(as_text=True))


def _list_id(window):
    """The id of the box *window*'s list stands in."""
    return re.search(r'<div id="([^"]+-list)">', window).group(1)


def _says_yes(window, row, on=_JAN_27):
    """Choosing Yes of *row* as *window* offers it, sent on *on*."""
    return {**_choice(window, row, "in"), f"payment_sent_on-{row.id}": on.isoformat()}


def _choice(window, row, said):
    """What choosing the radio *said* ("in" or "out") of *row* posts, as *window* draws it."""
    field = f"payment_answer-{row.id}"
    (value,) = [
        value for name, value in reconcile_offerable(window)
        if name == field and value.startswith(f"{said}-")
    ]
    return {field: value}


def _bill(seed_user, period, account):
    """A $90.00 bill planned in *period* on *account*."""
    row = generate_row_of(
        make_expense_template(db.session, seed_user, amount="90.00", account=account), period,
    )
    db.session.commit()
    return row


def _ticked_on(card, purchases):
    """The balance each of *purchases* is ticked on, by purchase."""
    return {
        event.ref: side_on(event, card).in_balance_id for event in all_events()
        if event.ref in purchases
    }


def _last_balance(card):
    """The id of the last balance stored for *card*."""
    return (
        db.session.query(AccountAnchorHistory).filter_by(account_id=card.id)
        .order_by(AccountAnchorHistory.id.desc()).first().id
    )


class TestTheExample:
    """From the balance form to what checking ends at."""

    def test_the_window_lists_the_purchases_and_asks_nothing_yet(
        self, client, card, payment, bought,
    ):
        """With nothing ticked the records come to $200.00, no more than was typed."""
        window = _window(client, card, "250.00")

        assert "What does this balance already include?" in _says(window)
        assert f"{_LEAD} {_TICK_FIRST}" in _says(window)
        assert {("entry_ids", str(purchase)) for purchase in bought} <= reconcile_offerable(window)
        assert f"payment_answer-{payment.id}" not in window
        assert "Then a payment" not in _says(window)

    def test_ticking_them_asks(self, client, card, payment, bought):
        """Records 200 + 650 = $850.00 against $250.00: $600.00 filled in, of $850.00."""
        window = _window(client, card, "250.00")
        before = (_stored(card), all_events())

        asking = _as_he_ticks(client, window, **_ticks(*bought))

        assert (_stored(card), all_events()) == before
        assert (
            "Then a payment With those posted, this balance is $600.00 less than your records "
            "come to."
        ) in _says(asking)
        asks = _says(_question(asking, payment))
        assert "it was set to pay $850.00 ." in asks
        said = press(
            asking, _SAVE, **_ticks(*bought), **_says_yes(asking, payment),
        ).posted
        assert said[f"payment_amount-{payment.id}"] == ["600.00"]
        assert "autofocus" not in asking, "the cursor stays where he is ticking"

    def test_unticking_them_takes_the_question_back(self, client, card, payment, bought):
        """As it opened."""
        window = _window(client, card, "250.00")
        asking = _as_he_ticks(client, window, **_ticks(*bought))
        assert f"payment_answer-{payment.id}" in asking

        assert f"payment_answer-{payment.id}" not in _as_he_ticks(client, asking)

    @pytest.mark.parametrize(("already_in", "ends"), [(True, "150.00"), (False, "750.00")])
    def test_one_save_stores_it_all(  # pylint: disable=too-many-arguments
        self, client, card, payment, bought, ends_at, *, already_in, ends,
    ):
        """The balance, both ticks and the answer; no list opens after it.

        Pylint: ``too-many-arguments`` -- the five fixtures the example stands on, and its
        case.
        """
        asking = _as_he_ticks(client, _window(client, card, "250.00"), **_ticks(*bought))
        said = _says_yes(asking, payment) if already_in else _choice(asking, payment, "out")

        saved = _answered(client, asking, **_ticks(*bought), **said)

        assert saved.status_code == 200
        assert "modal-mount" not in saved.get_data(as_text=True)
        # The grid draws the purchases and the payment again (step#7156).
        assert saved.headers["HX-Trigger"] == "balanceChanged, itemsChanged"
        assert _stored(card)[-1] == (_JAN_28, Decimal("-250.00"))
        assert _ticked_on(card, bought) == dict.fromkeys(bought, _last_balance(card))
        assert is_projected(payment) is not already_in
        if already_in:
            assert event_of(payment).amount == Decimal("600.00")
        assert ends_at() == Decimal(ends)

    def test_save_before_the_question_came(self, client, card, payment, bought, ends_at):
        """Ticked and saved at once: nothing is stored, and the question is drawn in place."""
        window = _window(client, card, "250.00")
        before = all_events()

        again = _refused(client, card, window, **_ticks(*bought))

        assert all_events() == before
        assert "With those posted, this balance is $600.00 less" in _says(again)
        assert "autofocus" in _question(again, payment)
        assert _answered(
            client, again, **_ticks(*bought), **_says_yes(again, payment),
        ).status_code == 200
        assert ends_at() == Decimal("150.00")

    def test_a_tick_after_the_answer_asks_again(self, client, card, payment, bought):
        """Yes to $350.00 with the $400.00 ticked; the $250.00 ticked too makes it $600.00."""
        asking = _as_he_ticks(client, _window(client, card, "250.00"), **_ticks(bought[0]))
        said = _says_yes(asking, payment)
        assert " checked" in _question(
            _as_he_ticks(client, asking, **_ticks(bought[0]), **said), payment,
        )

        more = _as_he_ticks(client, asking, **_ticks(*bought), **said)

        assert " checked" not in _question(more, payment)
        assert 'value="600.00"' in _question(more, payment)


class TestWhenItOpens:
    """It opens where something waits to be ticked or a payment must be asked about."""

    def test_for_ticks_alone(self, client, card, bought):
        """No payment is planned: the ticks are saved with the balance."""
        window = _window(client, card, "850.00")
        assert "payment_answer-" not in _as_he_ticks(client, window, **_ticks(*bought))

        assert _answered(client, window, **_ticks(*bought)).status_code == 200

        assert _ticked_on(card, bought) == dict.fromkeys(bought, _last_balance(card))

    def test_nothing_ticked_is_an_answer(self, client, card, bought):
        """Saved as typed, its purchases still to tick on the card's own list."""
        saved = _answered(client, _window(client, card, "200.00"))

        assert (saved.status_code, saved.headers["HX-Trigger"]) == (200, "balanceChanged")
        assert _ticked_on(card, bought) == dict.fromkeys(bought)
        listed = client.get(f"/accounts/{card.id}/reconcile").get_data(as_text=True)
        assert {("entry_ids", str(purchase)) for purchase in bought} <= reconcile_offerable(listed)

    def test_for_a_payment_alone(self, client, card, payment, bought):
        """Ticked on the balance before: no list and no word of one, the cursor on the answer."""
        _true_up(card, "850.00", _JAN_27)
        tick_the_purchases(card)
        assert None not in _ticked_on(card, bought).values()

        window = _window(client, card, "250.00")

        assert "card-balance-list" not in window
        assert "hx-trigger" not in window
        assert f"{_LEAD} This balance is $600.00 less than your records come to." in _says(window)
        assert "autofocus" in _question(window, payment)

    @pytest.mark.usefixtures("payment")
    def test_with_neither_it_saves_at_once(self, client, card):
        """Everything ticked and $860.00 typed: saved, and no list opens."""
        _true_up(card, "850.00", _JAN_27)
        tick_the_purchases(card)

        saved = _enter(client, card, "860.00")

        assert saved.status_code == 200
        assert "modal" not in saved.get_data(as_text=True)
        assert _stored(card)[-1] == (_JAN_28, Decimal("-860.00"))

    @pytest.mark.usefixtures("bought")
    def test_a_day_before_the_last_balance_lists_nothing(self, client, card):
        """The list is the last balance's; one for Jan 26 is saved at once."""
        _true_up(card, "250.00", _JAN_27)

        assert _enter(client, card, "600.00", on=_JAN_26).status_code == 200

        assert (_JAN_26, Decimal("-600.00")) in _stored(card)

    @pytest.mark.usefixtures("bought")
    def test_a_payment_into_the_card_is_never_listed(
        self, client, seed_user, seed_periods, card,
    ):
        """$50.00 planned for Jan 28 is asked about, so the list has no tick for it too."""
        extra = _one_off(seed_user, card, seed_periods[1], "50.00", _JAN_28)

        window = _window(client, card, "150.00")

        assert ("transfer_ids", str(extra.id)) not in reconcile_offerable(window)
        assert _TICK_FIRST in _says(window)
        assert "Is the $50.00 payment" in _says(_question(window, extra))

    def test_the_list_for_checking_still_opens_after_its_save(self, client, seed_user, seed_periods):
        """ruling#7208 is about a card."""
        checking = seed_user["account"]
        _bill(seed_user, seed_periods[1], checking)

        saved = _enter(client, checking, "1000.00")

        assert saved.status_code == 200
        assert "Has your bank taken these yet?" in _says(saved.get_data(as_text=True))


class TestWhatIsLeftFromAnEarlierBalance:
    """The $600.00 went unasked with Jan 27's $250.00, whose purchases are ticked since."""

    @pytest.fixture(name="unasked", autouse=True)
    def _unasked(self, card, payment, bought):
        """$250.00 stands for Jan 27, both purchases ticked on it, nobody asked."""
        assert payment is not None and len(bought) == 2
        _true_up(card, "250.00", _JAN_27)
        tick_the_purchases(card)

    def test_it_says_which_balances(self, client, card, payment):
        """$250.00 for Jan 28 is just what the records come to: it is not "less than" them."""
        window = _window(client, card, "250.00")

        assert (
            "Counting the balances you typed before this one, the card has come down $600.00 "
            "more than your records explain."
        ) in _says(window)
        assert "than your records come to" not in _says(window)
        assert "Before those balances, it was set to pay $850.00 ." in _says(
            _question(window, payment),
        )


class TestAWindowOutOfDate:
    """What changed since it was drawn."""

    def test_something_ticked_elsewhere(self, client, card, bought):
        """The $400.00 ticked on another page first: the $860.00 is saved, and it says so.

        The balance moves, which alone acknowledges nothing.
        """
        window = _window(client, card, "860.00")
        _true_up(card, "850.00", _JAN_28)
        tick_the_purchases(card)

        saved = _answered(client, window, **_ticks(bought[0]))

        assert saved.status_code == 200
        assert "1 of what you ticked had already been ticked elsewhere." in _says(
            saved.get_data(as_text=True),
        )

    def test_all_ticks_landing_says_nothing(self, client, card, bought):
        """The control: $850.00 typed again, which the acknowledgement names."""
        _true_up(card, "850.00", _JAN_28)

        saved = _answered(client, _window(client, card, "850.00"), **_ticks(*bought))

        assert saved.status_code == 200
        assert "ticked elsewhere" not in saved.get_data(as_text=True)

    @pytest.mark.parametrize("while_ticking", [True, False])
    def test_an_amount_the_list_cannot_take(
        self, client, seed_user, seed_periods, card, while_ticking,
    ):
        """A bill on the card ticked at -$5.00: the whole window again, saying why."""
        bill = _bill(seed_user, seed_periods[1], card)
        words = self._drawn_again(client, card, bill, "-5.00", while_ticking)
        assert "Must be greater than or equal to 0" in words and "Nothing was saved." in words

    @pytest.mark.parametrize("while_ticking", [True, False])
    def test_a_bill_changed_as_it_was_written(  # pylint: disable=too-many-arguments
        self, client, seed_user, seed_periods, card, monkeypatch, *, while_ticking,
    ):
        """Another connection's change lands as the bill is settled: a refusal, not a crash.

        Pylint: ``too-many-arguments`` -- the five fixtures the race stands on, and its case.
        """
        bill = _bill(seed_user, seed_periods[1], card)
        bill_id, settle = bill.id, transaction_service.settle_transaction

        def changed_first(row, *args, **kwargs):
            with db.engine.connect() as other:
                other.execute(text(
                    "UPDATE budget.transactions SET version_id = version_id + 1 WHERE id = :id"
                ), {"id": bill_id})
                other.commit()
            return settle(row, *args, **kwargs)

        monkeypatch.setattr(transaction_service, "settle_transaction", changed_first)
        assert "changed while you were reconciling" in self._drawn_again(
            client, card, bill, "90.00", while_ticking,
        )

    @staticmethod
    def _drawn_again(client, card, bill, amount, while_ticking):
        """Tick *bill* at *amount*; what the window drawn again says, nothing stored."""
        window = _window(client, card, "500.00")
        assert ("transaction_ids", str(bill.id)) in reconcile_offerable(window)
        posted = MultiDict(press(
            window, _SAVE, transaction_ids=[str(bill.id)],
            **{f"settled_amount-{bill.id}": amount},
        ).posted)
        before = _stored(card)

        response = (
            client.post(f"/accounts/{card.id}/balance-questions", data=posted, headers=_HX)
            if while_ticking
            else client.patch(f"/accounts/{card.id}/true-up", data=posted, headers=_HX)
        )

        html = response.get_data(as_text=True)
        assert response.status_code == 400
        assert response.headers["Shekel-Designed-Fragment"] == "1"
        assert response.headers["HX-Retarget"] == "#card-balance-window"
        assert response.headers["HX-Reswap"] == "outerHTML"
        assert html.lstrip().startswith('<form class="modal-content" id="card-balance-window"')
        assert ("transaction_ids", str(bill.id)) in reconcile_offerable(html)
        assert html.count("autofocus") == 1
        db.session.expire_all()
        assert _stored(card) == before
        assert is_projected(db.session.get(Transaction, bill.id))
        return _says(html)

    def test_a_day_that_can_no_longer_be_typed(self, client, card, bought):
        """Said in the form, where the day is typed."""
        window = _window(client, card, "850.00")
        posted = {
            **press(window, _SAVE, **_ticks(*bought)).posted, "observed_on": ["2026-02-13"],
        }

        response = client.patch(
            f"/accounts/{card.id}/true-up", data=MultiDict(posted), headers=_HX,
        )

        assert response.status_code == 400
        assert "HX-Retarget" not in response.headers
        assert f'id="anchor-editor-{card.id}"' in response.get_data(as_text=True)


class TestWhoMayAsk:
    """``/balance-questions`` is a card's, and its owner's."""

    _TYPED = {"anchor_balance": "250.00", "asks_owed": "true", "payments_shown": "true"}

    def test_a_card(self, client, card):
        """The control: it answers."""
        assert client.post(
            f"/accounts/{card.id}/balance-questions", data=self._TYPED,
        ).status_code == 200

    def test_checking(self, client, seed_user):
        """Its save asks nothing."""
        assert client.post(
            f"/accounts/{seed_user['account'].id}/balance-questions", data=self._TYPED,
        ).status_code == 404

    def test_another_owners_card(self, client, second_user):
        """Not found, as a card that is not there."""
        theirs = _card(second_user)
        assert client.post(
            f"/accounts/{theirs.id}/balance-questions", data=self._TYPED,
        ).status_code == 404

    def test_a_figure_it_cannot_read(self, client, card):
        """Refused by the save's own schema."""
        assert client.post(
            f"/accounts/{card.id}/balance-questions", data={**self._TYPED, "anchor_balance": ""},
        ).status_code == 400
