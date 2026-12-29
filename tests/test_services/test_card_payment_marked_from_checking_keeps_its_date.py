"""
Shekel Budget App -- a payment into the card marked from checking keeps its own date

Plan step **credit_card:CC-6**, its task#4811 (finding#3053;
**ruling#4906**, developer 2026-12-19): however a payment to the card is marked from
checking's side, the card keeps counting it from the payment's own date, and only a
day the owner types moves it.

**The one example**, the ruling's: $800 on the card Jan 3, on a card whose books
open Jan 1, closing on the 5th and falling due on the 27th.  $200 is sent to it
dated Jan 5.  On Jan 6 the card's website says $600 and the card is trued up to it.
Then the $200 is marked.  The card owes 800 - 200 = $600.00 from Jan 5, and the Jan 27
payment asks $600.00.  Until it is marked the $200 is still to come (ruling#6503).
**Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and Feb 27.**  Checking opens at
$1,000.00.

**The failing control** for each case is the day the card's side copied from
checking until this task, after the Jan 6 true-up that already held the $200: the
card read 600 - 200 = $400.00 from that day and Jan 27 asked $400.00 (measured on
card/1033 at 1fccf3788).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import MovementFigureSourceEnum
from app.extensions import db
from app.services import cash_ledger, transfer_service
from app.services.stated_figure import StatedFigure
from app.services.statement_match import Afterwards
from app.services.transfer_service import BalanceAnswer, SideDay
from tests._by_hand import saved_by_hand
from tests._card_charges import plan_charge
from tests._card_payments import (
    checking_and_card,
    due_date_payment,
    one_off_payment,
    payday_payoff,
    payment_due,
    payment_price,
    type_over_payment,
)
from tests._card_terms import a_visa, visa_opened_owing
from tests._events import (
    HowKnown, WhoSaid, event_of, events_of, match_on, matched, shown, unmatched,
)
from tests._made_transfers import a_transfer_line, make_transfer, transfers_of
from tests._reconcile_ticks import panel_of, sides_of, tick_and_save
from tests._test_helpers import an_entered_day, create_account_via_service, freeze_today
from tests._typed_balances import true_up_card
from tests._undo_outcomes import outcomes
from tests.test_services.test_card_reconcile_tick_keeps_its_date import (
    _FEB_1,
    _JAN_1,
    _JAN_10,
    _JAN_15,
    _JAN_16,
    _JAN_18,
    _JAN_19,
    _JAN_2,
    _JAN_20,
    _JAN_21,
    _JAN_27,
    _JAN_3,
    _JAN_30,
    _JAN_4,
    _JAN_5,
    _JAN_7,
    _card_at,
    _checking_at,
    _checking_true_up,
)

_BANK = HowKnown.BANK
_BALANCE = HowKnown.BALANCE
_OWNER = HowKnown.OWNER
_WORKED_OUT = HowKnown.WORKED_OUT

_JAN_6 = date(2026, 1, 6)
_JAN_8 = date(2026, 1, 8)
_JAN_22 = date(2026, 1, 22)
_JAN_23 = date(2026, 1, 23)
_JAN_17 = date(2026, 1, 17)
_FEB_8 = date(2026, 2, 8)
_FEB_9 = date(2026, 2, 9)

_ZERO = Decimal("0.00")


def _settle(transfer):
    """Press Paid on *transfer*."""
    transfer_service.settle_transfer(transfer.id, transfer.user_id)
    db.session.commit()


def _match_line_on_checking(seed_user, transfer, day, *, amount="200.00", already_in=None):
    """Match *transfer* to the line of *amount* leaving checking that its bank posted on *day*.

    *already_in* is what the page asks of a line from the card balance's day or later:
    whether that balance had the payment (ruling#6760).

    Returns:
        The match.
    """
    match = shown(
        transfer, -Decimal(amount), day, account=seed_user["account"], already_in=already_in,
    )
    db.session.commit()
    return match


def _type_its_day(transfer, account_id, day):
    """Type *day* in the box of a paid transfer's side on *account_id*, and save."""
    transfer_service.update_transfer(
        transfer.id, transfer.user_id, side_days=(SideDay(account_id, an_entered_day(day)),),
    )
    db.session.commit()


def _days_of(transfer):
    """``{account id: (day, how it is known)}`` for each side of *transfer*, re-read."""
    return {account_id: side[:2] for account_id, side in sides_of(transfer).items()}


def _example(seed_user, seed_periods, *, stated="600.00"):
    """The module's example, the card trued up to *stated* on Jan 6.

    Returns:
        ``(card, its Jan 27 payment's definition, the $200 transfer)``.
    """
    card = a_visa(seed_user)
    template = due_date_payment(seed_user, card)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    transfer = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)
    true_up_card(card, stated, _JAN_6)
    return card, template, transfer


