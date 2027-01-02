"""A transfer the button made goes by the paying account's day (ruling#5260).

task#5269 of step#5047.  Josh's worked case, on the seeded calendar of
two-week paychecks from 2026-01-02: payday Friday 2026-01-30, Checking shows
the $500.00 card payment on Thursday 01-29 and the card shows it on the
payday, 01-30.  Pressed on the card's line, the transfer is due 01-30 and its
money counts in the 01-30 paycheck; matching Checking's line makes it due
01-29 and counted in the 01-16 paycheck, as a press on Checking's line would
have.

**The paycheck it is PLANNED in stays the pressed line's** (step#6537): what
was paid counts by the day it was paid, so the match writes no paycheck.
"""

from datetime import date

import pytest

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum
from app.extensions import db
from app.services import pay_calendar, statement_match, transfer_service
from app.services.amount_ownership import derived_ownership
from app.services.money_moved import payment_of
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.transfer_legs import leg_of
from app.utils.dates import display_today

from tests._by_hand import saved_by_hand
from tests._events import BankDay, HowKnown, all_made, matches, shown, unmatched
from tests._made_transfers import (
    MOVED,
    a_card,
    a_savings,
    a_transfer_line,
    make_transfer,
    transfers_of,
)
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._test_helpers import an_entered_day, undo_payment

from ._helpers import bank_day_on

#: The payday the worked case straddles: the seeded calendar's third.
PAYDAY = date(2026, 1, 30)
#: The day before it, the last of the paycheck before.
EVE = date(2026, 1, 29)


def _pressed_on_the_cards_line(seed_user, posted_on=PAYDAY):
    """Press TRANSFER on the card's +$500.00 line, naming Checking.

    Returns:
        ``(card, transfer)``: the card account and the transfer made, which
        runs Checking to the card.
    """
    card = a_card(seed_user)
    line = a_transfer_line(
        seed_user, account=card, amount=str(MOVED), posted_on=posted_on,
    )
    make_transfer(seed_user, line, seed_user["account"], account=card)
    db.session.commit()
    (transfer,) = transfers_of(seed_user)
    return card, transfer


def _match_on(seed_user, account, transfer, posted_on, amount):
    """Match *account*'s line of *amount* on *posted_on* to *transfer*'s side there.

    Returns:
        The :class:`~app.services.statement_match.AcceptedMatch`.
    """
    line = a_transfer_line(
        seed_user, account=account, amount=amount, posted_on=posted_on,
        ordinal=1,
    )
    return _match_line(seed_user, account, transfer, line)


def _match_line(seed_user, account, transfer, line):
    """Match *line*, already staged on *account*, to *transfer*'s side there.

    Returns:
        The :class:`~app.services.statement_match.AcceptedMatch`.
    """
    scope = a_scope(seed_user, account)
    accepted = statement_match.accept_match(
        a_submission(scope, line=line, transfers=[transfer]), scope, filed_at_import=False,
    )
    db.session.commit()
    db.session.expire_all()
    return accepted


def _match_checking_line(seed_user, transfer, posted_on=EVE):
    """Match Checking's -$500.00 line on *posted_on* to *transfer*'s Checking side."""
    return _match_on(
        seed_user, seed_user["account"], transfer, posted_on, str(-MOVED),
    )


def _undo(seed_user, accepted):
    """Undo a match on Checking: the line is unexplained again, and the transfer stays put."""
    statement_match.release_match(
        accepted.match_id, seed_user["user"].id, seed_user["account"].id,
    )
    db.session.commit()
    db.session.expire_all()


def _placed(transfer):
    """Return the paycheck the transfer is planned in, its due day and its occurrence."""
    return (transfer.pay_period_id, transfer.due_date, transfer.occurs_on)


