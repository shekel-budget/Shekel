"""
Shekel Budget App -- a tick on the card's list, then a day from the bank or the owner

Plan step **credit_card:CC-6**, its task task#5094, from the step's review (finding B1).
Rulings ruling#5060 and ruling#5061 give a purchase ticked CC and a row Credit put on the
card one rule: on top of every balance typed for the card until its tick, then inside the
balance it was ticked on.  A tick says only that a balance held it.  The card's own bank
line says the day it posted, so from then on that day decides which balance held it, for
both kinds.

**The one example** is the review's: checking has $1,000.00, $55.00 is bought on the card
on Jan 18, and the balance typed for the card is $250.00 for Jan 20 and $305.00 for Jan 22.
Ticked on the Jan 22 list, only that balance held it, so Jan 20 owes 250 + 55 = $305.00.
Matched to a bank line posted Jan 18, the $250.00 typed for Jan 20 held it all along.  The
card is due the 17th, 27 days after its close, so Feb 17's payment is what Jan 21 owed,
which is what Jan 20 did.

A purchase is bought from a $500.00 checking envelope, whose other $445.00 is still to
leave, so checking ends $445.00 lower under a purchase than under a Credit row.

**The failing control** is the rule before this task: a purchase's tick was read before the
day's basis, so matched it still read $305.00 on Jan 20 and $305.00 on Feb 17, where a
Credit row in the same state read $250.00 and $250.00.
"""

import re
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, transaction_service
from app.services.balance_at import BalanceContext, balance_at, records_balance_at
from app.services.settle_day import submitted_settle_day
from tests._events import BankDay, HowKnown, event, matched
from tests._request_race import race_two_requests, signed_in_clients
from tests._test_helpers import an_asserted_day, an_entered_day
from tests.test_routes._statement_forms import form_fields, reconcile_form_fields
from tests.test_services.test_a_card_purchase_waits_for_its_tick import _bought, _owed
from tests.test_services.test_a_credit_row_waits_for_its_tick import (
    _offers,
    _put_on_the_card,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _scheduled,
    _true_up,
)
from tests.test_services.test_card_payment_price import _card, _price
from tests.test_services.test_card_reconcile_tick_keeps_its_date import (
    _statement,
    _tick,
)

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line as the app does (``tests._matched_payment``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    an_import,
)

_JAN_18, _JAN_19, _JAN_20, _JAN_21, _JAN_22, _JAN_23 = (
    date(2026, 1, day) for day in range(18, 24)
)
_FEB_17 = date(2026, 2, 17)

_PURCHASE = "a purchase ticked CC"
_CREDIT = "a row Credit put on the card"
_BOTH_KINDS = pytest.mark.parametrize("kind", [_PURCHASE, _CREDIT])

#: What checking still holds back for each kind besides the card: a purchase's envelope,
#: 500 - 55, and nothing for a row planned at its own $55.00.
_HELD_BACK = {_PURCHASE: Decimal("445.00"), _CREDIT: Decimal("0.00")}


def _on_the_card(seed_user, seed_periods, card, kind):
    """The example's $55.00 of Jan 18 on *card*, as *kind*; return its movement."""
    if kind == _PURCHASE:
        return _bought(seed_user, seed_periods, card, _JAN_18)
    return _put_on_the_card(seed_user, seed_periods, _JAN_18)


def _ticked(seed_user, seed_periods, kind):
    """The example, ticked on the Jan 22 list: ``(card, payment's definition, movement)``."""
    card = _card(seed_user, due_day=17, days=27)
    template = _scheduled(seed_user, card)
    movement = _on_the_card(seed_user, seed_periods, card, kind)
    _true_up(card, "250.00", _JAN_20)
    _true_up(card, "305.00", _JAN_22)
    assert _tick(_statement(seed_user, card), purchases={movement.ref}) == 1
    return card, template, movement


def _match(seed_user, card, movement, *, posted_on):
    """Import a $55.00 line of *card* posted on *posted_on* and match it to *movement*."""
    line = a_bank_line(
        seed_user, an_import(seed_user, account=card),
        amount="-55.00", posted_on=posted_on, description="PHARMACY",
    )
    db.session.commit()
    matched(line, event(movement.ref))
    db.session.commit()


def _type_its_day(seed_user, movement, kind, day):
    """Type *day* in the one box that says when *movement*'s money moved, and save.

    A purchase's posting day is on its own edit form, which reads the day its tick stored,
    sent back, as nothing typed (step#6891: how that day is known is what says so); a Credit
    row's is the row's "Money moved on".
    """
    typed = an_entered_day(day)
    if kind == _PURCHASE:
        held = event(movement.ref).side.bank_day
        entry_service.update_entry(
            movement.ref, seed_user["user"].id,
            settle_day=submitted_settle_day(
                day, None if held is None else an_asserted_day(held.day),
            ),
        )
    else:
        [share] = movement.shares
        row = db.session.get(Transaction, share.plan.id)
        transaction_service.apply_requested_status(
            row, row.status_id, settle_day=typed,
        )
    db.session.commit()


