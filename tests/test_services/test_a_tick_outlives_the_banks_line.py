"""
Shekel Budget App -- money ticked as in a typed balance is counted once, whenever its line posts

step#6891.  A tick says a balance the owner typed already had some money.  The bank posts that
money when it pleases, often days after the figure it showed already had it, so its own line
says nothing against the tick.  Only the owner does, by the two Decisions of 2026-12-26: he
clears the day, or gives one after the balance's own.

**The one example**: a card's balance typed at $305.00 for Jan 20, and $55.00 of Jan 18 ticked
as in it.  Its line posts Jan 22 and is matched.  Nothing else is bought, so the card owes $305.00
on every day from Jan 20.

**The failing control** is the rule before this step, by which any new day ended the tick of a
purchase, a Credit row and a bill: 305 + 55 = $360.00 owed from Jan 22, and asked for by the
payment of the whole balance.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, transaction_service
from app.services.balance_at import (
    BalanceContext,
    card_rewards,
    cash_balance_at,
    statement_closed_on,
)
from tests._card_charges import (
    envelope_on_card as _bought_earning,
    groceries_envelope,
    only_row_on,
    pharmacy_put_on_the_card,
    pharmacy_row,
    plan_charge,
    press_credit,
    swipe_card,
    swiped_from_checking,
    visa_at_29_owing_800 as _unpaid_800,
)
from tests._card_items import charged_under, posting_days_cleared, redeemed_by_hand
from tests._card_payments import payday_payoff, payment_price
from tests._card_terms import a_visa, visa_earning_cash_back
from tests._events import (
    all_events,
    bought,
    event,
    in_balance,
    matched,
    matches,
    payment_of,
    purchases_of,
    unmatched,
)
from tests._reconcile_ticks import panel_of, tick_and_save
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    add_txn,
    an_entered_day,
    append_balance_assertion,
    create_envelope_txn,
    make_its_typed_balance_set_it,
    settle_instant_on,
)
from tests._typed_balances import true_up_card
from tests.test_services.test_a_credit_row_waits_for_its_tick import _offers
from tests.test_services.test_card_interest_for_a_cycle import _charge


_JAN_16, _JAN_17, _JAN_18, _JAN_19, _JAN_20, _JAN_21, _JAN_22, _JAN_23 = (
    date(2026, 1, day) for day in range(16, 24)
)
_JAN_30 = date(2026, 1, 30)
_FEB_1, _FEB_3, _FEB_4, _FEB_5, _FEB_6, _FEB_10, _FEB_12, _FEB_13, _FEB_14 = (
    date(2026, 2, day) for day in (1, 3, 4, 5, 6, 10, 12, 13, 14)
)
_FROM_THE_BALANCE_ON = (_JAN_20, _JAN_21, _JAN_22, _JAN_23)

_PURCHASE = "a purchase"
_CREDIT = "a Credit row"
_BILL = "a bill"
_EVERY_KIND = pytest.mark.parametrize("kind", [_PURCHASE, _CREDIT, _BILL])


def _ticked(seed_user, seed_periods, kind):
    """The example, ticked: ``(card, the payment of its whole balance, the money)``."""
    card = a_visa(seed_user)
    template = payday_payoff(seed_user, card)
    if kind == _BILL:
        plan_charge(seed_user, card, seed_periods[1], "55.00", _JAN_18)
        true_up_card(card, "305.00", _JAN_20)
        assert tick_and_save(panel_of(seed_user, card), rows={only_row_on(card).id}) == 1
        return card, template, payment_of(only_row_on(card))
    if kind == _PURCHASE:
        money = swiped_from_checking(seed_user, seed_periods, card, _JAN_18)
    else:
        money = pharmacy_put_on_the_card(seed_user, seed_periods, _JAN_18)
    true_up_card(card, "305.00", _JAN_20)
    assert tick_and_save(panel_of(seed_user, card), purchases={money.ref}) == 1
    return card, template, money


def _unpaid_and(  # pylint: disable=too-many-arguments
    seed_user, seed_periods, kind, charge, *, typed, posted,
):
    """The card at 29%, $800.00 unpaid, *charge* on it ticked in *typed*, its line *posted*.

    Pylint: ``too-many-arguments`` (6/5) -- the seeded pair, and the charge's kind and its
    three days.
    """
    (amount, made), (shows, balance_day) = charge, typed
    card = _unpaid_800(seed_user, seed_periods)
    if kind == _PURCHASE:
        groceries = groceries_envelope(seed_user, seed_periods[1], amount)
        swipe_card(seed_user, groceries, card, amount, made)
        ticks = {"purchases": {purchases_of(groceries)[0].ref}}
    elif kind == _CREDIT:
        ticks = {"purchases": {press_credit(
            pharmacy_row(seed_user, seed_periods[1], made, amount=amount),
        ).ref}}
    else:
        ticks = {"rows": {add_txn(
            db.session, seed_user, seed_periods[1], "Groceries", amount,
            due_date=made, account=card,
        ).id}}
    true_up_card(card, shows, balance_day)
    assert tick_and_save(panel_of(seed_user, card), **ticks) == 1
    [money] = [
        one for one in all_events()
        if one.side.account_id == card.id and one.side.in_balance_id is not None
    ]
    _line(seed_user, card, money, f"-{amount}", posted)
    return card


def _line(seed_user, card, money, amount, on):
    """The bank's own line for *money*, posted *on* and matched to it.

    Its file covers that day alone, so it says nothing of a close, whose interest a file
    that covers it decides (step#1247).
    """
    line = a_bank_line(
        seed_user, an_import(seed_user, account=card, declared=(on, on)),
        amount=amount, posted_on=on, description="THE BANK'S LINE",
    )
    db.session.commit()
    matched(line, event(money.ref))
    db.session.commit()


def _owed(card, days=_FROM_THE_BALANCE_ON, as_of=_JAN_23):
    """What *card* owes at the end of each of *days*, read *as_of*."""
    db.session.expire_all()
    ctx = BalanceContext.build(card.user_id, as_of=as_of)
    return [str(-cash_balance_at(card, ctx, day)) for day in days]


def _give_its_day(seed_user, money, kind, day):
    """Save *day* as the day *money* moved, or ``None`` to take it back, as its form does."""
    settle_day = None if day is None else an_entered_day(day)
    if kind == _PURCHASE:
        entry_service.update_entry(money.ref, seed_user["user"].id, settle_day=settle_day)
    else:
        [share] = money.shares
        row = db.session.get(Transaction, share.plan.id)
        transaction_service.apply_requested_status(row, row.status_id, settle_day=settle_day)
    db.session.commit()


@_EVERY_KIND
class TestTheCardsOwnLine:
    """Matched to a line posted after the balance, it is in that balance still."""

    def test_it_is_owed_once(self, seed_user, seed_periods, kind):
        """$305.00 from Jan 20 on, and Jan 30's payment of the whole balance asks $305.00."""
        card, template, money = _ticked(seed_user, seed_periods, kind)

        _line(seed_user, card, money, "-55.00", _JAN_22)

        assert event(money.ref).side.bank_day.day == _JAN_22
        assert _owed(card) == ["305.00"] * 4
        assert payment_price(template, _JAN_30, _JAN_23) == Decimal("305.00")
        assert _offers(seed_user, card).is_empty

    def test_the_match_undone(self, seed_user, seed_periods, kind):
        """The line let go again: $305.00 still, since nobody said the balance lacked it."""
        card, _, money = _ticked(seed_user, seed_periods, kind)
        _line(seed_user, card, money, "-55.00", _JAN_22)

        (match,) = matches()
        unmatched(match)
        db.session.commit()

        assert _owed(card) == ["305.00"] * 4


class TestWhatTheOwnerSays:
    """He alone ends a tick: a day after the balance's own, or no day."""

    @_EVERY_KIND
    def test_a_day_after_the_balance(self, seed_user, seed_periods, kind):
        """Jan 22 on his word: the $305.00 of Jan 20 had not got it, so 305 + 55 from the 22nd.

        A Credit row's box says when it was bought and not when it posted, so it waits for a
        tick (ruling#5061): on top of the $305.00 all the same, from the day it is dated.
        """
        card, _, money = _ticked(seed_user, seed_periods, kind)

        _give_its_day(seed_user, money, kind, _JAN_22)

        assert event(money.ref).side.in_balance_id is None
        assert _owed(card) == ["305.00", "305.00", "360.00", "360.00"]

    @_EVERY_KIND
    def test_the_balances_own_day(self, seed_user, seed_periods, kind):
        """Jan 20 on his word: a balance is of the end of its day, so the $305.00 had it."""
        card, _, money = _ticked(seed_user, seed_periods, kind)

        _give_its_day(seed_user, money, kind, _JAN_20)

        assert event(money.ref).side.in_balance_id is not None
        assert _owed(card) == ["305.00"] * 4

    def test_no_day(self, seed_user, seed_periods):
        """Its Posted box cleared: on top of the $305.00 again, 305 + 55, and listed again."""
        card, _, money = _ticked(seed_user, seed_periods, _PURCHASE)

        _give_its_day(seed_user, money, _PURCHASE, None)

        assert event(money.ref).side.in_balance_id is None
        assert _owed(card) == ["360.00"] * 4
        assert _offers(seed_user, card).purchase_total == Decimal("55.00")

    @pytest.mark.parametrize("made,ticked,owed", [
        (_JAN_19, True, ["305.00", "305.00", "305.00", "305.00"]),
        (_JAN_21, False, ["305.00", "305.00", "360.00", "360.00"]),
    ], ids=["by_the_balance", "after_it"])
    def test_the_day_he_bought_it(self, seed_user, seed_periods, made, ticked, owed):
        """Its line posted Jan 22, then its own date put right.

        Bought Jan 21, it cannot be in a balance typed for Jan 20, so it counts from the day
        it posted: 305 + 55.  Bought Jan 19, that balance has it still.
        """
        card, _, money = _ticked(seed_user, seed_periods, _PURCHASE)
        _line(seed_user, card, money, "-55.00", _JAN_22)

        entry_service.update_entry(money.ref, seed_user["user"].id, purchased_on=made)
        db.session.commit()

        assert (event(money.ref).side.in_balance_id is not None) == ticked
        assert _owed(card) == owed


@pytest.mark.parametrize("kind", [_PURCHASE, _BILL])
def test_savings_whose_balance_he_types(seed_user, seed_periods, kind):
    """$1,000.00, $120.00 of Jan 16 ticked in the $880.00 of Jan 17, its line on Jan 18.

    1,000 - 120 = $880.00 from Jan 17 on.  *Until step#6891 it came off again: $760.00.*
    """
    savings = make_its_typed_balance_set_it(seed_user["account"])
    if kind == _PURCHASE:
        money = bought(create_envelope_txn(
            seed_user, db.session, seed_periods[1], "Groceries", Decimal("120.00"),
        ), Decimal("120.00"), _JAN_16)
    else:
        money = add_txn(
            db.session, seed_user, seed_periods[1], "Electric", "120.00", due_date=_JAN_16,
        )
    typed = append_balance_assertion(
        db.session, savings, Decimal("880.00"), settle_instant_on(_JAN_17),
    )
    db.session.commit()
    money = in_balance(typed, money)
    db.session.commit()

    _line(seed_user, savings, money, "-120.00", _JAN_18)

    ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)
    assert [
        cash_balance_at(savings, ctx, day) for day in (_JAN_17, _JAN_18, _JAN_19, _JAN_23)
    ] == [Decimal("880.00")] * 4


