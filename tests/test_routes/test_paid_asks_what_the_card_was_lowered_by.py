"""
Shekel Budget App -- every way of marking a card's payment Paid asks how much was sent

step#7183, task#7213 (**ruling#7208**, "The question in the popup").  A balance typed for a card is
lower than its records come to, and an automatic payment nobody marked Paid could be why.  That
payment now asks only for what the balance left, so Paid would record too little: each way of
marking it Paid asks first whether the balance already had it, and how much was sent.

**The one example** is ``test_the_cards_page_asks_about_a_payment``'s: the balance is $250.00 for
Jan 28, $600.00 lower than the $850.00 the records come to, and $600.00 was sent on Jan 27.  By
hand checking ends at 1,000 - 600 - 250 = $150.00 where the balance had the payment, and at
1,000 - 250 = $750.00 where a refund brought the card down.

**The failing control**, measured at 9f48390ef: Paid on the grid, in the popup and on checking's
list each recorded the $250.00 it asks, and checking read $750.00 with the $600.00 sent.

Every request posts what the page rendered, with what a person ticked or typed over it.
"""

import json
import re
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.unexplained_drop_answer import UnexplainedDropAnswer
from app.utils.balance_predicates import is_projected
from tests._cards import tick_the_purchases
from tests._events import all_events, event_of, events_of, side_on
from tests._form_controls import BrowserHoldsThePress, press
from tests.test_routes._statement_forms import form_fields, reconcile_offerable
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import _says
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _checking_typed,
)
from tests.test_routes.test_card_repeating_row_moved import _row_of
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_routes.test_one_window_after_a_cards_balance import (  # pylint: disable=unused-import
    _bought,
    _client,
    _ends_at,
    _last_balance,
    _on_jan_28,
    _the_card,
    _the_payoff_sent,
)
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_routes.test_the_cards_page_asks_about_a_payment import (  # pylint: disable=unused-import
    _box,
    _page,
    _ticked,
    _typed,
)
from tests.test_services.test_card_bill_counts_from_its_date import (
    _envelope,
    _swipe,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _true_up,
)

_JAN_5 = date(2026, 1, 5)
_JAN_6 = date(2026, 1, 6)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_30 = date(2026, 1, 30)

_LEAD = (
    "You typed $250.00 owed for Jan 28 . That is $600.00 less than your records come to, "
    "and no payment is recorded for it."
)
_ASKS = f"{_LEAD} Is the payment “Pay the Visa” (Jan 30) already in this balance?"
_WAITS = (
    "Not marked Paid yet. Say whether this payment is already in the balance you typed for "
    "the card."
)
_NO_AMOUNT = "Nothing was saved. Enter the amount you sent. It must be more than $0.00."
_CHANGED = (
    "Nothing was saved: this page was out of date. What the card's balance is lower than your "
    "records by has changed since it asked."
)
_YES = pytest.mark.parametrize("already_in", [True, False], ids=["yes", "no"])


def _popup(client, row, query=""):
    """*row*'s popup, opened from checking's cell on the grid."""
    response = client.get(
        f"/transfers/{row.id}/full-edit?leg_account_id={row.from_account_id}{query}",
    )
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _choice(html, already_in, name="balance_answer"):
    """What the question *name* in *html* posts for Yes or No, as the page draws it."""
    says = "in" if already_in else "out"
    (value,) = re.findall(rf'name="{name}" id="[^"]*"\s+value="({says}-[^"]*)"', html)
    return value


def _said(html, already_in, **typed):
    """An answer to *html*'s question; a Yes was sent on Jan 27 for what is filled in."""
    answer = {"balance_answer": _choice(html, already_in)}
    if already_in:
        answer["balance_sent_on"] = _JAN_27.isoformat()
    return {**answer, **typed}


def _sent(client, pressed):
    """Send *pressed*, and re-read everything."""
    response = pressed.send(client)
    db.session.expire_all()
    return response


def _refused(client, pressed):
    """:func:`_sent`, expecting nothing stored; what the page then says."""
    before = all_events()
    response = _sent(client, pressed)
    assert response.status_code == 400
    assert all_events() == before
    assert db.session.query(UnexplainedDropAnswer).count() == 0
    return _says(response.get_data(as_text=True))