def _mark(door, monkeypatch, seed_user, transfer):
    """Mark *transfer* from checking by *door*; return checking's ``(day, how it is known)``."""
    checking = seed_user["account"]
    if door == "ticked on checking's Jan 20 statement":
        _checking_true_up(seed_user, "800.00", _JAN_20)
        assert tick_and_save(panel_of(seed_user, checking), transfers={transfer.id}) == 1
        return _JAN_20, _BALANCE
    if door == "matched to checking's Jan 7 bank line":
        _match_line_on_checking(seed_user, transfer, _JAN_7, already_in=True)
        return _JAN_7, _BANK
    freeze_today(monkeypatch, _JAN_8)
    _settle(transfer)
    return _JAN_8, _WORKED_OUT


@pytest.mark.parametrize("door", [
    "ticked on checking's Jan 20 statement",
    "matched to checking's Jan 7 bank line",
    "pressed Paid on Jan 8",
])
class TestHoweverItIsMarked:
    """Each way checking's side marks the $200 leaves the card where it was."""

    def test_the_card_owes_what_it_owed(
        self, door, seed_user, seed_periods, monkeypatch,
    ):
        """$800.00 on Jan 4, $600.00 on Jan 5, 6, 8, 19 and 21; Jan 27 asks $600.00.

        0 - 800 = -800 from Jan 3; + 200 = -600 from Jan 5, which the Jan 6 true-up
        states.  Jan 27 pays the Jan 5 statement: 800 - 200 = $600.00.  The control:
        $400.00 from the day checking was marked, and $400.00 on Jan 27.
        """
        card, template, transfer = _example(seed_user, seed_periods)

        _mark(door, monkeypatch, seed_user, transfer)

        days = (_JAN_4, _JAN_5, _JAN_6, _JAN_8, _JAN_19, _JAN_21)
        assert [_card_at(seed_user, card, day) for day in days] == (
            [Decimal("-800.00")] + [Decimal("-600.00")] * 5
        )
        assert payment_price(template, _JAN_27, _JAN_21) == Decimal("600.00")

    def test_each_side_records_its_own_day(
        self, door, seed_user, seed_periods, monkeypatch,
    ):
        """Checking's side the day it was marked by; the card's Jan 5, still a guess.

        Checking is $1,000.00 the day before that day and 1,000 - 200 = $800.00 on
        it.  The card's side names no statement, since nobody read the card's, but where he
        answered beside the line that the card's Jan 6 balance had the payment: his Yes is
        saved where he gives it (a Decision on step#6768).
        """
        card, _, transfer = _example(seed_user, seed_periods)

        marked_by = _mark(door, monkeypatch, seed_user, transfer)

        assert _days_of(transfer) == {
            seed_user["account"].id: marked_by, card.id: (_JAN_5, _WORKED_OUT),
        }
        assert sides_of(transfer)[card.id][2] == (
            cash_ledger.governing_anchor(card.id).anchor_id
            if door == "matched to checking's Jan 7 bank line" else None
        )
        assert _checking_at(seed_user, _JAN_6) == Decimal("1000.00")
        assert _checking_at(seed_user, marked_by[0]) == Decimal("800.00")