def _counted_in(transfer):
    """Return the paycheck the transfer's money counts in, which both its sides say."""
    calendar = pay_calendar.calendar_for(transfer.user_id)
    said = {
        payment_of(leg_of(transfer, account_id)).counted_in(calendar).period_id
        for account_id in (transfer.from_account_id, transfer.to_account_id)
    }
    assert len(said) == 1, said
    return said.pop()


class TestMatchingThePayingLineMovesIt:
    """Pressed on the other account's line, it moves when the paying account's line is matched."""

    def test_it_moves_to_the_day_the_money_left(self, seed_user, seed_periods):
        """The worked case: due and counted from 01-30, in its paycheck; then from 01-29."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        assert _placed(transfer) == (seed_periods[2].id, PAYDAY, PAYDAY)
        assert _counted_in(transfer) == seed_periods[2].id

        _match_checking_line(seed_user, transfer)

        # 01-29 is the last day of the paycheck starting 01-16.
        assert seed_periods[1].start_date == date(2026, 1, 16)
        assert _placed(transfer) == (seed_periods[2].id, EVE, EVE)
        assert _counted_in(transfer) == seed_periods[1].id

    @pytest.mark.usefixtures("seed_periods")
    def test_the_move_is_no_change_of_his(self, seed_user):
        """The one match that writes the transfer's due day, and the app made it."""
        _, transfer = _pressed_on_the_cards_line(seed_user)

        _match_checking_line(seed_user, transfer)

        assert transfer.due_date == EVE
        (record,) = all_made()
        assert record.by_hand_at is None

    @pytest.mark.usefixtures("seed_periods")
    def test_each_side_keeps_its_own_banks_day(self, seed_user):
        """Checking's side is observed on 01-29 and the card's stays observed on 01-30."""
        card, transfer = _pressed_on_the_cards_line(seed_user)

        _match_checking_line(seed_user, transfer)

        assert bank_day_on(transfer, seed_user["account"]) == BankDay(EVE, HowKnown.BANK)
        assert bank_day_on(transfer, card) == BankDay(PAYDAY, HowKnown.BANK)
        assert transfer.status_id == ref_cache.status_id(StatusEnum.DONE)

    def test_in_one_paycheck_only_its_due_day_moves(self, seed_user, seed_periods):
        """Card's line 02-03, Checking's 02-02, both in the 01-30 paycheck: due 02-02."""
        _, transfer = _pressed_on_the_cards_line(
            seed_user, posted_on=date(2026, 2, 3),
        )

        _match_checking_line(seed_user, transfer, posted_on=date(2026, 2, 2))

        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 2, 2), date(2026, 2, 2),
        )

    def test_a_renamed_transfer_still_moves(self, seed_user, seed_periods):
        """The ruling is about a move: a rename is his change and moves it nowhere."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        saved_by_hand(transfer, name="Card payment")

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[2].id, EVE, EVE)

    def test_undone_and_matched_to_another_line_it_moves_again(self, seed_user, seed_periods):
        """Matched to 01-29, undone, then matched to 01-15: due then, in the 01-02 paycheck.

        Nobody has edited it since the first match moved it to 01-29, so it is
        still where the code placed it.  Undone, its money is back by the card's
        01-30, the one day a bank has shown.
        """
        _, transfer = _pressed_on_the_cards_line(seed_user)
        _undo(seed_user, _match_checking_line(seed_user, transfer))
        assert _placed(transfer) == (seed_periods[2].id, EVE, EVE)
        assert _counted_in(transfer) == seed_periods[2].id

        _match_checking_line(seed_user, transfer, posted_on=date(2026, 1, 15))

        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 1, 15), date(2026, 1, 15),
        )
        assert _counted_in(transfer) == seed_periods[0].id

    def test_a_day_typed_for_the_checking_side_does_not_stop_it(self, seed_user, seed_periods):
        """A side's day typed by hand is not a move of the transfer: it still moves."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        saved_by_hand(transfer, side_days=(transfer_service.SideDay(
            seed_user["account"].id, an_entered_day(date(2026, 1, 28)),
        ),))
        assert _placed(transfer) == (seed_periods[2].id, PAYDAY, PAYDAY)

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[2].id, EVE, EVE)

    def test_a_day_before_the_first_paycheck_counts_in_the_first(self, seed_user, seed_periods):
        """Card's line on the first payday 01-02; Checking's on 2025-12-31, before any paycheck.

        It was refused until step#6537, for want of a paycheck to move to.
        """
        first = seed_periods[0].start_date
        assert first == date(2026, 1, 2)
        _, transfer = _pressed_on_the_cards_line(seed_user, posted_on=first)

        _match_checking_line(seed_user, transfer, posted_on=date(2025, 12, 31))

        assert _placed(transfer) == (
            seed_periods[0].id, date(2025, 12, 31), date(2025, 12, 31),
        )
        assert _counted_in(transfer) == seed_periods[0].id