def _is_paid(payment, card, amount):
    """Assert the last balance holds *payment*, Paid for *amount* and sent on Jan 27."""
    moved = event_of(payment)
    assert moved.amount == Decimal(amount)
    assert side_on(moved, card).in_balance_id == _last_balance(card)
    assert {side.bank_day.day for side in moved.sides} == {_JAN_27}


@pytest.mark.usefixtures("ticked")
class TestPaidOnTheGrid:
    """One click, which has nowhere to answer."""

    def test_it_opens_the_popup(self, client, payment, ends_at):
        """Nothing is saved.  The popup it opens says so and asks, with neither chosen."""
        checking = payment.from_account_id
        response = client.post(
            f"/transfers/instance/{payment.id}/mark-done",
            data={"leg_account_id": str(checking)},
        )

        assert (response.status_code, response.data) == (400, b"")
        assert json.loads(response.headers["HX-Trigger"]) == {
            "askBeforePaid": {"xferId": payment.id, "legAccountId": checking},
        }
        db.session.expire_all()
        assert is_projected(payment) and payment.after_balance_id is None
        assert ends_at() == Decimal("750.00")

        popup = _popup(client, payment, "&paid_waits=1")
        assert _WAITS in _says(popup) and _ASKS in _says(popup)
        with pytest.raises(BrowserHoldsThePress, match="balance_answer"):
            press(popup, "Save")

    @_YES
    def test_the_popup_it_opens_marks_it_paid(self, client, card, payment, ends_at, already_in):
        """Yes for the $600.00.  No for the $250.00 it asks, which comes after that balance."""
        popup = _popup(client, payment, "&paid_waits=1")

        assert _sent(
            client, press(popup, "Save", **_said(popup, already_in)),
        ).status_code == 200

        assert payment.status_id == ref_cache.status_id(StatusEnum.DONE)
        if already_in:
            _is_paid(payment, card, "600.00")
        else:
            assert event_of(payment).amount == Decimal("250.00")
            assert side_on(event_of(payment), card).after_balance_id == _last_balance(card)
        assert ends_at() == Decimal("150.00" if already_in else "750.00")
        assert _box(_page(client, card)) is None


def test_a_balance_the_ticks_explain_marks_it_paid_at_once(client, card, payment, bought):
    """$850.00 typed and both ticked: one click, for the $850.00 it asks."""
    assert bought
    _true_up(card, "850.00", _JAN_28)
    tick_the_purchases(card)

    response = client.post(f"/transfers/instance/{payment.id}/mark-done", data={})

    assert response.status_code == 200
    db.session.expire_all()
    assert event_of(payment).amount == Decimal("850.00")
    assert "Is the payment" not in _says(_popup(client, payment))