class TestTheStatement:
    """A statement that closes between the balance and the line has the money."""

    def test_a_close_between_the_two(self, seed_user, seed_periods):
        """$55.00 of Feb 3 in the $305.00 of Feb 4, its line Feb 6: Feb 5 closed at $305.00."""
        card = a_visa(seed_user)
        money = swiped_from_checking(seed_user, seed_periods, card, _FEB_3)
        true_up_card(card, "305.00", _FEB_4)
        assert tick_and_save(panel_of(seed_user, card), purchases={money.ref}) == 1

        _line(seed_user, card, money, "-55.00", _FEB_6)

        ctx = BalanceContext.build(card.user_id, as_of=_FEB_10)
        assert statement_closed_on(card, ctx, _FEB_5).balance == Decimal("305.00")
        assert _owed(card, (_FEB_4, _FEB_5, _FEB_6), _FEB_10) == ["305.00"] * 3


@_EVERY_KIND
class TestTheInterestItIsCharged:
    """$800.00 of Jan 3 unpaid at 29%, and more ticked in a balance: what Feb 5 charges.

    ``n`` days' growth at 0.29 / 365 = 0.000794521 a day.  The $800.00 is the 31 days of the
    cycle, ``800 * 0.024925941 = 19.941``.  A purchase accrues from the day it was bought.  A
    bill and a Credit row keep the day their line posted, so they accrue from the balance's
    day, the last they can have been made by.
    """

    def test_a_close_between_the_balance_and_the_line(self, seed_user, seed_periods, kind):
        """$5,500.00 of Feb 1 in the $6,300.00 of Feb 3, its line on Feb 6, after the close.

        From Feb 1, 5 days: ``5500 * 0.003978922 = 21.884``.  From Feb 3, 3 days:
        ``5500 * 0.002385457 = 13.120``.
        """
        card = _unpaid_and(
            seed_user, seed_periods, kind, ("5500.00", _FEB_1), typed=("6300.00", _FEB_3),
            posted=_FEB_6,
        )

        assert _charge(card, _FEB_5, as_of=_FEB_10) == Decimal(
            "41.82" if kind == _PURCHASE else "33.06"
        )

    def test_a_line_before_the_close(self, seed_user, seed_periods, kind):
        """$1,500.00 of Jan 18 in the $2,300.00 of Jan 20, its line on Jan 23.

        From Jan 18, 19 days: ``1500 * 0.015204324 = 22.806``.  From Jan 20, 17 days:
        ``1500 * 0.013593047 = 20.390``.
        """
        card = _unpaid_and(
            seed_user, seed_periods, kind, ("1500.00", _JAN_18), typed=("2300.00", _JAN_20),
            posted=_JAN_23,
        )

        assert _charge(card, _FEB_5, as_of=_FEB_10) == Decimal(
            "42.75" if kind == _PURCHASE else "40.33"
        )


