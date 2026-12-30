"""
Shekel Budget App -- a ticked purchase's posting day, typed by its owner, places it by that day

step#6891.  A tick on a card's list records the day the purchase was made, which says nothing
of when the card took the money: only the balance it was ticked in has it (ruling#5060).  A
posting day the owner types says exactly that, so the first balance typed on or after it has
the money.  The tick outlives such a day, so how the day is known tells the two apart.

**The one example**: $55.00 bought on the card on Jan 17, the card typed at $250.00 for Jan 18
and at $305.00 for Jan 20, and ticked on that list.  Ticked, Jan 18 and 19 owe 250 + 55 =
$305.00.  Posted Jan 18, the $250.00 had it, and they owe $250.00.

**The failing control** is the day compared with the purchase's own date: right while the two
differ, and wrong once they meet, so a posting day read $305.00 on Jan 18 as soon as the
purchase's date was put right to the same day.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import cash_ledger, entry_service
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.opening_service import BooksOpening, apply_opening_restatement
from tests._card_charges import swiped_from_checking
from tests._card_terms import a_visa
from tests._events import BankDay, HowKnown, event, shown
from tests._reconcile_ticks import panel_of, tick_and_save
from tests._test_helpers import an_entered_day
from tests._typed_balances import true_up_card

_DEC_30 = date(2025, 12, 30)
_JAN_1, _JAN_4, _JAN_5, _JAN_8 = (date(2026, 1, day) for day in (1, 4, 5, 8))
_JAN_16, _JAN_17, _JAN_18, _JAN_19, _JAN_20, _JAN_21, _JAN_22, _JAN_23 = (
    date(2026, 1, day) for day in range(16, 24)
)
_AROUND = (_JAN_17, _JAN_18, _JAN_19, _JAN_20)


def _ticked(seed_user, seed_periods):
    """The example, ticked: the card, and its purchase."""
    card = a_visa(seed_user)
    purchase = swiped_from_checking(seed_user, seed_periods, card, _JAN_17)
    true_up_card(card, "250.00", _JAN_18)
    true_up_card(card, "305.00", _JAN_20)
    assert tick_and_save(panel_of(seed_user, card), purchases={purchase.ref}) == 1
    return card, purchase


def _saved(seed_user, purchase, *, made=None, posted=None):
    """Save *purchase* with the days given, as its edit form does."""
    changes = {}
    if made is not None:
        changes["purchased_on"] = made
    if posted is not None:
        changes["settle_day"] = an_entered_day(posted)
    entry_service.update_entry(purchase.ref, seed_user["user"].id, **changes)
    db.session.commit()


def _owed(card, days=_AROUND):
    """What *card* owes at the end of each of *days*, read Jan 23."""
    db.session.expire_all()
    ctx = BalanceContext.build(card.user_id, as_of=_JAN_23)
    return [str(-cash_balance_at(card, ctx, day)) for day in days]


class TestThePostingDayTheOwnerTypes:
    """The first balance typed on or after it has the money, whatever the purchase's own date."""

    def test_the_balance_of_that_day_had_it(self, seed_user, seed_periods):
        """Posted Jan 18: counted from that day, in the $250.00 typed for it.  The tick stands."""
        card, purchase = _ticked(seed_user, seed_periods)

        _saved(seed_user, purchase, posted=_JAN_18)

        side = event(purchase.ref).side
        assert side.bank_day == BankDay(_JAN_18, HowKnown.OWNER)
        assert side.in_balance_id == cash_ledger.governing_anchor(card.id).anchor_id
        assert _owed(card) == ["0.00", "250.00", "250.00", "305.00"]

    @pytest.mark.parametrize("saves", [
        [{"posted": _JAN_18}, {"made": _JAN_18}],
        [{"posted": _JAN_18, "made": _JAN_18}],
    ], ids=["date_after", "both_at_once"])
    def test_the_purchases_own_date_put_right_to_it(self, seed_user, seed_periods, saves):
        """Bought Jan 18 after all, and posted that day: still in the $250.00."""
        card, purchase = _ticked(seed_user, seed_periods)

        for save in saves:
            _saved(seed_user, purchase, **save)

        assert _owed(card) == ["0.00", "250.00", "250.00", "305.00"]

    def test_it_stays_when_the_purchases_date_moves_again(self, seed_user, seed_periods):
        """Posted Jan 18, its date put to Jan 18 and then to Jan 16: it posted Jan 18 still."""
        card, purchase = _ticked(seed_user, seed_periods)
        _saved(seed_user, purchase, posted=_JAN_18)
        _saved(seed_user, purchase, made=_JAN_18)

        _saved(seed_user, purchase, made=_JAN_16)

        assert event(purchase.ref).side.bank_day == BankDay(_JAN_18, HowKnown.OWNER)
        assert _owed(card) == ["0.00", "250.00", "250.00", "305.00"]

    def test_typed_as_the_day_it_was_made(self, seed_user, seed_periods):
        """Typed as posted Jan 19 and then as Jan 17: the $250.00 had it.

        The day typed is the purchase's own date, and is his word all the same.
        """
        card, purchase = _ticked(seed_user, seed_periods)
        _saved(seed_user, purchase, posted=_JAN_19)

        _saved(seed_user, purchase, posted=_JAN_17)

        assert event(purchase.ref).side.bank_day == BankDay(_JAN_17, HowKnown.OWNER)
        assert _owed(card) == ["55.00", "250.00", "250.00", "305.00"]

    def test_then_its_line_posts_after_the_balance(self, seed_user, seed_periods):
        """Typed Jan 19, and the bank says Jan 22: the $305.00 he ticked it in has it throughout.

        With the tick gone it would come off a second time: 305 + 55 = $360.00 from Jan 22.
        """
        card, purchase = _ticked(seed_user, seed_periods)
        _saved(seed_user, purchase, posted=_JAN_19)
        assert _owed(card) == ["0.00", "250.00", "305.00", "305.00"]

        shown(event(purchase.ref), Decimal("-55.00"), _JAN_22, account=card)
        db.session.commit()

        assert _owed(card, (_JAN_20, _JAN_21, _JAN_22, _JAN_23)) == ["305.00"] * 4