@pytest.mark.usefixtures("ticked")
class TestThePopup:
    """The question stands open in the payment's popup, over whatever he came to do there."""

    def test_what_it_shows(self, client, payment):
        """The $600.00 is filled in, beside what it was set to pay and what it asks now."""
        popup = _popup(client, payment)

        assert _ASKS in _says(popup)
        assert "Before you typed this balance, it was set to pay $850.00 ." in _says(popup)
        assert (
            "It stays unpaid, still to leave Checking. If a refund brought the card down, add "
            "it to the card."
        ) in _says(popup)
        said = press(popup, "Save", **_said(popup, True)).posted
        assert said["balance_sent_amount"] == ["600.00"]
        assert said["amount"] == ["250.00"]

    @pytest.mark.parametrize("button", ["Save", "Paid"])
    def test_yes(self, client, card, payment, ends_at, button):
        """Paid for the $600.00 on Jan 27, on both accounts, and nothing more is asked."""
        popup = _popup(client, payment)

        assert _sent(client, press(popup, button, **_said(popup, True))).status_code == 200

        _is_paid(payment, card, "600.00")
        assert ends_at() == Decimal("150.00")
        assert _box(_page(client, card)) is None

    def test_no(self, client, card, payment, ends_at):
        """It stays unpaid at $250.00.  With no other to ask about, that is kept."""
        popup = _popup(client, payment)

        assert _sent(client, press(popup, "Save", **_said(popup, False))).status_code == 200

        assert is_projected(payment)
        assert payment.after_balance_id == _last_balance(card)
        assert ends_at() == Decimal("750.00")
        page = _page(client, card)
        assert _box(page) is None and "card-band-true-ups" not in page

    def test_no_and_paid(self, client, card, payment, ends_at):
        """Marked Paid for the $250.00 it asks, which that balance did not have."""
        popup = _popup(client, payment)

        assert _sent(client, press(popup, "Paid", **_said(popup, False))).status_code == 200

        assert event_of(payment).amount == Decimal("250.00")
        assert side_on(event_of(payment), card).after_balance_id == _last_balance(card)
        assert ends_at() == Decimal("750.00")
        assert _box(_page(client, card)) is None

    def test_a_no_changed_to_yes(self, client, card, payment, ends_at):
        """The popup still asks, his No chosen, and a Yes there is the answer from then on."""
        popup = _popup(client, payment)
        _sent(client, press(popup, "Save", **_said(popup, False)))
        again = _popup(client, payment)
        assert _ASKS in _says(again)
        assert press(again, "Save").posted["balance_answer"] == [_choice(again, False)]

        assert _sent(client, press(again, "Save", **_said(again, True))).status_code == 200

        _is_paid(payment, card, "600.00")
        assert ends_at() == Decimal("150.00")
        assert db.session.query(UnexplainedDropAnswer).count() == 0

    def test_a_no_saved_again_changes_nothing(self, client, card, payment):
        """His No rides every later save of the popup, and one row says it."""
        for notes in ("first", "second"):
            popup = _popup(client, payment)
            assert _sent(
                client, press(popup, "Save", **_said(popup, False), notes=notes),
            ).status_code == 200

        assert payment.notes == "second"
        (kept,) = db.session.query(UnexplainedDropAnswer).all()
        assert kept.anchor_id == _last_balance(card)

    def test_a_note_saves_while_it_waits(self, client, card, payment, ends_at):
        """Only Paid waits (**ruling#7208**, 4A): the note is kept, and the page still asks."""
        assert _sent(
            client, press(_popup(client, payment), "Save", notes="Sent from my phone"),
        ).status_code == 200

        assert payment.notes == "Sent from my phone"
        assert is_projected(payment) and payment.after_balance_id is None
        assert _ASKS in _says(_popup(client, payment))
        assert _box(_page(client, card)) is not None
        assert ends_at() == Decimal("750.00")

    def test_paid_waits_for_the_answer(self, client, payment):
        """Paid with neither chosen: nothing is saved, and the popup it draws holds the save."""
        before = all_events()

        response = _sent(client, press(_popup(client, payment), "Paid"))

        assert response.status_code == 400
        assert all_events() == before and is_projected(payment)
        drawn = response.get_data(as_text=True)
        assert _WAITS in _says(drawn) and _ASKS in _says(drawn)
        with pytest.raises(BrowserHoldsThePress, match="balance_answer"):
            press(drawn, "Save")

    def test_an_amount_typed_over_it_waits_too(self, client, payment):
        """$300.00 typed over what the card works out (**ruling#7164**), with neither chosen.

        The browser holds it, and a post from anything else is refused.
        """
        popup = _popup(client, payment)
        with pytest.raises(BrowserHoldsThePress, match="balance_answer"):
            press(popup, "Save", amount="300.00")
        crafted = press(popup, "Save")
        crafted.posted["amount"] = ["300.00"]

        assert "Nothing was saved. Say whether this payment is already in" in _refused(
            client, crafted,
        )
        assert is_projected(payment) and payment.amount is None

    @pytest.mark.parametrize("sent", ["", "0.00"])
    def test_a_yes_with_no_amount(self, client, payment, sent):
        """The browser holds it, and a post from anything else is refused."""
        popup = _popup(client, payment)
        with pytest.raises(BrowserHoldsThePress, match="balance_sent_amount"):
            press(popup, "Save", **_said(popup, True, balance_sent_amount=sent))
        crafted = press(popup, "Save", **_said(popup, True))
        crafted.posted["balance_sent_amount"] = [sent]

        assert _NO_AMOUNT in _refused(client, crafted)
        assert is_projected(payment)

    def test_a_different_amount_in_each_box(self, client, payment):
        """$300.00 typed over the payment and $600.00 under Yes: neither is taken."""
        popup = _popup(client, payment)

        assert (
            "Nothing was saved. The payment's amount says $300.00 and the amount you sent "
            "says $600.00. Make them the same."
        ) in _refused(client, press(popup, "Save", **_said(popup, True, amount="300.00")))
        assert is_projected(payment) and payment.amount is None

    def test_the_same_amount_in_each_box(self, client, card, payment, ends_at):
        """$600.00 in both is one amount said twice."""
        popup = _popup(client, payment)

        assert _sent(
            client, press(popup, "Save", **_said(popup, True, amount="600.00")),
        ).status_code == 200

        _is_paid(payment, card, "600.00")
        assert ends_at() == Decimal("150.00")

    @_YES
    def test_what_is_unexplained_changed_since(  # pylint: disable=too-many-arguments
        self, client, seed_user, seed_periods, card, payment, *, already_in,
    ):
        """$50.00 more is ticked: the answer was about $600.00, so $650.00 is asked about.

        Pylint: ``too-many-arguments`` -- the example's fixtures, and the answer.
        """
        popup = _popup(client, payment)
        _swipe(
            seed_user, _envelope(seed_user, seed_periods[1], "50.00"), card, "50.00", _JAN_22,
        )
        tick_the_purchases(card)

        said = _refused(client, press(popup, "Save", **_said(popup, already_in)))

        assert _CHANGED in said
        assert "That is $650.00 less than your records come to" in said
        assert is_projected(payment) and payment.after_balance_id is None

    def test_another_balance_typed_since(self, client, card, payment):
        """$300.00 typed for the same day, $50.00 more than before, so $550.00 is unexplained."""
        popup = _popup(client, payment)
        _true_up(card, "300.00", _JAN_28)

        said = _refused(client, press(popup, "Save", **_said(popup, True)))

        assert "The balance it asked about is no longer the last one typed" in said
        assert (
            "Counting the balances you typed before it, the card has come down $550.00 more than "
            "your records explain"
        ) in said
        assert is_projected(payment)