def _owed_by_day(seed_user, card):
    """What *card* owes at the end of Jan 18, 20, 21 and 22."""
    return [
        str(_owed(seed_user, card, day))
        for day in (_JAN_18, _JAN_20, _JAN_21, _JAN_22)
    ]


def _paid_and_left(seed_user, template, kind):
    """What Feb 17's payment asks, and what it leaves in checking but for the envelope."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)
    left = balance_at(seed_user["account"], ctx, _FEB_17) + _HELD_BACK[kind]
    return str(_price(template, _FEB_17, _JAN_23)), str(left)


def _on_top(seed_user, card):
    """What the balance form says counts on top of the balance typed for Jan 22."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)
    return records_balance_at(card, ctx, _JAN_22).on_top


@_BOTH_KINDS
class TestTheBanksLineDecidesOverTheTick:
    """Matched to the card's own line, the day it posted says which balance held it."""

    def test_matched_to_the_day_it_was_bought(self, seed_user, seed_periods, kind):
        """Posted Jan 18, so the $250.00 typed for Jan 20 held it: Jan 20 owes $250.00.

        Feb 17 pays the $250.00 and leaves checking 1,000 - 250 = $750.00 (a purchase's
        envelope holds $445.00 of that).  What the card owes from Jan 22 on does not move.
        Ticked alone it is 250 + 55 on Jan 20, and checking 1,000 - 305 = $695.00.
        """
        card, template, movement = _ticked(seed_user, seed_periods, kind)
        assert _owed_by_day(seed_user, card) == ["55.00", "305.00", "305.00", "305.00"]
        assert _paid_and_left(seed_user, template, kind) == ("305.00", "695.00")

        _match(seed_user, card, movement, posted_on=_JAN_18)

        assert _owed_by_day(seed_user, card) == ["55.00", "250.00", "250.00", "305.00"]
        assert _paid_and_left(seed_user, template, kind) == ("250.00", "750.00")
        assert _offers(seed_user, card).is_empty

    def test_matched_to_a_day_after_the_first_balance(
        self, seed_user, seed_periods, kind,
    ):
        """Posted Jan 21, after the $250.00 and before the $305.00, which holds it.

        It counts from the day it posted: $250.00 on Jan 20 and 250 + 55 on Jan 21.
        """
        card, _, movement = _ticked(seed_user, seed_periods, kind)

        _match(seed_user, card, movement, posted_on=_JAN_21)

        assert _owed_by_day(seed_user, card) == ["0.00", "250.00", "305.00", "305.00"]

    def test_a_tick_of_it_no_longer_lands(self, seed_user, seed_periods, kind):
        """A list drawn before the match and saved after it changes nothing.

        Never ticked, the $55.00 is matched to its Jan 18 line while the list is open.
        The bank's day stands, and the $250.00 held it.
        """
        card = _card(seed_user)
        movement = _on_the_card(seed_user, seed_periods, card, kind)
        _true_up(card, "250.00", _JAN_20)
        drawn = _statement(seed_user, card)
        _match(seed_user, card, movement, posted_on=_JAN_18)
        posted = event(movement.ref).side.bank_day

        assert _tick(drawn, purchases={movement.ref}) == 0

        took = event(movement.ref).side
        assert (took.bank_day, took.in_balance_id) == (posted, None)
        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")


def test_a_match_saved_while_the_tick_waits_keeps_its_day(
    app, seed_user, seed_periods,
):
    """The match and the tick of one Credit row, saved at once from two tabs.

    Both pages are drawn first, and the list offers the row.  The match has dated it by
    the bank's line and not finished; the tick waits for it on the owner's lock, which
    every save takes before it reads anything, then finds nothing to tick and says so.
    Read before it waited, the row would still count on top of the balance, and the tick
    would write the owner's word over the bank's.
    """
    card = _card(seed_user)
    movement_id = _on_the_card(seed_user, seed_periods, card, _CREDIT).ref
    _true_up(card, "250.00", _JAN_20)
    line = a_bank_line(
        seed_user, an_import(seed_user, account=card),
        amount="-55.00", posted_on=_JAN_18, description="PHARMACY",
    )
    db.session.commit()
    matching, ticking = signed_in_clients(app)
    match_door = f"/accounts/{card.id}/statements/reconcile"
    tick_door = f"/accounts/{card.id}/reconcile"
    matched_as_offered = [
        *reconcile_form_fields(matching.get(match_door).get_data(as_text=True)),
        ("ok", str(line.id)),
    ]
    listed = ticking.get(tick_door).get_data(as_text=True)
    assert re.findall(r'name="entry_ids" value="(\d+)"', listed) == [str(movement_id)]
    ticked = [
        *form_fields(listed, tick_door, attribute="hx-post"),
        ("entry_ids", str(movement_id)),
    ]
    db.session.commit()

    match, tick = race_two_requests(
        app, seed_user["user"].id,
        lambda: matching.post(match_door, data=MultiDict(matched_as_offered)),
        lambda: ticking.post(tick_door, data=MultiDict(ticked)),
    )

    assert tick.waited
    assert (match.response.status_code, tick.response.status_code) == (200, 200)
    assert "nothing was recorded" in tick.response.get_data(as_text=True)
    took = event(movement_id).side
    assert (took.bank_day, took.in_balance_id) == (BankDay(_JAN_18, HowKnown.BANK), None)


