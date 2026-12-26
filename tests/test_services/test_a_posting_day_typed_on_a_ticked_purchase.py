"""
Shekel Budget App -- the day a tick on a card's list records, and what tells it from a typed one

step#6891.  A tick on a card's list records the day the purchase was made, which says nothing
of when the card took the money: only the balance it was ticked in has it (ruling#5060).  So
how the day is known says a balance is, as a tick on any other account does.

**The one example**: $55.00 bought on the card on Jan 17, the card typed at $250.00 for Jan 18
and at $305.00 for Jan 20, and ticked on that list.  Ticked, Jan 18 and 19 owe 250 + 55 =
$305.00.
"""

from datetime import date

import pytest

from app.extensions import db
from app.services import cash_ledger, entry_service
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.opening_service import BooksOpening, apply_opening_restatement
from tests._events import BankDay, HowKnown, event
from tests.test_services.test_a_card_purchase_waits_for_its_tick import _bought
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _card
from tests.test_services.test_card_reconcile_tick_keeps_its_date import _statement, _tick

_DEC_30 = date(2025, 12, 30)
_JAN_1, _JAN_4, _JAN_5, _JAN_8 = (date(2026, 1, day) for day in (1, 4, 5, 8))
_JAN_16, _JAN_17, _JAN_18, _JAN_19, _JAN_20, _JAN_23 = (
    date(2026, 1, day) for day in (16, 17, 18, 19, 20, 23)
)
_AROUND = (_JAN_17, _JAN_18, _JAN_19, _JAN_20)


def _ticked(seed_user, seed_periods):
    """The example, ticked: the card, and its purchase."""
    card = _card(seed_user)
    purchase = _bought(seed_user, seed_periods, card, _JAN_17)
    _true_up(card, "250.00", _JAN_18)
    _true_up(card, "305.00", _JAN_20)
    assert _tick(_statement(seed_user, card), purchases={purchase.ref}) == 1
    return card, purchase


def _made(seed_user, purchase, day):
    """Put the day *purchase* was made right, as its edit form does."""
    entry_service.update_entry(purchase.ref, seed_user["user"].id, purchased_on=day)
    db.session.commit()


def _owed(card, days=_AROUND):
    """What *card* owes at the end of each of *days*, read Jan 23."""
    db.session.expire_all()
    ctx = BalanceContext.build(card.user_id, as_of=_JAN_23)
    return [str(-cash_balance_at(card, ctx, day)) for day in days]


class TestTheTicksOwnDay:
    """With no posting day typed, the day is the purchase's date and its tick stays exact."""

    def test_the_tick_alone_says_a_balance_has_it(self, seed_user, seed_periods):
        """Ticked: its own date, known by the balance, and the Jan 18 balance had not got it."""
        card, purchase = _ticked(seed_user, seed_periods)

        assert event(purchase.ref).side.bank_day == BankDay(_JAN_17, HowKnown.BALANCE)
        assert _owed(card) == ["55.00", "305.00", "305.00", "305.00"]

    @pytest.mark.parametrize("made,owed", [
        (_JAN_16, ["55.00", "305.00", "305.00", "305.00"]),
        (_JAN_19, ["0.00", "250.00", "305.00", "305.00"]),
    ], ids=["earlier", "later"])
    def test_a_corrected_date_moves_it(self, seed_user, seed_periods, made, owed):
        """Its date put right: counted from the new one, and still in the $305.00 alone."""
        card, purchase = _ticked(seed_user, seed_periods)

        _made(seed_user, purchase, made)

        assert event(purchase.ref).side.bank_day == BankDay(made, HowKnown.BALANCE)
        assert _owed(card) == owed

    def test_the_books_reopened_earlier(self, seed_user, seed_periods):
        """Bought the day the books opened, and they are then said to have opened before it.

        Bought Jan 1 on books opened Jan 1: counted from Jan 2.  $250.00 typed for Jan 5 and
        $305.00 for Jan 8, ticked there.  The books reopened on Dec 30, the purchase is still
        in the $305.00 alone, so Jan 5 owes 250 + 55 = $305.00.
        """
        card = _card(seed_user)
        purchase = _bought(seed_user, seed_periods, card, _JAN_1)
        _true_up(card, "250.00", _JAN_5)
        _true_up(card, "305.00", _JAN_8)
        assert _tick(_statement(seed_user, card), purchases={purchase.ref}) == 1
        assert _owed(card, (_JAN_4, _JAN_5, _JAN_8)) == ["55.00", "305.00", "305.00"]

        opening = cash_ledger.account_opening_fact(card.id)
        apply_opening_restatement(account=card, opening=BooksOpening(
            opened_on=_DEC_30, equity=opening.opening_equity, rewards=opening.opening_rewards,
        ))
        db.session.commit()

        assert _owed(card, (_JAN_4, _JAN_5, _JAN_8)) == ["55.00", "305.00", "305.00"]