class TestTwoPaymentsItCouldBe:
    """$500.00 set for Jan 16 and $800.00 for Jan 30, both sent, and $0.00 typed for Jan 28.

    Each asks for $0.00 since.  Checking holds $1,000.00: 1,000 - 500 - 800 = -$300.00.
    """

    @pytest.fixture(name="both")
    def _both(self, seed_user, seed_periods, card):
        """The two payments, the purchases they pay ticked after the balance."""
        payoff = _payoff(seed_user, card)
        for period, amount, day in ((0, "500.00", _JAN_5), (1, "800.00", _JAN_20)):
            _swipe(
                seed_user, _envelope(seed_user, seed_periods[period], amount), card, amount,
                day,
            )
        _true_up(card, "0.00", _JAN_28)
        tick_the_purchases(card)
        return _row_of(payoff, _JAN_16), _row_of(payoff, _JAN_30)

    @pytest.mark.parametrize("first", [0, 1], ids=["the_older_first", "the_later_first"])
    def test_each_asks_about_itself(self, client, card, both, ends_at, first):
        """Paid on either asks for what that one was set to pay, and then the other asks.

        Jan 30's $800.00 recorded first pays the older purchases, so Jan 16's is set to pay
        nothing.  Its question fills in the $500.00 left and says nothing of what it was set to.
        """
        amounts = ("500.00", "800.00")
        for which in (first, 1 - first):
            payment = both[which]
            assert client.post(
                f"/transfers/instance/{payment.id}/mark-done", data={},
            ).status_code == 400
            popup = _popup(client, payment, "&paid_waits=1")
            assert ("it was set to pay" in _says(popup)) is (first in (which, 0))
            pressed = press(popup, "Save", **_said(popup, True))
            assert pressed.posted["balance_sent_amount"] == [amounts[which]]
            assert _sent(client, pressed).status_code == 200
            _is_paid(payment, card, amounts[which])

        assert ends_at() == Decimal("-300.00")
        assert _box(_page(client, card)) is None

    def test_a_no_about_one_leaves_the_other_asking(self, client, card, both, ends_at):
        """Jan 30's was not it: the page still asks about Jan 16's, and $800.00 is a refund.

        1,000 - 500 = $500.00.
        """
        popup = _popup(client, both[1])
        assert _sent(client, press(popup, "Save", **_said(popup, False))).status_code == 200
        assert db.session.query(UnexplainedDropAnswer).count() == 0
        assert _box(_page(client, card)) is not None

        popup = _popup(client, both[0])
        assert _sent(client, press(popup, "Save", **_said(popup, True))).status_code == 200

        _is_paid(both[0], card, "500.00")
        assert ends_at() == Decimal("500.00")
        assert _box(_page(client, card)) is None
        (kept,) = db.session.query(UnexplainedDropAnswer).all()
        assert kept.anchor_id == _last_balance(card)


