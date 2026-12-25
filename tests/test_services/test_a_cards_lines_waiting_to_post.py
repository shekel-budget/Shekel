"""
Shekel Budget App -- a card's lines waiting to post are a tier of a day's facts

Plan step **credit_card:CC-6**, its task#5378 (**ruling#5371**, answer A): a card
purchase the bank has not posted yet is waiting to post, never a day the books and the
bank disagree.  The card owes it from the day it was bought (ruling#5060), so it moves
the balance that day, but no record the bank keeps shows it yet.  A day's facts
(``cash_daily_facts_series``) carry it as ``waiting``, apart from ``recorded``, read off
the one test of which lines wait (``_assertions._lines``), the test the balance typed
for the card reads too.

**The one example** is the ruling's: a $250.00 bill on the card dated Jan 17, $55.00
bought on it Jan 18 and not posted, and $250.00 typed for the card on Jan 20, read on
Jan 22.  Jan 18 has recorded $0.00, waiting -$55.00, and the card owes 250 + 55 =
**$305.00** that night.  The $55.00 is a purchase ticked CC with no posting day, or a
row Credit put on the card and not ticked (ruling#5061): the same either way.

**The failing control** is the tree before the task: ``recorded`` held every line of
the card's books, so Jan 18 read recorded -$55.00 with no ``waiting`` at all, and the
Books vs bank page set that against the bank's $0.00 as a disagreement.

**Paydays are Jan 2, Jan 16, Jan 30 and Feb 13.**  Every read is held at Jan 22.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import transaction_service
from app.services.balance_at import BalanceContext, cash_daily_facts_series
from tests.test_services.test_a_card_purchase_waits_for_its_tick import _bought, _posted
from tests.test_services.test_a_credit_row_waits_for_its_tick import (
    _pharmacy,
    _put_on_the_card,
)
from tests.test_services.test_card_bill_counts_from_its_date import _envelope, _swipe
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _card, _spend
from tests.test_services.test_card_reconcile_tick_keeps_its_date import (
    _statement,
    _tick,
)

_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)
_JAN_23 = date(2026, 1, 23)
_ZERO = Decimal("0.00")


def _facts(seed_user, account, first, last):
    """*account*'s facts for each day from *first* through *last*, read on Jan 22."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_22)
    return cash_daily_facts_series(account, ctx, first, last).facts


def _waiting_line(how, seed_user, seed_periods, card):
    """The $55.00 bought on *card* Jan 18 and not posted, put there *how*.

    Returns:
        Its movement: the purchase ticked CC, or the row's payment Credit put on the card.
    """
    if how == "cc_tick":
        return _bought(seed_user, seed_periods, card, _JAN_18)
    return _put_on_the_card(seed_user, seed_periods, _JAN_18)


def _example(how, seed_user, seed_periods):
    """The ruling's example: the $250.00 bill, the $55.00 waiting, $250.00 typed Jan 20.

    Returns:
        ``(card, the $55.00's movement)``.
    """
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[1], "250.00", _JAN_17)
    movement = _waiting_line(how, seed_user, seed_periods, card)
    _true_up(card, "250.00", _JAN_20)
    return card, movement


_HOW = pytest.mark.parametrize("how", ["cc_tick", "credit"])


