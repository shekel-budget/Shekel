"""The grid says, under an account's balance, what may already have left it for a card.

While a card's balance is lower than the records come to, the card's page asks whether a
payment was sent early.  Until he answers, the account that payment leaves reads too high, and
an import can bring the question up with no window of its own.  So the grid notes it under
that account's balance and goes to the page that asks (ruling#7208, 3B; step#7183).

**The example** is ``test_the_cards_page_asks_about_a_payment``'s: $250.00 typed for Jan 28 is
$600.00 less than the $850.00 the records come to, and Jan 30's payment was set to pay $850.00.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.transfer_service import MayBeSent, may_be_sent_from
from tests._cards import tick_the_purchases
from tests._form_controls import press
from tests._grid_reads import by_id, grid_page, read_address, read_again, whole
from tests._test_helpers import create_hysa_account
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.page import parsed
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import _says
from tests.test_routes.test_card_repeating_row_moved import _row_of
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_routes.test_one_window_after_a_cards_balance import (  # pylint: disable=unused-import
    _bought,
    _choice,
    _client,
    _on_jan_28,
    _says_yes,
    _the_card,
    _the_payoff_sent,
)
# Pylint: ``unused-import`` -- as above.
from tests.test_routes.test_the_cards_page_asks_about_a_payment import (  # pylint: disable=unused-import
    _box,
    _page,
    _saved,
    _ticked,
    _typed,
)
from tests.test_routes.test_paid_asks_what_the_card_was_lowered_by import (
    _popup,
    _said,
    _sent,
)
from tests.test_services.test_card_bill_counts_from_its_date import _envelope, _swipe
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _scheduled,
    _true_up,
)
from tests.test_services.test_card_payment_price import (
    _card,
    _one_off,
    _spend,
    _works_out,
)

_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_28 = date(2026, 1, 28)

_NOTE = "$600.00 may already be sent to Visa"


def _note(page):
    """What *page* holds under the balance: the element that asks for it again."""
    return dict(by_id(parsed(page)))["waiting-payments"]


def _lines(client, account=None):
    """Each line of the note on the grid of *account*, checking's by default: (words, address).

    What a change draws again is asserted to be what the page drew.
    """
    page = grid_page(client, "" if account is None else f"?account_id={account.id}")
    again = read_again(client, read_address(page, "waiting-payments"))
    assert again.status_code == 200
    answer = again.get_data(as_text=True)
    assert whole(parsed(answer))[2] == whole(_note(page))[2]
    return [
        (_says(link).strip(), re.search(r'href="([^"]*)"', link).group(1))
        for link in re.findall(r"<a .*?</a>", answer, re.DOTALL)
    ]


def _may_be_sent(account):
    """What the note is drawn from."""
    db.session.expire_all()
    return may_be_sent_from(account, BalanceContext.build(account.user_id))


def _paid_from(seed_user, card, account):
    """An automatic payoff of *card* from *account*, each payday."""
    return _works_out(seed_user, card, CardPaymentModeEnum.CARD_BALANCE, paid_from=account)


@pytest.mark.usefixtures("typed")
def test_it_waits_with_the_question(client, card, payment):
    """Nothing before the ticks.  Once they show the $600.00, the note, to the card's page."""
    assert _lines(client) == []

    tick_the_purchases(card)
    assert _lines(client) == [(_NOTE, f"/accounts/{card.id}/card")]
    assert _box(client.get(_lines(client)[0][1]).get_data(as_text=True)) is not None
    assert payment.from_account_id != card.id
    assert _lines(client, card) == [], "the card's own grid"


@pytest.mark.usefixtures("ticked")
@pytest.mark.parametrize("already_in", [True, False], ids=["yes", "no"])
def test_an_answer_takes_it_away(client, card, payment, already_in):
    """Yes, the $600.00 sent on Jan 27, or No: the page asks nothing and the note is gone."""
    box = _box(_page(client, card))
    said = _says_yes(box, payment) if already_in else _choice(box, payment, "out")

    assert _saved(client, box, **said).status_code == 204
    assert _lines(client) == []


@pytest.mark.usefixtures("seed_periods")
def test_it_asks_for_itself_and_is_never_replaced(client):
    """With nothing waiting it is there and empty, so a change made here can fill it."""
    note = _note(grid_page(client))

    assert not whole(note)[2]
    assert {
        name: note.attributes[name] for name in ("hx-trigger", "hx-swap", "hx-sync")
    } == {
        "hx-trigger": "balanceChanged from:body",
        "hx-swap": "innerHTML",
        "hx-sync": "this:replace",
    }
    assert "hx-target" not in note.attributes