class _List:
    """An account's "Has your bank taken these yet?" list, as its page posts it."""

    def __init__(self, client, account):
        """Open *account*'s list."""
        self.client = client
        self.url = f"/accounts/{account.id}/reconcile"
        response = client.get(self.url)
        assert response.status_code == 200
        self.html = response.get_data(as_text=True)

    def saves(self, *ticks, **typed):
        """Save with *ticks* added and *typed* over the boxes, ``__`` for ``-``.

        Returns:
            ``(status, what the page says)``.
        """
        typed = {name.replace("__", "-"): value for name, value in typed.items()}
        response = self.client.post(self.url, data=MultiDict([
            *(pair for pair in form_fields(self.html, self.url, attribute="hx-post")
              if pair[0] not in typed),
            *ticks, *typed.items(),
        ]))
        db.session.expire_all()
        return response.status_code, _says(response.get_data(as_text=True))


def _tick(payment):
    """What ticking *payment* posts."""
    return "transfer_ids", str(payment.id)


@pytest.fixture(name="overdue")
def _overdue(seed_user, seed_periods, card):
    """Jan 16's payment, set to pay the $600.00, before anything is ticked.

    A list offers a payment from the day it is due, so here the example runs earlier: $200.00
    typed for Jan 5 and $400.00 bought Jan 6, all $600.00 sent on Jan 27, then $250.00 bought and
    $250.00 typed for Jan 28.
    """
    _true_up(card, "200.00", _JAN_5)
    payoff = _payoff(seed_user, card)
    for period, amount, day in ((0, "400.00", _JAN_6), (1, "250.00", _JAN_27)):
        _swipe(
            seed_user, _envelope(seed_user, seed_periods[period], amount), card, amount, day,
        )
    _true_up(card, "250.00", _JAN_28)
    return _row_of(payoff, _JAN_16)