def test_a_bill_he_said_he_paid_earlier_is_charged_from_then(seed_user, seed_periods):
    """$5,500.00 he put on the card on Feb 1, by his word, and its line posted on Feb 3.

    From Feb 1, 5 days: ``5500 * 0.003978922 = 21.884``, over the $800.00's 19.941.
    """
    card = _unpaid_800(seed_user, seed_periods)
    money = press_credit(
        pharmacy_row(seed_user, seed_periods[2], _FEB_3, amount="5500.00"), day=_FEB_1,
    )
    _line(seed_user, card, money, "-5500.00", _FEB_3)

    assert _charge(card, _FEB_5, as_of=_FEB_10) == Decimal("41.82")


def test_interest_is_asked_for_once(seed_user, seed_periods):
    """$19.94 of interest in the $819.94 of Feb 10: Feb 13's payment asks $19.94 for it, once.

    $800.00 of Jan 3 unpaid is charged $19.94 on Feb 5 (0.024925941 * 800), and Jan 30's
    payment asks the $800.00, so Feb 13's asks the interest alone.  Its line posts Feb 14,
    after that payday.  *Dated by the line in one reader and by the balance in the other, the
    payment asked for it twice, $39.88.*
    """
    card = _unpaid_800(seed_user, seed_periods)
    template = payday_payoff(seed_user, card)
    row = charged_under(
        seed_user, seed_periods, card, CardItemKindEnum.INTEREST, ("19.94", _FEB_5, None),
    )
    posting_days_cleared(row)
    [interest] = purchases_of(row)
    true_up_card(card, "819.94", _FEB_10)
    assert tick_and_save(panel_of(seed_user, card), purchases={interest.ref}) == 1
    assert payment_price(template, _FEB_13, _FEB_12) == Decimal("19.94")

    _line(seed_user, card, interest, "-19.94", _FEB_14)

    assert payment_price(template, _FEB_13, _FEB_12) == Decimal("19.94")
    assert _owed(card, (_FEB_10,), _FEB_12) == ["819.94"]