class TestHowMuch:
    """The smaller of what the card is lower by and what its payments here were set to pay."""

    def test_the_payment_was_set_to_pay_less(self, client, seed_user, seed_periods, card):
        """$900.00 is missing and the statement's payment was set to pay $800.00: $800.00.

        $800.00 of Jan 3 is on the Jan 5 statement, due Jan 27, and $100.00 of Jan 10 is on
        the next, whose payment is out of reach.  $0.00 is typed for Jan 28.  The card's page
        fills in the same $800.00.
        """
        _scheduled(seed_user, card)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        _spend(seed_user, card, seed_periods[0], "100.00", _JAN_10)
        _true_up(card, "0.00", _JAN_28)

        assert _may_be_sent(seed_user["account"]) == (
            MayBeSent(card.id, "Visa", Decimal("800.00")),
        )
        box = _box(_page(client, card))
        assert "$900.00 less than your records come to" in _says(box)
        assert re.search(r'name="payment_amount-[^"]*"[^>]*value="800.00"', box)

    def test_two_payments_count_together(self, client, seed_user, seed_periods, card):
        """$500.00 of Jan 16 and $800.00 of Jan 30, both sent: $1,300.00, then what is left.

        $500.00 bought Jan 5 and $800.00 bought Jan 20, and $0.00 typed for Jan 28.  Jan 16's
        marked Paid from its popup, in the balance, leaves 1,300 - 500 = $800.00.
        """
        payoff = _payoff(seed_user, card)
        for period, amount, day in ((0, "500.00", _JAN_5), (1, "800.00", _JAN_20)):
            _swipe(
                seed_user, _envelope(seed_user, seed_periods[period], amount), card, amount,
                day,
            )
        _true_up(card, "0.00", _JAN_28)
        tick_the_purchases(card)
        assert [words for words, _ in _lines(client)] == [
            "$1,300.00 may already be sent to Visa",
        ]

        popup = _popup(client, _row_of(payoff, _JAN_16), "&paid_waits=1")
        assert _sent(client, press(popup, "Save", **_said(popup, True))).status_code == 200
        assert [words for words, _ in _lines(client)] == [
            "$800.00 may already be sent to Visa",
        ]


class TestWhichAccount:
    """The note is under the balance of the account the payment leaves, and of no other."""

    def test_a_payment_from_savings(self, client, seed_user, seed_periods, card):
        """On the grid of savings, whose typed balance is its own, and not on checking's.

        The balance's cell there is the one that does not read itself again, so the note's
        own read is what a change is seen by.
        """
        savings = create_hysa_account(
            seed_user, db.session, seed_periods[0], Decimal("1000.00"), apy=Decimal("0.00000"),
        )
        _paid_from(seed_user, card, savings)
        _spend(seed_user, card, seed_periods[1], "600.00", _JAN_20)
        _true_up(card, "0.00", _JAN_28)

        assert 'id="anchor-cell"' not in grid_page(client, f"?account_id={savings.id}")
        assert _lines(client, savings) == [(_NOTE, f"/accounts/{card.id}/card")]
        assert _lines(client) == []

    def test_one_card_paid_from_two(self, seed_user, seed_periods, card):
        """Each account's own payments: $550.00 from savings and $50.00 from checking.

        $600.00 bought Jan 20 is missing.  Checking sends $50.00 on Feb 6, in Jan 30's
        paycheck, so the automatic payment from savings was set to pay the rest of what is
        owed, 600 - 50 = $550.00
        (``test_card_payment_price``: "$100 placed Jan 16 beside $500 owed: the row is $400").
        """
        savings = create_hysa_account(
            seed_user, db.session, seed_periods[0], Decimal("1000.00"), apy=Decimal("0.00000"),
        )
        _paid_from(seed_user, card, savings)
        _spend(seed_user, card, seed_periods[1], "600.00", _JAN_20)
        _one_off(seed_user, card, seed_periods[2], "50.00", date(2026, 2, 6))
        _true_up(card, "0.00", _JAN_28)

        assert [
            _may_be_sent(account) for account in (savings, seed_user["account"])
        ] == [
            (MayBeSent(card.id, "Visa", Decimal("550.00")),),
            (MayBeSent(card.id, "Visa", Decimal("50.00")),),
        ]

    def test_each_card_has_a_line(self, client, seed_user, seed_periods, card):
        """$600.00 to the Amex and $200.00 to the Visa: two lines, by name."""
        card.name = "Amex"
        db.session.commit()
        cards = (card, _card(seed_user))
        for one, amount in zip(cards, ("600.00", "200.00"), strict=True):
            _payoff(seed_user, one).name = f"Pay the {one.name}"
            db.session.commit()
            _spend(seed_user, one, seed_periods[1], amount, _JAN_20)
            _true_up(one, "0.00", _JAN_28)

        assert _lines(client) == [
            ("$600.00 may already be sent to Amex", f"/accounts/{cards[0].id}/card"),
            ("$200.00 may already be sent to Visa", f"/accounts/{cards[1].id}/card"),
        ]

    def test_no_payment_planned(self, client, seed_user, seed_periods, card):
        """The card is $600.00 lower and nothing is planned to it: its own page says that."""
        _spend(seed_user, card, seed_periods[1], "600.00", _JAN_20)
        _true_up(card, "0.00", _JAN_28)

        assert (
            "The balance went down $600.00 by Jan 28 with no payment recorded."
        ) in _says(_page(client, card))
        assert _lines(client) == []

    def test_one_planned_too_far_on(self, client, seed_user, seed_periods, card):
        """$50.00 planned for Feb 27 is not asked about at Jan 28's balance, so no line."""
        _spend(seed_user, card, seed_periods[1], "600.00", _JAN_20)
        _one_off(seed_user, card, seed_periods[4], "50.00", date(2026, 2, 27))
        _true_up(card, "0.00", _JAN_28)

        assert _box(_page(client, card)) is None
        assert _lines(client) == []

    @pytest.mark.usefixtures("ticked")
    def test_another_owner(self, client, second_auth_client, payment):
        """Asked for this owner's checking, another owner is answered of their own: nothing."""
        asked = f"/grid/waiting-payments?account_id={payment.from_account_id}"
        assert "$600.00" in read_again(client, asked).get_data(as_text=True)

        answer = read_again(second_auth_client, asked)
        assert (answer.status_code, answer.data.strip()) == (200, b"")

    @pytest.mark.usefixtures("ticked", "seed_companion")
    def test_a_companion_is_not_answered(self, app):
        """What the owner's accounts hold is the owner's alone."""
        assert sign_in_seed_companion(app).get("/grid/waiting-payments").status_code == 404
