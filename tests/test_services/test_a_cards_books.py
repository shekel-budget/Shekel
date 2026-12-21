"""
Shekel Budget App -- a card's books beyond its recorded movements, handed to the ledger

Plan step **credit_card:CC-6**, its task plan#4582 (ruling **plan#4578**).  A card
counts some of its plan from each item's own date, marked or not (ruling
plan#2926), so its books hold those items, and its true-ups are measured with them
in.  ``balance_at.card_books`` hands both over off the fold the card's balance is
read from, each item with its parent, its day and its one price.

**The one example**: a Visa whose books open Jan 1 with $0.00 owed stated Jan 2.
$800.00 of groceries on it dated Jan 3, $200.00 sent to it Jan 5, and $60.00 swiped
on it Jan 5 under an envelope planned on checking; none of them marked.  $600.00
owed is stated Jan 10, where the books make it 800 - 200 + 60 = $660.00.  Paydays
are Jan 2, Jan 16 and Jan 30.  Each figure is computed by hand where it is asserted.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.balance_at import (
    assertion_corrections,
    card_books,
    cash_balance_at,
    rows_counted_from_their_date,
)
from app.services.cash_ledger import _flows, walk_cash_ledger
from tests._test_helpers import add_txn
from tests.test_services.test_card_bill_counts_from_its_date import (
    _envelope,
    _pass,
    _swipe,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _true_up,
)
from tests.test_services.test_card_payment_price import (
    _card,
    _one_off,
    _spend,
    _spent,
)

_ZERO = Decimal("0.00")
_JAN_1 = date(2026, 1, 1)
_JAN_2 = date(2026, 1, 2)
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_9 = date(2026, 1, 9)
_JAN_10 = date(2026, 1, 10)
_JAN_11 = date(2026, 1, 11)
_JAN_20 = date(2026, 1, 20)
_JAN_25 = date(2026, 1, 25)
_JAN_30 = date(2026, 1, 30)


def _days_and_nets(books):
    """``[(day, net), ...]`` for the items *books* holds, in day order."""
    return sorted((item.day, item.net) for item in books.on_their_dates)


@pytest.fixture(name="example")
def _example(seed_user, seed_periods):
    """The module's one example; returns ``(card, bill, extra, envelope)``."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    bill = db.session.query(Transaction).filter_by(account_id=card.id).one()
    extra = _one_off(seed_user, card, seed_periods[0], "200.00", _JAN_5)
    envelope = _envelope(seed_user, seed_periods[0], "60.00")
    _swipe(seed_user, envelope, card, "60.00", _JAN_5)
    _true_up(card, "600.00", _JAN_10)
    return card, bill, extra, envelope


class TestTheItemsACardCountsFromTheirDates:
    """Each item comes with the row it is filed as, its day and its signed price."""

    def test_each_comes_with_its_parent_its_day_and_its_price(self, seed_user, example):
        """-$800.00 on Jan 3, +$200.00 and -$60.00 on Jan 5, each under its own parent.

        The groceries row is its own parent, the payment's is its transfer, and
        the swipe's the envelope on checking it was recorded against.
        """
        card, bill, extra, envelope = example

        items = card_books(card, _pass(seed_user, _JAN_25)).on_their_dates

        assert sorted(
            (item.day, item.net, type(item.parent), item.parent.id) for item in items
        ) == [
            (_JAN_3, Decimal("-800.00"), Transaction, bill.id),
            (_JAN_5, Decimal("-60.00"), Transaction, envelope.id),
            (_JAN_5, Decimal("200.00"), Transfer, extra.id),
        ]
        assert envelope.account_id == seed_user["account"].id

    def test_they_are_what_the_cards_balance_steps_by(self, seed_user, example):
        """By Jan 9 they sum to -800 + 200 - 60 = -$660.00, which the card reads that day."""
        card, *_ = example
        ctx = _pass(seed_user, _JAN_25)

        held = sum(net for day, net in _days_and_nets(card_books(card, ctx)) if day <= _JAN_9)

        assert held == Decimal("-660.00")
        assert cash_balance_at(card, ctx, _JAN_9) == Decimal("-660.00")

    def test_a_day_after_the_readers_is_handed_over_too(self, seed_user, seed_periods):
        """$60.00 dated Jan 20, read Jan 10: in the books on Jan 20 (ruling plan#4580)."""
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[1], "60.00", _JAN_20)

        books = card_books(card, _pass(seed_user, _JAN_10))

        assert _days_and_nets(books) == [(_JAN_20, Decimal("-60.00"))]

    @pytest.mark.parametrize("plant", [
        pytest.param(
            lambda user, card, period: _spent(user, card, period, "100.00", _JAN_5),
            id="a recorded purchase, which is a movement",
        ),
        pytest.param(
            lambda user, card, period: _envelope(user, period, "60.00", on_card=card),
            id="an envelope's unspent budget, which has no date",
        ),
        pytest.param(
            lambda user, card, period: _spend(user, card, period, "70.00", _JAN_1),
            id="a row dated by the books' opening, which holds it",
        ),
        pytest.param(
            lambda user, card, period: _one_off(user, card, period, "200.00", _JAN_5),
            id="a payment dated after the last true-up, which lands tomorrow",
        ),
        pytest.param(
            lambda user, card, period: _payoff(user, card),
            id="the worked-out payment, priced off the balance itself",
        ),
    ])
    def test_nothing_else_the_card_holds_is_among_them(
        self, seed_user, seed_periods, plant,
    ):
        """$800.00 dated Jan 3 beside each other thing a card can hold: the $800.00 alone."""
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        plant(seed_user, card, seed_periods[0])
        db.session.commit()

        books = card_books(card, _pass(seed_user, _JAN_10))

        assert _days_and_nets(books) == [(_JAN_3, Decimal("-800.00"))]