class TestWhatTakesItOutOfTheBalance:
    """He says that balance had not got it, and then it is on top of what he typed again."""

    @pytest.mark.parametrize("posted", [None, _JAN_19], ids=["the_ticks_day", "a_day_he_typed"])
    def test_its_day_cleared(self, seed_user, seed_periods, posted):
        """Not seen at the bank after all: on top of each balance typed, 250 + 55 and 305 + 55."""
        card, purchase = _ticked(seed_user, seed_periods)
        if posted is not None:
            _saved(seed_user, purchase, posted=posted)

        entry_service.update_entry(purchase.ref, seed_user["user"].id, settle_day=None)
        db.session.commit()

        side = event(purchase.ref).side
        assert (side.bank_day, side.in_balance_id) == (None, None)
        assert _owed(card) == ["55.00", "305.00", "305.00", "360.00"]

    def test_a_day_past_the_balance(self, seed_user, seed_periods):
        """Posted Jan 22, and the $305.00 was typed Jan 20: 305 + 55 = $360.00 from Jan 22."""
        card, purchase = _ticked(seed_user, seed_periods)

        _saved(seed_user, purchase, posted=_JAN_22)

        side = event(purchase.ref).side
        assert (side.bank_day, side.in_balance_id) == (BankDay(_JAN_22, HowKnown.OWNER), None)
        assert _owed(card, (_JAN_20, _JAN_21, _JAN_22)) == ["305.00", "305.00", "360.00"]

    def test_and_a_corrected_amount_does_not(self, seed_user, seed_periods):
        """CONTROL: $56.00 and not $55.00.  Still in the $305.00, and on top of the $250.00."""
        card, purchase = _ticked(seed_user, seed_periods)
        ticked_in = event(purchase.ref).side.in_balance_id

        entry_service.update_entry(
            purchase.ref, seed_user["user"].id, figure=Decimal("56.00"),
        )
        db.session.commit()

        assert ticked_in is not None
        assert event(purchase.ref).side.in_balance_id == ticked_in
        assert _owed(card) == ["56.00", "306.00", "306.00", "305.00"]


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

        _saved(seed_user, purchase, made=made)

        assert event(purchase.ref).side.bank_day == BankDay(made, HowKnown.BALANCE)
        assert _owed(card) == owed

    def test_the_books_reopened_earlier(self, seed_user, seed_periods):
        """Bought the day the books opened, and they are then said to have opened before it.

        Bought Jan 1 on books opened Jan 1: counted from Jan 2.  $250.00 typed for Jan 5 and
        $305.00 for Jan 8, ticked there.  The books reopened on Dec 30, the purchase is still
        in the $305.00 alone, so Jan 5 owes 250 + 55 = $305.00.
        """
        card = a_visa(seed_user)
        purchase = swiped_from_checking(seed_user, seed_periods, card, _JAN_1)
        true_up_card(card, "250.00", _JAN_5)
        true_up_card(card, "305.00", _JAN_8)
        assert tick_and_save(panel_of(seed_user, card), purchases={purchase.ref}) == 1
        assert _owed(card, (_JAN_4, _JAN_5, _JAN_8)) == ["55.00", "305.00", "305.00"]

        opening = cash_ledger.account_opening_fact(card.id)
        apply_opening_restatement(account=card, opening=BooksOpening(
            opened_on=_DEC_30, equity=opening.opening_equity, rewards=opening.opening_rewards,
        ))
        db.session.commit()

        assert _owed(card, (_JAN_4, _JAN_5, _JAN_8)) == ["55.00", "305.00", "305.00"]