def test_a_redemption_is_taken_off_once(seed_user, seed_periods):
    """$25.00 redeemed Feb 4, in the $2,475.00 typed that day, its line on Feb 6.

    $3.00 held and 2% of $2,500.00 is $53.00.  He redeems $25.00 on Feb 4, which leaves
    $28.00, so the card redeems $25.00 by itself on Feb 5: 2,500 - 25 - 25 = $2,450.00 owed
    from Feb 5, and $3.00 left.  *Dated by its line, his was still to come on Feb 4, so the
    card's own was worked out for Feb 4 too, inside the balance typed that day: $2,475.00.*
    """
    card = visa_earning_cash_back(seed_user, opening="3.00")
    _bought_earning(seed_user, seed_periods, card, ("2500.00", _FEB_3, _FEB_3))
    his = redeemed_by_hand(seed_user, card, "25.00", on=_FEB_4)
    true_up_card(card, "2475.00", _FEB_4)
    assert tick_and_save(panel_of(seed_user, card), purchases={his.side.id}) == 1

    _line(seed_user, card, event(his.side.id), "25.00", _FEB_6)

    assert _owed(card, (_FEB_3, _FEB_4, _FEB_5, _FEB_6), _FEB_10) == [
        "2500.00", "2475.00", "2450.00", "2450.00",
    ]
    rewards = card_rewards(card, BalanceContext.build(card.user_id, as_of=_FEB_10))
    assert rewards.balance == Decimal("3.00")
    assert [(one.on, one.amount) for one in rewards.automatic] == [(_FEB_5, Decimal("25.00"))]