class TestADaysFacts:
    """A line waiting to post moves the card's balance as ``waiting``, never ``recorded``."""

    @_HOW
    def test_it_waits_apart_from_what_was_recorded(self, seed_user, seed_periods, how):
        """Jan 18: recorded $0.00, waiting -$55.00, the card owing 250 + 55 = $305.00.

        Jan 17's bill is recorded, -$250.00, and waits for nothing.  The $250.00 typed
        Jan 20 holds the bill alone, so it books 250 - 250 = $0.00.
        """
        card, _movement = _example(how, seed_user, seed_periods)

        facts = _facts(seed_user, card, _JAN_17, _JAN_20)

        assert (facts[_JAN_17].recorded, facts[_JAN_17].waiting) == (
            Decimal("-250.00"), _ZERO,
        )
        assert (
            facts[_JAN_18].recorded, facts[_JAN_18].waiting, facts[_JAN_18].balance,
        ) == (_ZERO, Decimal("-55.00"), Decimal("-305.00"))
        assert (facts[_JAN_20].asserted, facts[_JAN_20].balance) == (
            _ZERO, Decimal("-305.00"),
        )

    @_HOW
    def test_a_days_five_parts_sum_to_its_change(self, seed_user, seed_periods, how):
        """Every day from Jan 16 to Jan 23 moves the balance by exactly its five parts."""
        card, _movement = _example(how, seed_user, seed_periods)

        facts = _facts(seed_user, card, _JAN_16, _JAN_23)

        days = sorted(facts)
        for before, day in zip(days, days[1:]):
            fact = facts[day]
            assert fact.balance - facts[before].balance == (
                fact.recorded + fact.waiting + fact.asserted + fact.planned
                + fact.estimated
            ), day

    def test_a_refund_received_into_the_card_waits_too(self, seed_user, seed_periods):
        """$55.00 back, planned on checking and Received into the card: waiting +$55.00.

        The card owes 250 - 55 = $195.00 on Jan 18, and nothing of it is recorded.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[1], "250.00", _JAN_17)
        row = _pharmacy(seed_user, seed_periods[1], _JAN_18, is_income=True)
        transaction_service.settle_transaction(row, tender_account_id=card.id)
        db.session.commit()
        _true_up(card, "250.00", _JAN_20)

        fact = _facts(seed_user, card, _JAN_18, _JAN_18)[_JAN_18]

        assert (fact.recorded, fact.waiting, fact.balance) == (
            _ZERO, Decimal("55.00"), Decimal("-195.00"),
        )


class TestItStopsWaiting:
    """Ticked on the card's list or dated by its posting day, it is recorded."""

    @_HOW
    def test_a_tick_on_the_cards_list_records_it_on_the_day_bought(
        self, seed_user, seed_periods, how,
    ):
        """Ticked on Jan 20's balance: Jan 18 recorded -$55.00, waiting $0.00.

        Inside the $250.00 typed, which then books 250 - 305 = +$55.00, and the card
        owes $250.00 from Jan 20.
        """
        card, movement = _example(how, seed_user, seed_periods)
        assert _tick(_statement(seed_user, card), purchases={movement.ref}) == 1

        facts = _facts(seed_user, card, _JAN_18, _JAN_20)

        assert (facts[_JAN_18].recorded, facts[_JAN_18].waiting) == (
            Decimal("-55.00"), _ZERO,
        )
        assert (facts[_JAN_20].asserted, facts[_JAN_20].balance) == (
            Decimal("55.00"), Decimal("-250.00"),
        )

    def test_a_posting_day_typed_records_it_on_that_day(self, seed_user, seed_periods):
        """Posted Jan 19 by the owner's word: Jan 18 waits for nothing, Jan 19 records it.

        Jan 18 recorded $0.00 and waiting $0.00; Jan 19 recorded -$55.00.  The $250.00
        typed Jan 20 holds it by its posting day, booking +$55.00.
        """
        card, purchase = _example("cc_tick", seed_user, seed_periods)
        _posted(seed_user, purchase, _JAN_19)

        facts = _facts(seed_user, card, _JAN_18, _JAN_20)

        assert (facts[_JAN_18].recorded, facts[_JAN_18].waiting) == (_ZERO, _ZERO)
        assert (facts[_JAN_19].recorded, facts[_JAN_19].waiting) == (
            Decimal("-55.00"), _ZERO,
        )
        assert facts[_JAN_20].asserted == Decimal("55.00")


class TestCheckingKeepsItsFacts:
    """Off a card nothing waits: a purchase in flight on checking is planned."""

    def test_a_purchase_in_flight_is_planned(self, seed_user, seed_periods):
        """$55.00 of a $500.00 envelope swiped on checking Jan 18: no day waits.

        Jan 18 records and waits $0.00.  The purchase lands from Jan 23, the day after
        the read, beside the envelope's other $445.00: planned -$500.00.
        """
        checking = seed_user["account"]
        row = _envelope(seed_user, seed_periods[1], "500.00")
        _swipe(seed_user, row, checking, "55.00", _JAN_18)

        facts = _facts(seed_user, checking, _JAN_16, _JAN_23)

        assert all(fact.waiting == _ZERO for fact in facts.values())
        assert (facts[_JAN_18].recorded, facts[_JAN_18].planned) == (_ZERO, _ZERO)
        assert facts[_JAN_23].planned == Decimal("-500.00")