class TestWhatAMatchLeavesWhereItIs:
    """Only a transfer the button made, still where its press left it, moves.

    Its money counts by the day it left Checking all the same: a plan's place is its
    owner's, and where money counts is nobody's to place.
    """

    def test_pressed_on_the_paying_line_it_is_already_there(self, seed_user, seed_periods):
        """Pressed on Checking's 01-29 line, the card's 01-30 line moves nothing."""
        card = a_card(seed_user)
        make_transfer(seed_user, a_transfer_line(seed_user, posted_on=EVE), card)
        db.session.commit()
        (transfer,) = transfers_of(seed_user)
        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)

        _match_on(seed_user, card, transfer, PAYDAY, str(MOVED))

        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)

    def test_one_the_owner_moved_stays(self, seed_user, seed_periods):
        """Moved to the 02-13 paycheck by hand, it stays there, due on the day of the move.

        The move gave it no day of its own (step#6536), so it answers none.
        """
        _, transfer = _pressed_on_the_cards_line(seed_user)
        saved_by_hand(transfer, pay_period_id=seed_periods[3].id)
        # A payment into a card moved to a paycheck that has started is due
        # today (ruling#2991, dev's since step#1033; ruling#5706 set this
        # case to it), and these tests' today is 03-20, after 02-13.
        moved_to = display_today()
        assert _placed(transfer) == (seed_periods[3].id, moved_to, None)

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[3].id, moved_to, None)
        assert _counted_in(transfer) == seed_periods[1].id

    def test_one_the_owner_moved_keeping_its_day_stays(self, seed_user, seed_periods):
        """Pressed on Savings' 02-03 line, moved to the 02-13 paycheck still due 02-03: it stays.

        The bank gave it 02-03, so the move kept the day (step#6536), and only
        the paycheck says the owner moved it.  Off
        a card, since a move into a card dates the payment today (ruling#2991),
        so on a card no move keeps its day (ruling#5706 put this case on
        Savings).
        """
        savings = a_savings(seed_user)
        line = a_transfer_line(
            seed_user, account=savings, amount=str(MOVED),
            posted_on=date(2026, 2, 3),
        )
        make_transfer(seed_user, line, seed_user["account"], account=savings)
        db.session.commit()
        (transfer,) = transfers_of(seed_user)
        saved_by_hand(transfer, pay_period_id=seed_periods[3].id)
        assert _placed(transfer) == (
            seed_periods[3].id, date(2026, 2, 3), date(2026, 2, 3),
        )

        _match_checking_line(seed_user, transfer, posted_on=date(2026, 2, 2))

        assert _placed(transfer) == (
            seed_periods[3].id, date(2026, 2, 3), date(2026, 2, 3),
        )

    def test_the_same_savings_press_not_moved_does_move(self, seed_user, seed_periods):
        """FIRING CONTROL: unmoved, the same Savings press moves to Checking's 02-02.

        Without it the case above would pass on a rule that never moves a
        transfer into Savings.  02-02 and 02-03 are both in the paycheck
        starting 01-30, so only the day moves.
        """
        savings = a_savings(seed_user)
        line = a_transfer_line(
            seed_user, account=savings, amount=str(MOVED),
            posted_on=date(2026, 2, 3),
        )
        make_transfer(seed_user, line, seed_user["account"], account=savings)
        db.session.commit()
        (transfer,) = transfers_of(seed_user)
        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 2, 3), date(2026, 2, 3),
        )

        _match_checking_line(seed_user, transfer, posted_on=date(2026, 2, 2))

        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 2, 2), date(2026, 2, 2),
        )

    def test_one_undone_stays(self, seed_user, seed_periods):
        """Set back to Projected, it is the owner's plan: Checking's line pays it where it is.

        He had noted something on it, so the undo of the match that made it
        leaves it, and nothing says the button made it any more; then he
        undoes its payment.  The card's side has no day of its own left, so it
        borrows Checking's.
        """
        card, transfer = _pressed_on_the_cards_line(seed_user)
        saved_by_hand(transfer, notes="for the hotel")
        (match,) = matches()
        unmatched(match)
        undo_payment(transfer)
        assert not matches()

        _match_checking_line(seed_user, transfer)

        assert transfer.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert _placed(transfer) == (seed_periods[2].id, PAYDAY, PAYDAY)
        assert bank_day_on(transfer, seed_user["account"]) == BankDay(EVE, HowKnown.BANK)
        assert bank_day_on(transfer, card) == BankDay(EVE, HowKnown.WORKED_OUT)

    def test_one_the_owner_redated_stays(self, seed_user, seed_periods):
        """Re-dated to 02-02 in its own paycheck by hand, it stays due 02-02."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        saved_by_hand(transfer, due_date=date(2026, 2, 2))

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 2, 2), date(2026, 2, 2),
        )

    @pytest.mark.parametrize("by_hand, due_on", [
        pytest.param(date(2026, 2, 2), date(2026, 2, 2), id="on a day of his own: it stays"),
        # step#7252's Decision of 2026-12-28 on ruling#5260: nothing stored tells this one
        # from a transfer renamed and never moved.
        pytest.param(PAYDAY, EVE, id="on the pressed line's day again: it moves"),
    ])
    def test_one_dated_by_hand_after_an_undo(self, seed_user, seed_periods, by_hand, due_on):
        """Moved to 01-29 by the match, undone, then given a day by hand."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        checking = seed_user["account"]
        line = a_transfer_line(seed_user, posted_on=EVE, ordinal=1)
        _undo(seed_user, _match_line(seed_user, checking, transfer, line))
        saved_by_hand(transfer, due_date=by_hand)

        _match_line(seed_user, checking, transfer, line)

        assert _placed(transfer) == (seed_periods[2].id, due_on, due_on)

    def test_one_no_press_made_stays(self, seed_user, seed_periods):
        """A transfer the Transfers page placed, its card side seen 01-30, stays put.

        The production shape: 3 of 26 matched transfer sides have a line
        dated in another paycheck than their transfer's, and a match leaves
        each where it is.
        """
        card = a_card(seed_user)
        transfer = place_one_time_transfer(
            OneTimeTransferToPlace(
                user_id=seed_user["user"].id,
                from_account_id=seed_user["account"].id,
                to_account_id=card.id, name="Card payment", amount=MOVED,
                category_id=None,
            ),
            pay_calendar.calendar_for(seed_user["user"].id).period_containing(
                PAYDAY,
            ),
            scenario_id=seed_user["scenario"].id, due_date=PAYDAY,
        )
        shown(transfer, MOVED, PAYDAY, account=card)
        db.session.commit()
        assert transfer.amount_ownership == derived_ownership(
            AmountSourceEnum.TEMPLATE,
        )

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[2].id, PAYDAY, PAYDAY)
        assert bank_day_on(transfer, seed_user["account"]).day == EVE