class TestTheLinesMatchUndone:
    """Checking's line of Jan 7 paid it; undone, it is paid only where he said it moved too."""

    @staticmethod
    def _undone(match):
        """Undo *match* and return what became of the payment."""
        done = unmatched(match)
        db.session.commit()
        return outcomes(done)

    def test_a_yes_about_the_card_keeps_it_paid(self, seed_user, seed_periods):
        """The $600.00 he typed for Jan 6 already had the $200, he said: so it was sent.

        The card owes $600.00 from Jan 5, as it did.  Only the line said the money left
        checking on Jan 7.  With it gone, what is known is that it had left by Jan 6, when the
        card's balance had it: checking is 1,000 - 200 = $800.00 from then.
        """
        card, template, transfer = _example(seed_user, seed_periods)
        match = _match_line_on_checking(seed_user, transfer, _JAN_7, already_in=True)

        assert self._undone(match) == {
            Afterwards.BACK: [(f"Transfer to {card.name}", Decimal("-200.00"))],
        }

        balance_id = cash_ledger.governing_anchor(card.id).anchor_id
        assert sides_of(transfer) == {
            seed_user["account"].id: (_JAN_6, _WORKED_OUT, None),
            card.id: (_JAN_5, _WORKED_OUT, balance_id),
        }
        assert [_card_at(seed_user, card, day) for day in (_JAN_4, _JAN_5, _JAN_8)] == [
            Decimal("-800.00"), Decimal("-600.00"), Decimal("-600.00"),
        ]
        assert [_checking_at(seed_user, day) for day in (_JAN_5, _JAN_6)] == [
            Decimal("1000.00"), Decimal("800.00"),
        ]
        assert payment_price(template, _JAN_27, _JAN_21) == Decimal("600.00")

    def test_the_amount_shown_is_his_too(self, seed_user, seed_periods):
        """The line says $205.00 of the $200 planned, and he said the card's balance had it."""
        card, _, transfer = _example(seed_user, seed_periods)
        match = shown(
            transfer, Decimal("-205.00"), _JAN_7, account=seed_user["account"],
            difference=Decimal("-5.00"), already_in=True,
        )
        db.session.commit()

        assert self._undone(match) == {
            Afterwards.BACK: [(f"Transfer to {card.name}", Decimal("-205.00"))],
        }

        db.session.expire_all()
        kept = event_of(transfer)
        assert (kept.amount, kept.shares[0].said_by) == (Decimal("205.00"), WhoSaid.OWNER)

    def test_a_no_about_the_card_leaves_it_unpaid(self, seed_user, seed_periods):
        """The $600.00 did not have it, he said, which is no word that it was ever sent."""
        card, _, transfer = _example(seed_user, seed_periods)
        match = _match_line_on_checking(seed_user, transfer, _JAN_7, already_in=False)

        assert self._undone(match) == {
            Afterwards.UNPAID: [(f"Transfer to {card.name}", Decimal("-200.00"))],
        }

        assert not events_of(transfer)
        assert _checking_at(seed_user, _JAN_8) == Decimal("1000.00")

    def test_the_cards_own_line_undone_dates_both_by_the_balance(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """The card's bank shows the $200 on Jan 6, and he says that day's balance had it.

        Nobody gave checking a day, and it took the card's.  With the line gone it is still
        Jan 6, the balance's day, and not Jan 22, when he pressed Match.
        """
        card, _, transfer = _example(seed_user, seed_periods)
        freeze_today(monkeypatch, _JAN_22)
        match = shown(transfer, Decimal("200.00"), _JAN_6, account=card, already_in=True)
        db.session.commit()
        assert _days_of(transfer)[seed_user["account"].id] == (_JAN_6, _WORKED_OUT)

        assert self._undone(match) == {
            Afterwards.BACK: [("Transfer from Checking", Decimal("200.00"))],
        }

        assert _days_of(transfer) == {
            seed_user["account"].id: (_JAN_6, _WORKED_OUT), card.id: (_JAN_5, _WORKED_OUT),
        }


class TestOneTheTransferButtonMade:
    """Made on a bank's line of Jan 8, renamed, and its match undone: it stays, as his."""

    @staticmethod
    def _made_and_renamed(seed_user, card, *, on_the_card=False, sent_on=None):
        """The $200 to the card, made from checking's line or the card's, called Extra since.

        *sent_on* is the day the card's line says it was sent, where it says one.
        """
        shown_on, other = seed_user["account"], card
        if on_the_card:
            shown_on, other = other, shown_on
        line = a_transfer_line(
            seed_user, account=shown_on, amount="200.00" if on_the_card else "-200.00",
            posted_on=_JAN_8, transaction_on=sent_on,
        )
        make_transfer(seed_user, line, other, account=shown_on)
        db.session.commit()
        (transfer,) = [one for one in transfers_of(seed_user) if one.due_date == _JAN_8]
        saved_by_hand(transfer, name="Extra")
        return transfer, match_on(line.id)

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize("on_the_card", [False, True])
    def test_the_day_shown_is_his(self, seed_user, on_the_card):
        """The $200.00 moved on Jan 8 on the account whose line showed it, on his word now."""
        card = a_visa(seed_user)
        transfer, match = self._made_and_renamed(seed_user, card, on_the_card=on_the_card)

        unmatched(match)
        db.session.commit()

        his, worked_out = card.id, seed_user["account"].id
        if not on_the_card:
            his, worked_out = worked_out, his
        assert _days_of(transfer) == {
            his: (_JAN_8, _OWNER), worked_out: (_JAN_8, _WORKED_OUT),
        }
        assert event_of(transfer).amount == Decimal("200.00")

    def test_unless_he_said_a_balance_before_it_had_the_money(self, seed_user, seed_periods):
        """Typed since for Jan 7: $600.00, with the $200 in it, he said.

        Money the card had by Jan 7 did not leave checking on Jan 8, so that day is not
        written as his word: it would end the other.  Both sides moved by Jan 7, and the
        card owes 800 - 200 = $600.00 still.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        transfer, match = self._made_and_renamed(seed_user, card)
        true_up_card(card, "600.00", _JAN_7)
        balance_id = cash_ledger.governing_anchor(card.id).anchor_id
        transfer_service.record_answer(
            transfer, BalanceAnswer(balance_id, already_in=True),
        )
        db.session.commit()

        unmatched(match)
        db.session.commit()

        assert sides_of(transfer) == {
            seed_user["account"].id: (_JAN_7, _WORKED_OUT, None),
            card.id: (_JAN_7, _WORKED_OUT, balance_id),
        }
        assert event_of(transfer).amount == Decimal("200.00")
        assert _card_at(seed_user, card, _JAN_8) == Decimal("-600.00")

    def test_a_balance_typed_between_its_days_still_has_it(self, seed_user, seed_periods):
        """$800.00 owed; $200.00 sent Jan 5, $600.00 typed for Jan 6, and it posts Jan 8.

        That line gone, the card still owes 800 - 200 = $600.00 from Jan 6, and not
        600 - 200 = $400.00 from Jan 8, the day the line posted.  So the payment is dated by
        that balance, and checking, which says no day of its own, had sent it by then.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        transfer, match = self._made_and_renamed(
            seed_user, card, on_the_card=True, sent_on=_JAN_5,
        )
        true_up_card(card, "600.00", _JAN_6)
        days = (_JAN_5, _JAN_6, _JAN_7, _JAN_8, _JAN_20)
        owed = [_card_at(seed_user, card, day) for day in days]
        assert owed == [Decimal("-800.00"), *[Decimal("-600.00")] * 4]

        unmatched(match)
        db.session.commit()

        assert [_card_at(seed_user, card, day) for day in days] == owed
        assert _days_of(transfer) == {
            card.id: (_JAN_6, _OWNER), seed_user["account"].id: (_JAN_6, _WORKED_OUT),
        }

    def test_a_balance_typed_after_it_posted_dates_nothing(self, seed_user, seed_periods):
        """$800.00 owed; $200.00 sent Jan 5 and posted Jan 8, and $600.00 typed for Jan 20.

        That balance has it by either day, so it stays on Jan 8, and the card owes $600.00 from
        then as it did.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        transfer, match = self._made_and_renamed(
            seed_user, card, on_the_card=True, sent_on=_JAN_5,
        )
        true_up_card(card, "600.00", _JAN_20)

        unmatched(match)
        db.session.commit()

        assert [_card_at(seed_user, card, day) for day in (_JAN_7, _JAN_8, _JAN_20)] == [
            Decimal("-800.00"), Decimal("-600.00"), Decimal("-600.00"),
        ]
        assert _days_of(transfer)[card.id] == (_JAN_8, _OWNER)

    def test_unless_he_said_that_balance_had_not_got_it(self, seed_user, seed_periods):
        """Made on checking's Jan 8 line, and $800.00 typed for Jan 8: not in it, he says.

        The card's own line, posted Jan 10, then says it was sent Jan 7, and is believed while
        it is matched.  With both gone his answer stands: 800 - 200 = $600.00 from Jan 10,
        the day the page showed, and $800.00 until then.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        transfer, made = self._made_and_renamed(seed_user, card)
        true_up_card(card, "800.00", _JAN_8)
        transfer_service.update_transfer(
            transfer.id, transfer.user_id, balance_answer=BalanceAnswer(
                cash_ledger.governing_anchor(card.id).anchor_id, already_in=False,
            ),
        )
        cards_own = matched(a_transfer_line(
            seed_user, account=card, amount="200.00", posted_on=_JAN_10, transaction_on=_JAN_7,
        ), transfer)
        db.session.commit()
        assert _card_at(seed_user, card, _JAN_10) == Decimal("-800.00")

        unmatched(made)
        unmatched(cards_own)
        db.session.commit()

        assert [_card_at(seed_user, card, day) for day in (_JAN_7, _JAN_8, _JAN_10)] == [
            Decimal("-800.00"), Decimal("-800.00"), Decimal("-600.00"),
        ]
        assert _days_of(transfer)[card.id] == (_JAN_10, _OWNER)

    @pytest.mark.usefixtures("seed_periods")
    def test_the_balance_the_card_opened_with_still_has_it(self, seed_user):
        """The card opened Jan 6 owing $600.00; the $200.00 was sent Jan 5 and posts Jan 8.

        No payment can be dated the day the card opened, so it is kept as one that balance
        had: the card owes $600.00 on every day, before the undo and after it.
        """
        card = visa_opened_owing(seed_user, "600.00", _JAN_6)
        transfer, match = self._made_and_renamed(
            seed_user, card, on_the_card=True, sent_on=_JAN_5,
        )
        days = (_JAN_6, _JAN_7, _JAN_8, _JAN_20)
        assert [_card_at(seed_user, card, day) for day in days] == [Decimal("-600.00")] * 4

        unmatched(match)
        db.session.commit()

        assert [_card_at(seed_user, card, day) for day in days] == [Decimal("-600.00")] * 4
        assert sides_of(transfer) == {
            seed_user["account"].id: (_JAN_6, _WORKED_OUT, None),
            card.id: (
                _JAN_6, _WORKED_OUT, cash_ledger.governing_anchor(card.id).anchor_id,
            ),
        }


class TestWhatStillMovesIt:
    """A day the owner types, and money that had left checking before its date."""

    def test_a_payment_the_website_did_not_yet_hold_needs_its_day_typed(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """The ruling's cost and its remedy: trued up to $800.00, sent late, Paid Jan 8.

        The Jan 6 true-up states $800, so the card reads $800.00 on Jan 8, $200 high.
        Typing Jan 8 in checking's box moves the card's side with it
        (ruling#2889): 800 - 200 = $600.00.
        """
        card, _, transfer = _example(seed_user, seed_periods, stated="800.00")
        freeze_today(monkeypatch, _JAN_8)
        _settle(transfer)
        assert _card_at(seed_user, card, _JAN_8) == Decimal("-800.00")

        # Jan 7, not the recorded Jan 8: a box posting the day it holds is an echo.
        _type_its_day(transfer, seed_user["account"].id, _JAN_7)

        assert _days_of(transfer)[card.id] == (_JAN_7, _WORKED_OUT)
        assert _card_at(seed_user, card, _JAN_8) == Decimal("-600.00")

    def test_a_day_typed_for_the_card_is_the_cards(self, seed_user, seed_periods):
        """Jan 7 typed in the card's box after checking's bank line: the card's own day."""
        card, _, transfer = _example(seed_user, seed_periods)
        _match_line_on_checking(seed_user, transfer, _JAN_8, already_in=True)

        _type_its_day(transfer, card.id, _JAN_7)

        assert _days_of(transfer) == {
            seed_user["account"].id: (_JAN_8, _BANK), card.id: (_JAN_7, _OWNER),
        }

    def test_money_gone_before_its_date_is_on_the_day_it_went(
        self, seed_user, seed_periods,
    ):
        """Dated Jan 5 and shown leaving checking on Jan 4: the card's side Jan 4."""
        card, _, transfer = _example(seed_user, seed_periods)

        _match_line_on_checking(seed_user, transfer, _JAN_4)

        assert _days_of(transfer)[card.id] == (_JAN_4, _WORKED_OUT)

    def test_one_dated_after_the_statement_takes_the_statements_day(
        self, seed_user, seed_periods,
    ):
        """Dated Jan 20 in the Jan 2 paycheck, ticked on checking's Jan 18 statement: Jan 18.

        Checking offers it by its paycheck's last day, Jan 15.  The statement shows
        the money gone by Jan 18, so the card cannot count it from Jan 20.
        """
        card = a_visa(seed_user)
        transfer = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_20)
        _checking_true_up(seed_user, "800.00", _JAN_18)

        assert tick_and_save(
            panel_of(seed_user, seed_user["account"]), transfers={transfer.id},
        ) == 1
        assert _days_of(transfer)[card.id] == (_JAN_18, _WORKED_OUT)

    def test_one_inside_the_cards_opening_takes_the_day_on_checking(
        self, seed_user, seed_periods,
    ):
        """Dated Jan 1, the day the card's books open: Jan 20, as on the card's own panel.

        Its own date would be refused as inside the opening.  Marking it moves that day
        and no figure (finding#4907): unpaid, it is inside no balance, the opening among
        them (step#6528), so it is still to come off the $800 of Jan 3 and lands the day
        after the read; read Jan 22, the card owes 800 - 200 = $600.00 on Jan 23 before
        the mark and after it.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        transfer = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_1)
        _checking_true_up(seed_user, "800.00", _JAN_20)
        unpaid = checking_and_card(seed_user, card, _JAN_22, _JAN_23)[1]

        assert tick_and_save(
            panel_of(seed_user, seed_user["account"]), transfers={transfer.id},
        ) == 1
        assert _days_of(transfer)[card.id] == (_JAN_20, _WORKED_OUT)
        marked = checking_and_card(seed_user, card, _JAN_22, _JAN_23)[1]
        assert (unpaid, marked) == (Decimal("-600.00"), Decimal("-600.00"))


class TestAPayoffRow:
    """The Jan 16 payoff of $800 bought Jan 3, sent by hand and marked Jan 18 or later."""

    def _payoff_row(self, seed_user, seed_periods):
        """``(card, the payoff's definition, its Jan 16 row)``, $800 on the card Jan 3."""
        card = a_visa(seed_user)
        template = payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        return card, template, payment_due(template, _JAN_16)

    def test_typed_over_and_held_by_the_true_up_it_is_not_taken_twice(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """$800 typed, the card trued up to $0.00 on Jan 17, Paid Jan 18: $0.00 owed.

        800 - 800 = 0 from Jan 16, which the true-up states.  The control: the card's
        side on Jan 18, 0 + 800 = $800.00 in credit.
        """
        card, _, row = self._payoff_row(seed_user, seed_periods)
        type_over_payment(row, "800.00")
        true_up_card(card, "0.00", _JAN_17)
        freeze_today(monkeypatch, _JAN_18)

        _settle(row)

        assert _days_of(row)[card.id] == (_JAN_16, _WORKED_OUT)
        assert _card_at(seed_user, card, _JAN_15) == Decimal("-800.00")
        assert _card_at(seed_user, card, _JAN_16) == _ZERO
        assert _card_at(seed_user, card, _JAN_21) == _ZERO

    def test_worked_out_after_a_true_up_it_comes_off_the_day_it_is_marked(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Not typed over, trued up to $800 on Jan 17, Paid Jan 18: Jan 30 asks $0.00.

        The card works $800 out from the Jan 17 true-up, so the money leaves after
        it: 800 - 800 = $0.00 from Jan 18.  The control: the card's side on Jan 16,
        swallowed by the true-up, the card still owing $800.00 and Jan 30 asking
        $800.00 a second time.
        """
        card, template, row = self._payoff_row(seed_user, seed_periods)
        true_up_card(card, "800.00", _JAN_17)
        freeze_today(monkeypatch, _JAN_18)

        _settle(row)

        assert _days_of(row)[card.id] == (_JAN_18, _WORKED_OUT)
        assert _card_at(seed_user, card, _JAN_17) == Decimal("-800.00")
        assert _card_at(seed_user, card, _JAN_18) == _ZERO
        assert payment_price(template, _JAN_30, _JAN_18) == _ZERO

    def test_a_true_up_on_its_own_date_is_before_it_too(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Trued up to $800 on Jan 16 itself, Paid Jan 18: off the card on Jan 18.

        A true-up closes its own day, so it would hold money dated Jan 16.
        """
        card, template, row = self._payoff_row(seed_user, seed_periods)
        true_up_card(card, "800.00", _JAN_16)
        freeze_today(monkeypatch, _JAN_18)

        _settle(row)

        assert _days_of(row)[card.id] == (_JAN_18, _WORKED_OUT)
        assert payment_price(template, _JAN_30, _JAN_18) == _ZERO

    def test_with_the_real_figure_typed_as_it_is_ticked_it_keeps_its_date(
        self, seed_user, seed_periods,
    ):
        """Trued up to $300 on Jan 20, ticked at $500 on checking's Feb 8 statement.

        The card took $500 of the $800 on Jan 16: 800 - 500 = $300.00, which the
        true-up states, and Jan 30 asks that $300.00.  The control: the $500 on Feb
        8, after the true-up that held it, 300 - 500 = $200.00 in credit.
        """
        card, template, row = self._payoff_row(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_20)
        _checking_true_up(seed_user, "500.00", _FEB_8)

        assert tick_and_save(
            panel_of(seed_user, seed_user["account"]), transfers={row.id},
            typed={row.id: Decimal("500.00")},
        ) == 1

        assert _days_of(row)[card.id] == (_JAN_16, _WORKED_OUT)
        assert _card_at(seed_user, card, _FEB_8, _FEB_9) == Decimal("-300.00")
        assert payment_price(template, _JAN_30, _FEB_9) == Decimal("300.00")

    def test_ticked_as_offered_after_a_true_up_it_comes_off_by_the_statement(
        self, seed_user, seed_periods,
    ):
        """Trued up to $300 on Jan 20, ticked at the $300 offered on checking's Feb 8.

        Worked out from the Jan 20 true-up: 300 - 300 = $0.00 from Feb 8.
        """
        card, _, row = self._payoff_row(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_20)
        _checking_true_up(seed_user, "700.00", _FEB_8)

        assert tick_and_save(
            panel_of(seed_user, seed_user["account"]), transfers={row.id},
        ) == 1

        assert _days_of(row)[card.id] == (_FEB_8, _WORKED_OUT)
        assert _card_at(seed_user, card, _FEB_8, _FEB_9) == _ZERO

    def test_a_scheduled_payment_keeps_its_due_date(self, seed_user, seed_periods):
        """$800 due Jan 27, $1,000 more bought Jan 10, trued up to $1,000 on Jan 30.

        The card company took the $800 on the date: 1,800 - 800 = $1,000.00 from Jan
        27, which the true-up states, and the day Paid records for it too
        (ruling#2889).  The true-up says the $800 went, so the row reads $0.00 until
        he types it over (ruling#2948; it read $800.00 until step#6524, the $1,000
        hiding the drop).  Ticked then on checking's Feb 8 statement, it stays on
        Jan 27.  The control: treated as a payoff sent by hand it lands Feb 8, after
        the true-up that held it, 1,000 - 800 = $200.00 owed.
        """
        card = a_visa(seed_user)
        template = due_date_payment(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        plan_charge(seed_user, card, seed_periods[0], "1000.00", _JAN_10)
        row = payment_due(template, _JAN_27)
        true_up_card(card, "1000.00", _JAN_30)
        _checking_true_up(seed_user, "200.00", _FEB_8)
        assert payment_price(template, _JAN_27, _FEB_9) == _ZERO
        type_over_payment(row, "800.00")

        assert tick_and_save(
            panel_of(seed_user, seed_user["account"]), transfers={row.id},
        ) == 1

        assert event_of(row).amount == Decimal("800.00")
        assert _days_of(row)[card.id] == (_JAN_27, _WORKED_OUT)
        assert _card_at(seed_user, card, _JAN_27, _FEB_9) == Decimal("-1000.00")
        assert _card_at(seed_user, card, _FEB_9) == Decimal("-1000.00")


class TestALaterSave:
    """Re-deriving the pair's days moves the card's side only by the same rule."""

    def test_a_bank_line_after_the_tick_leaves_the_card(self, seed_user, seed_periods):
        """Ticked on Jan 20's statement, then matched to a Jan 7 line: the card Jan 5."""
        card, _, transfer = _example(seed_user, seed_periods)
        checking = seed_user["account"]
        _checking_true_up(seed_user, "800.00", _JAN_20)
        assert tick_and_save(panel_of(seed_user, checking), transfers={transfer.id}) == 1

        _match_line_on_checking(seed_user, transfer, _JAN_7)

        assert _days_of(transfer) == {
            checking.id: (_JAN_7, _BANK), card.id: (_JAN_5, _WORKED_OUT),
        }

    def test_a_corrected_figure_leaves_both_days(self, seed_user, seed_periods):
        """The $200 corrected to $150 after the tick: Jan 20 and Jan 5 stand."""
        card, _, transfer = _example(seed_user, seed_periods)
        checking = seed_user["account"]
        _checking_true_up(seed_user, "800.00", _JAN_20)
        assert tick_and_save(panel_of(seed_user, checking), transfers={transfer.id}) == 1

        transfer_service.update_transfer(
            transfer.id, transfer.user_id,
            figure=StatedFigure(
                Decimal("150.00"), MovementFigureSourceEnum.TYPED,
            ),
        )
        db.session.commit()

        assert _days_of(transfer) == {
            checking.id: (_JAN_20, _BALANCE), card.id: (_JAN_5, _WORKED_OUT),
        }
        assert event_of(transfer).amount == Decimal("150.00")

    def test_a_payoff_marked_after_a_true_up_follows_the_bank_line(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Trued up Jan 17, Paid Jan 18, then matched to checking's Jan 19 line: Jan 19.

        The match states no figure, so the stored one is asked who wrote it: the card
        did, from the Jan 17 true-up, and the $800 still comes off after it.  The
        control: read as a figure somebody stated, it falls back to Jan 16 inside the
        true-up and the card owes the $800.00 again.
        """
        card = a_visa(seed_user)
        template = payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        row = payment_due(template, _JAN_16)
        true_up_card(card, "800.00", _JAN_17)
        freeze_today(monkeypatch, _JAN_18)
        _settle(row)
        freeze_today(monkeypatch, _JAN_21)

        _match_line_on_checking(seed_user, row, _JAN_19, amount="800.00")

        assert _days_of(row) == {
            seed_user["account"].id: (_JAN_19, _BANK), card.id: (_JAN_19, _WORKED_OUT),
        }
        assert _card_at(seed_user, card, _JAN_21) == _ZERO

    def test_a_true_up_after_a_payoff_was_marked_does_not_move_it(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """Paid Jan 18 with no true-up, then the card trued up Feb 1: still Jan 16.

        Only a true-up before the day it was marked says the figure came after it.
        """
        card = a_visa(seed_user)
        template = payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        row = payment_due(template, _JAN_16)
        freeze_today(monkeypatch, _JAN_18)
        _settle(row)
        assert _days_of(row)[card.id] == (_JAN_16, _WORKED_OUT)
        freeze_today(monkeypatch, _FEB_9)
        true_up_card(card, "0.00", _FEB_1)

        _match_line_on_checking(seed_user, row, _JAN_19, amount="800.00")

        assert _days_of(row)[card.id] == (_JAN_16, _WORKED_OUT)


class TestAnotherAccount:
    """The rule is a card's: every other account borrows as it did (ruling R-BAL142)."""

    def test_savings_takes_the_day_on_checking(
        self, seed_user, seed_periods,
    ):
        """$200 to Savings dated Jan 5, ticked on checking's Jan 20: Savings on Jan 20."""
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Rainy Day", Decimal("0.00"), _JAN_2,
        )
        db.session.commit()
        checking = seed_user["account"]
        transfer = one_off_payment(seed_user, savings, seed_periods[0], "200.00", _JAN_5)
        _checking_true_up(seed_user, "800.00", _JAN_20)
        assert tick_and_save(panel_of(seed_user, checking), transfers={transfer.id}) == 1
        assert _days_of(transfer) == {
            checking.id: (_JAN_20, _BALANCE), savings.id: (_JAN_20, _WORKED_OUT),
        }
        assert sides_of(transfer)[checking.id][2] == (
            cash_ledger.governing_anchor(checking.id).anchor_id
        )