class TestADayTypedAfterTheTick:
    """The owner's own correction: a day on or before the balance's leaves the tick standing.

    Only a day after the balance he ticked it in says that balance had not got it (step#6891,
    the Decision of 2026-12-26).
    """

    @_BOTH_KINDS
    def test_the_same_day_leaves_the_tick(self, seed_user, seed_periods, kind):
        """The edit form posts its day back on every save, so Jan 18 again says nothing new."""
        card, _, movement = _ticked(seed_user, seed_periods, kind)

        _type_its_day(seed_user, movement, kind, _JAN_18)

        assert event(movement.ref).side.in_balance_id is not None
        assert _owed_by_day(seed_user, card) == ["55.00", "305.00", "305.00", "305.00"]

    def test_a_purchases_posting_day_decides(self, seed_user, seed_periods):
        """Posted Jan 19, typed: the $250.00 held it, as it would with no tick before.

        The $305.00 of Jan 22 he ticked it in had it too, so the tick stands.
        """
        card, _, movement = _ticked(seed_user, seed_periods, _PURCHASE)

        _type_its_day(seed_user, movement, _PURCHASE, _JAN_19)

        assert event(movement.ref).side.in_balance_id is not None
        assert _owed_by_day(seed_user, card) == ["0.00", "250.00", "250.00", "305.00"]
        assert _offers(seed_user, card).is_empty

    def test_a_credit_rows_day_leaves_it_in_the_balance(self, seed_user, seed_periods):
        """Its box says the day it was bought, not that it posted, so the tick alone decides.

        Moved to Jan 19 it is on top of the $250.00, 250 + 55, and in the $305.00 of Jan 22
        still, with nothing listed.  *Until step#6891 it was on top of both, 305 + 55 =
        $360.00, and asked to be ticked again.*
        """
        card, _, movement = _ticked(seed_user, seed_periods, _CREDIT)

        _type_its_day(seed_user, movement, _CREDIT, _JAN_19)

        assert event(movement.ref).side.in_balance_id is not None
        assert _owed_by_day(seed_user, card) == ["0.00", "305.00", "305.00", "305.00"]
        assert _offers(seed_user, card).is_empty


class TestTheListIsWhatCountsOnTop:
    """The list names what the balance counts on top of the last one typed, and no more."""

    @pytest.mark.parametrize("posted_on", [_JAN_19, _JAN_22])
    def test_a_purchase_whose_posting_day_was_typed_is_not_listed(
        self, seed_user, seed_periods, posted_on,
    ):
        """Dated by the owner and never ticked, as a Credit row is, but he says it posted.

        Nothing is on top of the balance typed for Jan 22 and nothing is listed.  Listed,
        it asked for a tick on money that balance already holds.
        """
        card = _card(seed_user)
        movement = _on_the_card(seed_user, seed_periods, card, _PURCHASE)
        _type_its_day(seed_user, movement, _PURCHASE, posted_on)
        _true_up(card, "250.00", _JAN_22)

        assert _on_top(seed_user, card) == Decimal("0.00")
        assert _offers(seed_user, card).is_empty
        assert _tick(_statement(seed_user, card), purchases={movement.ref}) == 0

    @_BOTH_KINDS
    def test_a_list_drawn_before_a_later_tick_moves_nothing(
        self, seed_user, seed_periods, kind,
    ):
        """Drawn for the $250.00 of Jan 20, saved once the Jan 22 list has ticked it.

        The $305.00 of Jan 22 holds it still, and Jan 20 owes 250 + 55.
        """
        card = _card(seed_user)
        movement = _on_the_card(seed_user, seed_periods, card, kind)
        _true_up(card, "250.00", _JAN_20)
        drawn = _statement(seed_user, card)
        _true_up(card, "305.00", _JAN_22)
        assert _tick(_statement(seed_user, card), purchases={movement.ref}) == 1
        ticked_on = event(movement.ref).side.in_balance_id

        assert _tick(drawn, purchases={movement.ref}) == 0

        assert event(movement.ref).side.in_balance_id == ticked_on
        assert _owed_by_day(seed_user, card) == ["55.00", "305.00", "305.00", "305.00"]

    @_BOTH_KINDS
    def test_each_kind_is_listed_until_it_is_ticked(self, seed_user, seed_periods, kind):
        """$55.00 on top and $55.00 listed; ticked, neither."""
        card = _card(seed_user)
        movement = _on_the_card(seed_user, seed_periods, card, kind)
        _true_up(card, "250.00", _JAN_22)

        assert _on_top(seed_user, card) == Decimal("-55.00")
        assert _offers(seed_user, card).purchase_total == Decimal("55.00")

        assert _tick(_statement(seed_user, card), purchases={movement.ref}) == 1

        assert _on_top(seed_user, card) == Decimal("0.00")
        assert _offers(seed_user, card).is_empty