class TestACardsTrueUps:
    """The corrections are the card's own fold's, so no reader replays them again."""

    def test_a_true_up_is_measured_with_the_items_in(self, seed_user, example):
        """Jan 2: $0.00 over $0.00.  Jan 10: -$600.00 stated over -800 + 200 = -$600.00.

        The $60.00 swipe, not ticked, is not in the figure before it: it counts on top of
        the $600.00, so there is nothing to correct (ruling plan#5060, which changed this
        test from -$660.00 and +$60.00).  Over the records alone, none of which is
        marked, the books before Jan 10's true-up would read $0.00 and it would book the
        whole -$600.00.
        """
        card, *_ = example

        corrections = card_books(card, _pass(seed_user, _JAN_25)).corrections

        assert [(c.observed_on, c.balance_before, c.delta) for c in corrections] == [
            (_JAN_2, _ZERO, _ZERO),
            (_JAN_10, Decimal("-600.00"), _ZERO),
        ]
        of_the_records = assertion_corrections(
            walk_cash_ledger(card.id, seed_user["scenario"].id), (),
        )
        assert of_the_records[-1].balance_before == _ZERO


class TestOffACard:
    """Only a card counts an item from its own date."""

    def test_checking_holds_no_item_and_its_records_corrections(
        self, seed_user, seed_periods,
    ):
        """$100.00 on checking dated Jan 3 and overdue: no item, the records' corrections."""
        checking = seed_user["account"]
        add_txn(
            db.session, seed_user, seed_periods[0], "Rent", Decimal("100.00"),
            due_date=_JAN_3,
        )
        db.session.commit()

        books = card_books(checking, _pass(seed_user, _JAN_10))

        assert books.on_their_dates == ()
        assert books.corrections
        assert books.corrections == tuple(assertion_corrections(
            walk_cash_ledger(checking.id, seed_user["scenario"].id), None,
        ))


class TestAnItemIsPricedOnce:
    """The books, a day's named rows, the true-up and the card rule read one price."""

    def test_four_readers_of_one_payment_price_it_once(
        self, seed_user, example, monkeypatch,
    ):
        """The $200.00 payment, read four ways on one pass: valued once.

        The payoff row each payday is what makes the card rule read the money
        coming in.  Jan 16's pays the $600.00 stated Jan 10, so the card holds
        $0.00 on Jan 30.
        """
        card, _bill, extra, _envelope_row = example
        _payoff(seed_user, card)
        valued = []
        value = _flows._contribution_of

        def counted(parent, basis):
            valued.append(parent)
            return value(parent, basis)

        monkeypatch.setattr(_flows, "_contribution_of", counted)
        ctx = _pass(seed_user, _JAN_11)

        assert cash_balance_at(card, ctx, _JAN_30) == _ZERO
        assert (_JAN_5, Decimal("200.00")) in _days_and_nets(card_books(card, ctx))
        assert (Decimal("200.00"), "Transfer from Checking") in (
            rows_counted_from_their_date(card, ctx, _JAN_5)
        )
        assert sum(parent is extra for parent in valued) == 1