class TestTheListOnChecking:
    """Ticking a payment on checking's list marks it Paid, so it asks there too."""

    @pytest.fixture(name="payment")
    def _payment(self, card, overdue):
        """Jan 16's, once the ticks leave the $600.00 unexplained."""
        tick_the_purchases(card)
        return overdue

    @pytest.fixture(name="listed")
    def _listed(self, client, seed_user, payment):  # pylint: disable=unused-argument
        """Checking's list, once the $400.00 its website shows is typed for Jan 28.

        Pylint: ``unused-argument`` -- *payment* is the card's half, made first.
        """
        _checking_typed(seed_user, "400.00", _JAN_28)
        return _List(client, seed_user["account"])

    def _answers(self, listed, payment, already_in, **typed):
        """What answering *payment*'s question on *listed* posts, as it is drawn."""
        name = f"transfer_balance_answer-{payment.id}"
        said = {f"transfer_balance_answer__{payment.id}": _choice(
            listed.html, already_in, name,
        )}
        if already_in:
            (drawn,) = re.findall(
                rf'name="transfer_sent_amount-{payment.id}"[^>]*value="([^"]*)"', listed.html,
            )
            said[f"transfer_sent_amount__{payment.id}"] = drawn
        return {**said, **typed}

    def test_what_it_shows(self, listed, payment):
        """The lead, and the $600.00 under Yes with no day: the tick says when."""
        said = _says(listed.html)

        assert _tick(payment) in reconcile_offerable(listed.html)
        assert f"{_LEAD} Is this payment already in that balance?" in said
        assert "it was set to pay $600.00 ." in said
        assert self._answers(listed, payment, True)[
            f"transfer_sent_amount__{payment.id}"
        ] == "600.00"
        assert "balance_sent_on" not in listed.html

    def test_yes(self, listed, card, payment, ends_at):
        """Paid for the $600.00, though the row's own box still says $250.00."""
        assert listed.saves(
            _tick(payment), **self._answers(listed, payment, True),
        )[0] == 200

        moved = event_of(payment)
        assert moved.amount == Decimal("600.00")
        assert side_on(moved, card).in_balance_id == _last_balance(card)
        assert ends_at() == Decimal("150.00")

    def test_no(self, listed, card, payment, ends_at):
        """Paid for the $250.00 it asks, after the card's balance: 1,000 - 250 = $750.00."""
        assert listed.saves(
            _tick(payment), **self._answers(listed, payment, False),
        )[0] == 200

        moved = event_of(payment)
        assert moved.amount == Decimal("250.00")
        assert side_on(moved, card).after_balance_id == _last_balance(card)
        assert ends_at() == Decimal("750.00")

    def test_ticked_and_not_answered(self, listed, payment):
        """The browser holds both choices once it is ticked, and a post without one is refused."""
        choices = re.findall(
            rf'<input[^>]*name="transfer_balance_answer-{payment.id}"[^>]*>', listed.html,
        )
        assert [" required" in choice for choice in choices] == [True, True]

        status, said = listed.saves(_tick(payment))

        assert status == 400
        assert "Say whether this payment is already in the balance you typed" in said
        assert is_projected(payment)

    @pytest.mark.parametrize(("box", "typed", "says"), [
        ("transfer_sent_amount", "", _NO_AMOUNT),
        ("transfer_sent_amount", "0.00", _NO_AMOUNT),
        ("transfer_amount", "300.00", (
            "Nothing was saved. The payment's amount says $300.00 and the amount you sent "
            "says $600.00. Make them the same."
        )),
    ])
    def test_an_amount_that_cannot_be(self, listed, payment, *, box, typed, says):
        """None under Yes, or a different one in the row's own box: nothing is saved."""
        status, said = listed.saves(_tick(payment), **self._answers(
            listed, payment, True, **{f"{box}__{payment.id}": typed},
        ))

        assert status == 400
        assert says in said
        assert is_projected(payment)

    def test_unticked_it_waits(self, listed, card, payment):
        """His answer is on a row he left unticked, so neither is stored."""
        assert listed.saves(**self._answers(listed, payment, False))[0] == 200

        assert is_projected(payment) and payment.after_balance_id is None
        assert db.session.query(UnexplainedDropAnswer).count() == 0
        assert _last_balance(card)


class TestTheCardsOwnList:
    """A tick there is a Yes, and says no amount, so the page's question takes its place."""

    _LEFT_OUT = (
        "Nothing was saved. This card's balance is lower than your records come to, and a "
        "payment you ticked could be why. Leave that payment unticked: the card's page asks "
        "about it, and how much you sent."
    )

    @pytest.fixture(name="listed")
    def _listed(self, client, card, overdue):
        """The card's list as drawn before the purchases are ticked, the payment on it."""
        listed = _List(client, card)
        assert _tick(overdue) in reconcile_offerable(listed.html)
        return listed

    @pytest.mark.usefixtures("listed")
    def test_it_leaves_the_payment_out(self, client, card, overdue):
        """Offered while nothing is unexplained, and not once the ticks show the $600.00."""
        tick_the_purchases(card)

        assert _tick(overdue) not in reconcile_offerable(_List(client, card).html)
        assert _box(_page(client, card)) is not None

    def test_a_tick_from_a_page_drawn_before(self, listed, card, overdue):
        """Refused, saying where it is asked about."""
        tick_the_purchases(card)

        status, said = listed.saves(_tick(overdue))

        assert status == 400
        assert self._LEFT_OUT in said
        assert is_projected(overdue)

    def test_ticked_with_the_purchases_that_show_it(self, client, listed, card, overdue):
        """Refused whole.  The purchases alone are saved, and then the page asks."""
        purchases = sorted(
            pair for pair in reconcile_offerable(listed.html) if pair[0] == "entry_ids"
        )
        assert len(purchases) == 2

        status, said = listed.saves(*purchases, _tick(overdue))
        assert status == 400
        assert self._LEFT_OUT in said
        assert is_projected(overdue) and not events_of(overdue)
        assert _box(_page(client, card)) is None, "no purchase was ticked either"

        assert listed.saves(*purchases)[0] == 200
        assert "Is the payment" in _says(_box(_page(client, card)))
